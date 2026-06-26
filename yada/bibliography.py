from __future__ import annotations

import json
import shlex
from pathlib import Path
from typing import Callable

from .cli import load_batch_entries, resolve_batch


def load_bibliography_entries(path: Path) -> list[dict]:
    if path.suffix.lower() in {".json", ".jsonl"}:
        return load_batch_entries(path)
    raise ValueError("bibliography input must be structured JSON or JSONL.")


def build_bibliography(
    entries: list[dict],
    *,
    resolver,
    style: str,
    source_path: Path,
    markdown_output: Path | None,
    bibtex_output: Path | None,
    report_output: Path | None = None,
    agent_report_output: Path | None = None,
    translation_server_url: str | None = None,
    progress: Callable[..., None] | None = None,
) -> dict:
    batch = resolve_batch(entries, resolver=resolver, style=style, source_path=source_path, progress=progress)
    preserve_bibliography_fields(batch["results"], entries)
    resolved = [item for item in batch["results"] if item.get("status") == "resolved"]
    unresolved = [item for item in batch["results"] if item.get("status") != "resolved"]
    markdown = bibliography_markdown(
        batch["results"],
        batch.get("needs_review", []),
        batch.get("warnings_by_key", {}),
        batch.get("warning_details_by_key", {}),
    )
    bibtex = bibliography_bibtex(
        resolved,
        batch.get("needs_review", []),
        batch.get("warnings_by_key", {}),
        batch.get("warning_details_by_key", {}),
        include_unresolved_summary=bool(bibtex_output and not markdown_output and not report_output),
    )

    if markdown_output:
        markdown_output.parent.mkdir(parents=True, exist_ok=True)
        markdown_output.write_text(markdown, encoding="utf-8")
    if bibtex_output:
        bibtex_output.parent.mkdir(parents=True, exist_ok=True)
        bibtex_output.write_text(bibtex, encoding="utf-8")

    return {
        "status": "completed",
        "mode": batch.get("mode"),
        "style": style,
        "input": str(source_path),
        "count": batch["count"],
        "status_counts": batch["status_counts"],
        "resolution_quality_counts": batch.get("resolution_quality_counts", {}),
        "needs_review": batch.get("needs_review", []),
        "warnings_by_key": batch.get("warnings_by_key", {}),
        "warning_details_by_key": batch.get("warning_details_by_key", {}),
        "markdown_output": str(markdown_output) if markdown_output else None,
        "bibtex_output": str(bibtex_output) if bibtex_output else None,
        "report_output": str(report_output) if report_output else None,
        "agent_report_output": str(agent_report_output) if agent_report_output else None,
        "rerun_command": bibliography_rerun_command(
            input_path=source_path,
            style=style,
            markdown_output=markdown_output,
            bibtex_output=bibtex_output,
            report_output=report_output,
            agent_report_output=agent_report_output,
            translation_server_url=translation_server_url,
        ),
        "resolved_count": len(resolved),
        "unresolved_count": len(unresolved),
        "results": batch["results"],
    }


