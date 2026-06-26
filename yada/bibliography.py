from __future__ import annotations

import json
import shlex
from pathlib import Path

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
    translation_server_url: str | None = None,
) -> dict:
    batch = resolve_batch(entries, resolver=resolver, style=style, source_path=source_path)
    preserve_bibliography_fields(batch["results"], entries)
    resolved = [item for item in batch["results"] if item.get("status") == "resolved"]
    unresolved = [item for item in batch["results"] if item.get("status") != "resolved"]
    markdown = bibliography_markdown(
        batch["results"],
        batch.get("needs_review", []),
        batch.get("warnings_by_key", {}),
        batch.get("warning_details_by_key", {}),
    )
    bibtex = bibliography_bibtex(resolved)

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
        "rerun_command": bibliography_rerun_command(
            input_path=source_path,
            style=style,
            markdown_output=markdown_output,
            bibtex_output=bibtex_output,
            report_output=report_output,
            translation_server_url=translation_server_url,
        ),
        "resolved_count": len(resolved),
        "unresolved_count": len(unresolved),
        "results": batch["results"],
    }


def write_bibliography_report(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def compact_bibliography_summary(result: dict, report_output: Path) -> dict:
    return {
        "status": result["status"],
        "report_output": str(report_output),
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
    translation_server_url: str | None,
) -> str:
    command = ["yada", "bibliography", str(input_path), "--style", style]
    if markdown_output:
        command.extend(["--markdown-output", str(markdown_output)])
    if bibtex_output:
        command.extend(["--bibtex-output", str(bibtex_output)])
    if report_output:
        command.extend(["--report-output", str(report_output)])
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


def bibliography_bibtex(results: list[dict]) -> str:
    entries = [str(result["bibtex"]).strip() for result in results if result.get("bibtex")]
    return "\n\n".join(entries).rstrip() + ("\n" if entries else "")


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