def write_bibliography_report(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def write_bibliography_agent_report(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(agent_bibliography_report(payload), indent=2, sort_keys=False) + "\n", encoding="utf-8")


def agent_bibliography_report(result: dict) -> dict:
    return {
        "status": result["status"],
        "input": result.get("input"),
        "artifacts": {
            "markdown_output": result.get("markdown_output"),
            "bibtex_output": result.get("bibtex_output"),
            "report_output": result.get("report_output"),
            "agent_report_output": result.get("agent_report_output"),
        },
        "count": result["count"],
        "resolved_count": result.get("resolved_count", 0),
        "unresolved_count": result.get("unresolved_count", 0),
        "status_counts": result["status_counts"],
        "resolution_quality_counts": result.get("resolution_quality_counts", {}),
        "unresolved_keys": unresolved_keys(result.get("results", [])),
        "review_needed_keys": [str(item.get("key")) for item in result.get("needs_review", []) if item.get("key") is not None],
        "warnings_by_key": result.get("warnings_by_key", {}),
        "warning_details_by_key": result.get("warning_details_by_key", {}),
    }


def unresolved_keys(results: list[dict]) -> list[str]:
    return [result_key(result) for result in results if result.get("status") != "resolved"]


def compact_bibliography_summary(result: dict, report_output: Path | None, agent_report_output: Path | None = None) -> dict:
    return {
        "status": result["status"],
        "report_output": str(report_output) if report_output else None,
        "agent_report_output": str(agent_report_output) if agent_report_output else None,
        "markdown_output": result.get("markdown_output"),
        "bibtex_output": result.get("bibtex_output"),
        "rerun_command": result.get("rerun_command"),
        "count": result["count"],
        "status_counts": result["status_counts"],
        "resolution_quality_counts": result.get("resolution_quality_counts", {}),
        "needs_review": result.get("needs_review", []),
        "warnings_by_key": result.get("warnings_by_key", {}),
        "warning_details_by_key": result.get("warning_details_by_key", {}),
    }


def bibliography_rerun_command(
    *,
    input_path: Path,
    style: str,
    markdown_output: Path | None,
    bibtex_output: Path | None,
    report_output: Path | None,
    agent_report_output: Path | None,
    translation_server_url: str | None,
) -> str:
    command = ["yada", "bibliography", str(input_path), "--style", style]
    if markdown_output:
        command.extend(["--markdown-output", str(markdown_output)])
    if bibtex_output:
        command.extend(["--bibtex-output", str(bibtex_output)])
    if report_output:
        command.extend(["--report-output", str(report_output)])
    if agent_report_output:
        command.extend(["--agent-report-output", str(agent_report_output)])
    if translation_server_url:
        command.extend(["--translation-server-url", translation_server_url])
    return shlex.join(command)


def preserve_bibliography_fields(results: list[dict], entries: list[dict]) -> None:
    for result, entry in zip(results, entries):
        extras = {key: entry[key] for key in ("section", "summary") if entry.get(key)}
        if not extras:
            continue
        input_value = result.get("input")
        if isinstance(input_value, dict):
            input_value.update(extras)
        else:
            result["input"] = extras


def default_bibliography_outputs(input_path: Path) -> tuple[Path, Path]:
    return input_path.with_name(f"{input_path.stem}_CLEANED.md"), input_path.with_suffix(".bib")


def default_bibliography_report_output(input_path: Path) -> Path:
    return input_path.with_name(f"{input_path.stem}_REPORT.json")


def bibliography_markdown(
    results: list[dict],
    needs_review: list[dict] | None = None,
    warnings_by_key: dict | None = None,
    warning_details_by_key: dict | None = None,
) -> str:
    lines = ["# Bibliography", ""]
    lines.extend(needs_review_markdown(needs_review or [], warnings_by_key or {}, warning_details_by_key or {}))
    current_section: str | None = None
    for result in results:
        section = section_from_result(result)
        if section and section != current_section:
            lines.extend([f"## {section}", ""])
            current_section = section
        if result.get("status") == "resolved":
            lines.extend(markdown_for_resolved(result))
        else:
            lines.extend(markdown_for_unresolved(result))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def needs_review_markdown(needs_review: list[dict], warnings_by_key: dict, warning_details_by_key: dict) -> list[str]:
    lines = ["## Needs Review", ""]
    if not needs_review:
        return lines + ["No review items detected.", ""]

    for item in needs_review:
        key = str(item.get("key") or item.get("index") or "unknown")
        status = item.get("status") or "unknown"
        quality = item.get("resolution_quality")
        reasons = [review_reason_label(reason) for reason in item.get("reasons", [])]
        summary = ", ".join(reasons) if reasons else "review required"
        line = f"- **{key}:** {summary}"
        details = []
        if status:
            details.append(f"status `{status}`")
        if quality:
            details.append(f"quality `{quality}`")
        if details:
            line += f" ({'; '.join(details)})"
        lines.append(line)
        rendered_warning_messages = set()
        for warning_detail in warning_details_by_key.get(key, []):
            if not isinstance(warning_detail, dict):
                continue
            message = str(warning_detail.get("message") or "").strip()
            code = str(warning_detail.get("code") or "warning").strip()
            rendered_warning_messages.add(message)
            lines.append(f"  - Warning `{code}`: {message or code}")
            actions = warning_detail.get("suggested_actions") or []
            if actions:
                lines.append("    Suggested actions:")
                for action in actions:
                    lines.append(f"    - {action}")
        for warning in warnings_by_key.get(key, []):
            if warning in rendered_warning_messages:
                continue
            lines.append(f"  - Warning: {warning}")
    lines.append("")
    return lines


def review_reason_label(reason: object) -> str:
    labels = {
        "ambiguous": "ambiguous resolution",
        "invalid": "invalid input",
        "unresolved": "unresolved",
        "supplied_metadata": "resolved from supplied metadata",
        "missing_authors": "missing author",
        "missing_year": "missing year",
        "warnings": "warnings",
    }
    return labels.get(str(reason), str(reason).replace("_", " "))


def markdown_for_resolved(result: dict) -> list[str]:
    key = result.get("citation_key") or result.get("key")
    title = result.get("title") or result.get("input", {}).get("title") or key or "Untitled source"
    lines = [f"### {title}", ""]
    if key:
        lines.append(f"- **Cite:** `\\cite{{{key}}}`")
    if result.get("formatted_bibliography_entry"):
        lines.append(f"- **Resolved citation:** {result['formatted_bibliography_entry']}")
    if source := source_url(result):
        lines.append(f"- **Source:** {source}")
    if provider := result.get("metadata_provider"):
        lines.append(f"- **Metadata provider:** {provider}")
    if summary := result.get("input", {}).get("summary"):
        lines.extend(["", str(summary)])
    return lines


def markdown_for_unresolved(result: dict) -> list[str]:
    input_value = result.get("input", {})
    title = input_value.get("title") or result.get("key") or f"Source {result.get('index', '')}".strip()
    lines = [f"### {title}", "", f"- **Status:** {result.get('status', 'unresolved')}"]
    if message := result.get("message"):
        lines.append(f"- **Yada note:** {message}")
    if source := source_url(result):
        lines.append(f"- **Source:** {source}")
    if summary := input_value.get("summary"):
        lines.extend(["", str(summary)])
    return lines


def bibliography_bibtex(
    results: list[dict],
    needs_review: list[dict] | None = None,
    warnings_by_key: dict | None = None,
    warning_details_by_key: dict | None = None,
    include_unresolved_summary: bool = False,
) -> str:
    review_by_key = review_items_by_key(needs_review or [])
    entries = []
    for result in results:
        if not result.get("bibtex"):
            continue
        comments = bibtex_review_comments(
            result,
            review_by_key.get(result_key(result), {}),
            warnings_by_key or {},
            warning_details_by_key or {},
        )
        entry = str(result["bibtex"]).strip()
        entries.append("\n".join([*comments, entry]) if comments else entry)
    if include_unresolved_summary:
        summary = bibtex_unresolved_summary(needs_review or [], warnings_by_key or {}, warning_details_by_key or {})
        if summary:
            entries.append(summary)
    return "\n\n".join(entries).rstrip() + ("\n" if entries else "")


def bibtex_unresolved_summary(needs_review: list[dict], warnings_by_key: dict, warning_details_by_key: dict) -> str:
    if not needs_review:
        return ""

    lines = ["% Yada unresolved/review summary:"]
    for item in needs_review:
        key = str(item.get("key") or item.get("index") or "unknown")
        status = item.get("status") or "unknown"
        quality = item.get("resolution_quality")
        reasons = [review_reason_label(reason) for reason in item.get("reasons", [])]
        details = [f"status={status}"]
        if quality:
            details.append(f"quality={quality}")
        if reasons:
            details.append(f"reasons={', '.join(reasons)}")
        lines.append(f"% - {bibtex_comment_text(key)}: {bibtex_comment_text('; '.join(details))}")
        for warning in warnings_by_key.get(key, []):
            lines.append(f"%   warning: {bibtex_comment_text(str(warning))}")
        for warning_detail in warning_details_by_key.get(key, []):
            if isinstance(warning_detail, dict):
                code = warning_detail.get("code") or "warning"
                message = warning_detail.get("message") or code
                lines.append(f"%   warning {bibtex_comment_text(str(code))}: {bibtex_comment_text(str(message))}")
    return "\n".join(lines)


def review_items_by_key(needs_review: list[dict]) -> dict[str, dict]:
    return {str(item.get("key")): item for item in needs_review if item.get("key") is not None}


def result_key(result: dict) -> str:
    for key in ("key", "citation_key"):
        if result.get(key):
            return str(result[key])
    return str(result.get("index", "unknown"))


def bibtex_review_comments(
    result: dict,
    review_item: dict,
    warnings_by_key: dict,
    warning_details_by_key: dict,
) -> list[str]:
    if result.get("status") != "resolved":
        return []

    reasons = bibtex_review_reasons(result, review_item, warnings_by_key, warning_details_by_key)
    actions = bibtex_review_actions(result, warning_details_by_key)
    if not reasons:
        return []

    lines = [f"% Yada review: {bibtex_comment_text('; '.join(reasons))}"]
    if actions:
        lines.append(f"% Yada action: {bibtex_comment_text('; '.join(actions))}")
    return lines


def bibtex_review_reasons(
    result: dict,
    review_item: dict,
    warnings_by_key: dict,
    warning_details_by_key: dict,
) -> list[str]:
    key = result_key(result)
    reasons = []
    quality = result.get("resolution_quality") or review_item.get("resolution_quality")
    if quality in {"resolved_partial", "resolved_supplied"}:
        reasons.append(str(quality))
    for reason in review_item.get("reasons", []):
        label = review_reason_label(reason)
        if label != "warnings":
            reasons.append(label)
    if result.get("supplied_fields_used"):
        fields = ", ".join(str(field) for field in result["supplied_fields_used"])
        reasons.append(f"supplied fields filled: {fields}")
    if not result.get("authors"):
        reasons.append("missing author")
    if not result.get("year"):
        reasons.append("missing year")
    warning_details = result.get("warning_details") or warning_details_by_key.get(key, [])
    warning_codes = [str(detail.get("code") or "warning") for detail in warning_details if isinstance(detail, dict)]
    for code in warning_codes:
        reasons.append(f"warning {code}")
    if (result.get("warnings") or warnings_by_key.get(key)) and not warning_codes:
        reasons.append("warnings")
    return dedupe_preserving_order(reasons)


def bibtex_review_actions(result: dict, warning_details_by_key: dict) -> list[str]:
    key = result_key(result)
    actions = []
    for detail in result.get("warning_details") or warning_details_by_key.get(key, []):
        if not isinstance(detail, dict):
            continue
        for action in detail.get("suggested_actions") or []:
            if action:
                actions.append(str(action))
    if result.get("metadata_provider") == "Supplied metadata" or result.get("supplied_fields_used"):
        actions.append("verify supplied fields against the source")
    return dedupe_preserving_order(actions)


def bibtex_comment_text(text: str) -> str:
    return " ".join(text.replace("%", "percent").split())


def dedupe_preserving_order(values: list[str]) -> list[str]:
    seen = set()
    deduped = []
    for value in values:
        if value and value not in seen:
            deduped.append(value)
            seen.add(value)
    return deduped


def section_from_result(result: dict) -> str | None:
    input_value = result.get("input")
    if isinstance(input_value, dict):
        section = input_value.get("section")
        return str(section) if section else None
    return None


def source_url(result: dict) -> str | None:
    for container in (result, result.get("input", {})):
        if isinstance(container, dict):
            if container.get("doi"):
                return f"https://doi.org/{container['doi']}"
            if container.get("url"):
                return str(container["url"])
            if container.get("arxiv"):
                return f"https://arxiv.org/abs/{container['arxiv']}"
    return None
