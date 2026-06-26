from __future__ import annotations

import json
import re
import shlex
from pathlib import Path
from typing import Callable

from .cli import (
    empty_resolution_status_counts,
    load_batch_entries,
    resolve_batch,
)
from .warnings import (
    sorted_warning_details,
    warning_priority,
)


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
    entries_written = sum(1 for item in resolved if item.get("bibtex")) if bibtex_output else 0
    bibtex_quality = check_bibtex_quality(resolved)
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
        bibtex_quality,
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
        "source_count": batch["count"],
        "resolution_status_counts": batch.get("resolution_status_counts", empty_resolution_status_counts()),
        "status_counts": batch["status_counts"],
        "resolution_quality_counts": batch.get("resolution_quality_counts", {}),
        "needs_review": batch.get("needs_review", []),
        "high_risk_warning_keys": batch.get("high_risk_warning_keys", batch.get("high_risk_review_keys", [])),
        "high_risk_review_keys": batch.get("high_risk_review_keys", []),
        "warnings_by_key": batch.get("warnings_by_key", {}),
        "warning_details_by_key": batch.get("warning_details_by_key", {}),
        "bibtex_quality": bibtex_quality,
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
        "entries_written": entries_written,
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
        "source_count": result.get("source_count", result["count"]),
        "resolved_count": result.get("resolved_count", 0),
        "entries_written": bibliography_entries_written(result),
        "unresolved_count": result.get("unresolved_count", 0),
        "resolution_status_counts": result.get("resolution_status_counts", empty_resolution_status_counts()),
        "status_counts": result["status_counts"],
        "resolution_quality_counts": result.get("resolution_quality_counts", {}),
        "unresolved_keys": unresolved_keys(result.get("results", [])),
        "review_needed_keys": [str(item.get("key")) for item in result.get("needs_review", []) if item.get("key") is not None],
        "review_reasons_by_key": review_reasons_by_key(result),
        "high_risk_warning_keys": result.get(
            "high_risk_warning_keys",
            result.get("high_risk_review_keys", []),
        ),
        "warnings_by_key": result.get("warnings_by_key", {}),
        "warning_details_by_key": result.get("warning_details_by_key", {}),
        "bibtex_quality": result.get("bibtex_quality", empty_bibtex_quality_report()),
    }


def unresolved_keys(results: list[dict]) -> list[str]:
    return [result_key(result) for result in results if result.get("status") != "resolved"]


def bibliography_entries_written(result: dict) -> int:
    if not result.get("bibtex_output"):
        return 0
    if "entries_written" in result:
        return int(result.get("entries_written") or 0)
    return sum(1 for item in result.get("results", []) if item.get("bibtex"))


def compact_bibliography_summary(result: dict, report_output: Path | None, agent_report_output: Path | None = None) -> dict:
    return {
        "status": result["status"],
        "report_output": str(report_output) if report_output else None,
        "agent_report_output": str(agent_report_output) if agent_report_output else None,
        "markdown_output": result.get("markdown_output"),
        "bibtex_output": result.get("bibtex_output"),
        "rerun_command": result.get("rerun_command"),
        "count": result["count"],
        "source_count": result.get("source_count", result["count"]),
        "entries_written": bibliography_entries_written(result),
        "unresolved_count": result.get("unresolved_count", 0),
        "resolution_status_counts": result.get("resolution_status_counts", empty_resolution_status_counts()),
        "status_counts": result["status_counts"],
        "resolution_quality_counts": result.get("resolution_quality_counts", {}),
        "bibtex_quality": compact_bibtex_quality_summary(
            result.get("bibtex_quality", empty_bibtex_quality_report())
        ),
        "agent_summary": agent_bibliography_summary(result),
    }


def agent_bibliography_summary(result: dict) -> dict:
    review_needed_keys = [str(item.get("key")) for item in result.get("needs_review", []) if item.get("key") is not None]
    unresolved = unresolved_keys(result.get("results", []))
    bibtex_quality = result.get("bibtex_quality", empty_bibtex_quality_report())
    high_risk_warning_keys = [str(key) for key in result.get("high_risk_warning_keys", result.get("high_risk_review_keys", []))]
    bibtex_quality_keys = [str(key) for key in bibtex_quality.get("affected_keys", [])]
    attention_keys = dedupe_preserving_order(
        [
            *unresolved,
            *high_risk_warning_keys,
            *bibtex_quality_keys,
            *review_needed_keys,
        ]
    )
    high_attention_key_set = set(unresolved) | set(high_risk_warning_keys) | set(bibtex_quality_keys)
    lower_risk_review_keys = [key for key in review_needed_keys if key not in high_attention_key_set]
    return {
        "source_count": result.get("source_count", result.get("count", 0)),
        "entries_written": bibliography_entries_written(result),
        "unresolved_count": result.get("unresolved_count", len(unresolved)),
        "unresolved_keys": unresolved,
        "review_needed_keys": review_needed_keys,
        "review_reasons_by_key": review_reasons_by_key(result),
        "high_risk_warning_keys": high_risk_warning_keys,
        "bibtex_quality_keys": bibtex_quality_keys,
        "attention_keys": attention_keys,
        "lower_risk_review_count": len(lower_risk_review_keys),
        "artifacts": {
            "markdown_output": result.get("markdown_output"),
            "bibtex_output": result.get("bibtex_output"),
            "report_output": result.get("report_output"),
            "agent_report_output": result.get("agent_report_output"),
        },
        "bibtex_quality_status": bibtex_quality.get("status", "ok"),
        "bibtex_quality_finding_count": len(bibtex_quality.get("findings", [])),
    }


def compact_bibtex_quality_summary(bibtex_quality: dict) -> dict:
    return {
        "status": bibtex_quality.get("status", "ok"),
        "finding_count": len(bibtex_quality.get("findings", [])),
        "affected_key_count": len(bibtex_quality.get("affected_keys", [])),
    }


def review_reasons_by_key(result: dict) -> dict[str, list[str]]:
    reasons_by_key: dict[str, list[str]] = {}
    result_by_key = {result_key(item): item for item in result.get("results", [])}

    for item in result.get("needs_review", []):
        key = str(item.get("key") or item.get("index") or "unknown")
        if status := item.get("status"):
            if status != "resolved":
                add_review_reason(reasons_by_key, key, compact_review_reason_label(status))
        if quality := item.get("resolution_quality"):
            if quality in {"resolved_partial", "resolved_supplied"}:
                add_review_reason(reasons_by_key, key, compact_review_reason_label(quality))
        for reason in item.get("reasons", []):
            label = compact_review_reason_label(reason)
            if label != "warning":
                add_review_reason(reasons_by_key, key, label)

    warning_keys = set(result.get("warnings_by_key", {})) | set(result.get("warning_details_by_key", {}))
    for key in warning_keys:
        key = str(key)
        details = result.get("warning_details_by_key", {}).get(key, [])
        if details:
            for detail in sorted_warning_details(details):
                if isinstance(detail, dict):
                    add_review_reason(reasons_by_key, key, compact_warning_reason_label(detail.get("code")))
                else:
                    add_review_reason(reasons_by_key, key, "warning")
        elif result.get("warnings_by_key", {}).get(key):
            add_review_reason(reasons_by_key, key, "warning")

    for key, findings in result.get("bibtex_quality", {}).get("findings_by_key", {}).items():
        for finding in findings:
            if isinstance(finding, dict):
                add_review_reason(reasons_by_key, str(key), compact_bibtex_quality_label(finding.get("code")))

    for key, item in result_by_key.items():
        if item.get("status") != "resolved":
            add_review_reason(reasons_by_key, key, compact_review_reason_label(item.get("status") or "unresolved"))

    ordered_keys = dedupe_preserving_order(
        [
            *unresolved_keys(result.get("results", [])),
            *[str(key) for key in result.get("high_risk_warning_keys", result.get("high_risk_review_keys", []))],
            *[str(key) for key in result.get("bibtex_quality", {}).get("affected_keys", [])],
            *[str(item.get("key")) for item in result.get("needs_review", []) if item.get("key") is not None],
            *reasons_by_key.keys(),
        ]
    )
    return {key: reasons_by_key[key] for key in ordered_keys if key in reasons_by_key}


def add_review_reason(reasons_by_key: dict[str, list[str]], key: str, reason: str) -> None:
    if not reason:
        return
    reasons = reasons_by_key.setdefault(key, [])
    if reason not in reasons:
        reasons.append(reason)


def compact_review_reason_label(reason: object) -> str:
    labels = {
        "ambiguous": "ambiguous",
        "invalid": "invalid",
        "unresolved": "unresolved",
        "resolved_partial": "partial metadata",
        "resolved_supplied": "supplied metadata only",
        "supplied_metadata": "supplied metadata only",
        "missing_authors": "missing author",
        "missing_year": "missing year",
        "warnings": "warning",
    }
    return labels.get(str(reason), str(reason).replace("_", " "))


def compact_warning_reason_label(code: object) -> str:
    labels = {
        "metadata_conflict": "metadata conflict",
        "identifier_lookup_failed": "identifier lookup failed",
        "non_record_platform_page": "non-record page",
        "file_download_url_not_canonical": "file/download URL",
        "supplied_metadata_field_fill": "supplied metadata fill",
        "translation_server_failed": "Zotero lookup failed",
        "zotero_translation_server_not_configured": "Zotero not configured",
        "unsupported_source_type": "unsupported source type",
    }
    return labels.get(str(code), str(code).replace("_", " "))


def compact_bibtex_quality_label(code: object) -> str:
    labels = {
        "bibtex_duplicate_key": "duplicate BibTeX key",
        "bibtex_missing_important_field": "missing BibTeX field",
        "bibtex_mojibake_suspected": "encoding artifact",
        "bibtex_structure_invalid": "invalid BibTeX",
    }
    return labels.get(str(code), str(code).replace("_", " "))


def high_risk_needs_review_keys(needs_review: list[dict]) -> list[str]:
    high_risk_keys = []
    for item in needs_review:
        key = item.get("key")
        if key is None:
            continue
        if item.get("status") != "resolved" or "warnings" in item.get("reasons", []):
            high_risk_keys.append(str(key))
    return high_risk_keys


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
        if item.get("priority_review") == "high":
            summary = f"High-risk review: {summary}"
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
        for warning_detail in sorted_warning_details(warning_details_by_key.get(key, [])):
            if not isinstance(warning_detail, dict):
                continue
            message = str(warning_detail.get("message") or "").strip()
            code = str(warning_detail.get("code") or "warning").strip()
            severity = str(warning_detail.get("severity") or "").strip()
            rendered_warning_messages.add(message)
            label = "High-risk warning" if warning_priority(warning_detail) >= 100 else "Warning"
            severity_text = f" ({severity})" if severity else ""
            lines.append(f"  - {label} `{code}`{severity_text}: {message or code}")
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
    bibtex_quality: dict | None = None,
    include_unresolved_summary: bool = False,
) -> str:
    review_by_key = review_items_by_key(needs_review or [])
    quality_by_key = (bibtex_quality or {}).get("findings_by_key", {})
    entries = []
    high_risk_summary = bibtex_high_risk_review_summary(needs_review or [], warning_details_by_key or {})
    if high_risk_summary:
        entries.append(high_risk_summary)
    for result in results:
        if not result.get("bibtex"):
            continue
        comments = bibtex_review_comments(
            result,
            review_by_key.get(result_key(result), {}),
            warnings_by_key or {},
            warning_details_by_key or {},
            quality_by_key,
        )
        entry = str(result["bibtex"]).strip()
        entries.append("\n".join([*comments, entry]) if comments else entry)
    if include_unresolved_summary:
        summary = bibtex_unresolved_summary(needs_review or [], warnings_by_key or {}, warning_details_by_key or {})
        if summary:
            entries.append(summary)
    if entries and bibtex_quality and bibtex_quality.get("status") != "ok":
        entries.append(bibtex_quality_summary_comments(bibtex_quality))
    return "\n\n".join(entries).rstrip() + ("\n" if entries else "")


def bibtex_unresolved_summary(needs_review: list[dict], warnings_by_key: dict, warning_details_by_key: dict) -> str:
    summary_items = [
        item
        for item in needs_review
        if item.get("status") != "resolved"
    ]
    if not summary_items:
        return ""

    lines = ["% Yada unresolved/review summary:"]
    for item in sorted_needs_review_for_display(summary_items):
        key = str(item.get("key") or item.get("index") or "unknown")
        status = item.get("status") or "unknown"
        quality = item.get("resolution_quality")
        reasons = [review_reason_label(reason) for reason in item.get("reasons", [])]
        details = [f"status={status}"]
        if quality:
            details.append(f"quality={quality}")
        if reasons:
            details.append(f"reasons={', '.join(reasons)}")
        prefix = "HIGH-RISK " if item.get("priority_review") == "high" else ""
        lines.append(f"% - {prefix}{bibtex_comment_text(key)}: {bibtex_comment_text('; '.join(details))}")
        for warning in warnings_by_key.get(key, []):
            lines.append(f"%   warning: {bibtex_comment_text(str(warning))}")
        for warning_detail in sorted_warning_details(warning_details_by_key.get(key, [])):
            if isinstance(warning_detail, dict):
                code = warning_detail.get("code") or "warning"
                message = warning_detail.get("message") or code
                label = "HIGH-RISK warning" if warning_priority(warning_detail) >= 100 else "warning"
                lines.append(f"%   {label} {bibtex_comment_text(str(code))}: {bibtex_comment_text(str(message))}")
    return "\n".join(lines)


def bibtex_high_risk_review_summary(needs_review: list[dict], warning_details_by_key: dict) -> str:
    high_risk_items = [item for item in needs_review if item.get("priority_review") == "high"]
    if not high_risk_items:
        return ""

    lines = ["% Yada high-risk review summary:"]
    for item in high_risk_items:
        key = str(item.get("key") or item.get("index") or "unknown")
        for warning_detail in sorted_warning_details(warning_details_by_key.get(key, [])):
            if not isinstance(warning_detail, dict) or warning_priority(warning_detail) < 100:
                continue
            code = warning_detail.get("code") or "warning"
            lines.append(f"% - {bibtex_comment_text(key)} HIGH-RISK warning {bibtex_comment_text(str(code))}")
    return "\n".join(lines) if len(lines) > 1 else ""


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
    quality_by_key: dict | None = None,
) -> list[str]:
    if result.get("status") != "resolved":
        return []

    reasons = bibtex_review_reasons(result, review_item, warnings_by_key, warning_details_by_key, quality_by_key or {})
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
    quality_by_key: dict,
) -> list[str]:
    key = result_key(result)
    warning_details = sorted_warning_details(result.get("warning_details") or warning_details_by_key.get(key, []))
    high_warning_reasons = []
    routine_warning_reasons = []
    for detail in warning_details:
        if not isinstance(detail, dict):
            continue
        code = str(detail.get("code") or "warning")
        if warning_priority(detail) >= 100:
            high_warning_reasons.append(f"HIGH-RISK warning {code}")
        else:
            routine_warning_reasons.append(f"warning {code}")

    reasons = [*high_warning_reasons]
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
    reasons.extend(routine_warning_reasons)
    if (result.get("warnings") or warnings_by_key.get(key)) and not warning_details:
        reasons.append("warnings")
    for finding in quality_by_key.get(key, []):
        if isinstance(finding, dict) and finding.get("code"):
            reasons.append(f"BibTeX quality {finding['code']}")
    return dedupe_preserving_order(reasons)


def bibtex_quality_summary_comments(bibtex_quality: dict) -> str:
    finding_count = len(bibtex_quality.get("findings", []))
    affected_keys = bibtex_quality.get("affected_keys", [])
    key_text = ", ".join(str(key) for key in affected_keys) if affected_keys else "unknown"
    return "% Yada review: " + bibtex_comment_text(
        f"BibTeX quality summary: {finding_count} finding{'s' if finding_count != 1 else ''} affecting {key_text}"
    )


def bibtex_review_actions(result: dict, warning_details_by_key: dict) -> list[str]:
    key = result_key(result)
    actions = []
    for detail in sorted_warning_details(result.get("warning_details") or warning_details_by_key.get(key, [])):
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


def sorted_needs_review_for_display(needs_review: list[dict]) -> list[dict]:
    return sorted(needs_review, key=lambda item: 0 if item.get("priority_review") == "high" else 1)


def empty_bibtex_quality_report() -> dict:
    return {
        "status": "ok",
        "finding_count": 0,
        "affected_keys": [],
        "findings": [],
        "findings_by_key": {},
    }


def check_bibtex_quality(results: list[dict]) -> dict:
    findings: list[dict] = []
    key_occurrences: dict[str, list[dict]] = {}

    for result in results:
        bibtex = str(result.get("bibtex") or "")
        parsed = parse_bibtex_entry(bibtex)
        parsed["result"] = result
        key = parsed.get("key") or result_key(result)
        key_occurrences.setdefault(str(key), []).append(result)

        for message in parsed.get("structural_errors", []):
            findings.append(
                bibtex_quality_finding(
                    result,
                    code="bibtex_structure_invalid",
                    message=message,
                    entry_type=parsed.get("entry_type"),
                    suggested_actions=["Inspect the generated BibTeX entry and retry with stronger source metadata if needed."],
                )
            )

        for field, value in sorted(parsed.get("fields", {}).items()):
            marker = mojibake_marker(value)
            if marker:
                findings.append(
                    bibtex_quality_finding(
                        result,
                        code="bibtex_mojibake_suspected",
                        message=f"Field `{field}` contains likely mojibake or replacement characters.",
                        entry_type=parsed.get("entry_type"),
                        field=field,
                        details={"marker": marker},
                        suggested_actions=["Verify the source encoding and correct the affected BibTeX field before publishing."],
                    )
                )

        for missing_field in missing_important_bibtex_fields(parsed):
            findings.append(
                bibtex_quality_finding(
                    result,
                    code="bibtex_missing_important_field",
                    message=f"@{parsed.get('entry_type') or 'unknown'} entry is missing important field `{missing_field}`.",
                    entry_type=parsed.get("entry_type"),
                    field=missing_field,
                    suggested_actions=["Check the source metadata and add the missing field when available."],
                )
            )

    for key, occurrences in sorted(key_occurrences.items()):
        if key and len(occurrences) > 1:
            for result in occurrences:
                findings.append(
                    bibtex_quality_finding(
                        result,
                        code="bibtex_duplicate_key",
                        message=f"BibTeX key `{key}` appears {len(occurrences)} times in the generated bibliography.",
                        suggested_actions=["Assign unique citation keys before using this bibliography."],
                    )
                )

    if not findings:
        return empty_bibtex_quality_report()

    findings_by_key: dict[str, list[dict]] = {}
    for finding in findings:
        findings_by_key.setdefault(str(finding.get("key") or "unknown"), []).append(finding)
    return {
        "status": "needs_review",
        "finding_count": len(findings),
        "affected_keys": sorted(findings_by_key),
        "findings": findings,
        "findings_by_key": findings_by_key,
    }


def bibtex_quality_finding(
    result: dict,
    *,
    code: str,
    message: str,
    entry_type: object = None,
    field: str | None = None,
    details: dict | None = None,
    suggested_actions: list[str] | None = None,
) -> dict:
    finding = {
        "code": code,
        "severity": "warning",
        "key": result_key(result),
        "index": result.get("index"),
        "message": message,
        "suggested_actions": suggested_actions or [],
    }
    if entry_type:
        finding["entry_type"] = str(entry_type)
    if field:
        finding["field"] = field
    if details:
        finding["details"] = details
    return finding


IMPORTANT_BIBTEX_FIELDS_BY_TYPE = {
    "article": ("author", "title", "journal", "year"),
    "book": ("title", "year", "publisher"),
    "inbook": ("author", "title", "chapter", "publisher", "year"),
    "incollection": ("author", "title", "booktitle", "publisher", "year"),
    "inproceedings": ("author", "title", "booktitle", "year"),
    "conference": ("author", "title", "booktitle", "year"),
    "techreport": ("author", "title", "institution", "year"),
    "phdthesis": ("author", "title", "school", "year"),
    "mastersthesis": ("author", "title", "school", "year"),
    "misc": ("title",),
}


def missing_important_bibtex_fields(parsed: dict) -> list[str]:
    entry_type = str(parsed.get("entry_type") or "").lower()
    fields = parsed.get("fields", {})
    required = IMPORTANT_BIBTEX_FIELDS_BY_TYPE.get(entry_type)
    if not required:
        return []

    missing = [field for field in required if not fields.get(field)]
    if entry_type == "book" and "author" not in fields and "editor" not in fields:
        missing.append("author_or_editor")
    return missing


MOJIBAKE_MARKERS = (
    "\ufffd",
    "\u00c3",
    "\u00c2",
    "\u00e2\u20ac",
    "\u00e2\u20ac\u2122",
    "\u00e2\u20ac\u0153",
    "\u00e2\u20ac\ufffd",
    "\u00e2\u20ac\u201c",
    "\u00e2\u20ac\u201d",
    "\u00f0\u0178",
)


def mojibake_marker(value: str) -> str | None:
    return next((marker for marker in MOJIBAKE_MARKERS if marker in value), None)


def parse_bibtex_entry(bibtex: str) -> dict:
    text = bibtex.strip()
    errors: list[str] = []
    if not text:
        return {"entry_type": None, "key": None, "fields": {}, "structural_errors": ["BibTeX entry is empty."]}

    brace_error = balanced_braces_error(text)
    if brace_error:
        errors.append(brace_error)

    match = re.search(r"@([A-Za-z]+)\s*([\{\(])", text)
    if not match:
        return {
            "entry_type": None,
            "key": None,
            "fields": {},
            "structural_errors": [*errors, "BibTeX entry does not start with a recognizable @type{key, ...} structure."],
        }

    entry_type = match.group(1).lower()
    opener = match.group(2)
    closer = "}" if opener == "{" else ")"
    body_start = match.end()
    body_end = matching_entry_close(text, body_start - 1, opener, closer)
    if body_end is None:
        body_end = len(text)
        errors.append(f"BibTeX @{entry_type} entry is missing its closing `{closer}`.")

    body = text[body_start:body_end]
    key, fields_text = split_bibtex_key_and_fields(body)
    if not key:
        errors.append(f"BibTeX @{entry_type} entry is missing a citation key.")
    elif re.search(r"\s", key):
        errors.append(f"BibTeX key `{key}` contains whitespace.")

    fields, field_errors = parse_bibtex_fields(fields_text)
    errors.extend(field_errors)
    return {
        "entry_type": entry_type,
        "key": key,
        "fields": fields,
        "structural_errors": dedupe_preserving_order(errors),
    }


def balanced_braces_error(text: str) -> str | None:
    depth = 0
    for char in text:
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth < 0:
                return "BibTeX entry has a closing brace without a matching opening brace."
    if depth:
        return "BibTeX entry has unbalanced braces."
    return None


def matching_entry_close(text: str, opener_index: int, opener: str, closer: str) -> int | None:
    depth = 0
    for index in range(opener_index, len(text)):
        char = text[index]
        if char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0:
                return index
    return None


def split_bibtex_key_and_fields(body: str) -> tuple[str | None, str]:
    comma = body.find(",")
    if comma == -1:
        return body.strip() or None, ""
    return body[:comma].strip() or None, body[comma + 1 :]


def parse_bibtex_fields(text: str) -> tuple[dict[str, str], list[str]]:
    fields: dict[str, str] = {}
    errors: list[str] = []
    index = 0
    while index < len(text):
        match = re.search(r"([A-Za-z][A-Za-z0-9_-]*)\s*=", text[index:])
        if not match:
            break
        name = match.group(1).lower()
        value_start = index + match.end()
        while value_start < len(text) and text[value_start].isspace():
            value_start += 1
        value, value_end, error = read_bibtex_field_value(text, value_start)
        if error:
            errors.append(f"BibTeX field `{name}` {error}")
        fields[name] = value.strip()
        index = value_end + 1
    return fields, dedupe_preserving_order(errors)


def read_bibtex_field_value(text: str, start: int) -> tuple[str, int, str | None]:
    if start >= len(text):
        return "", start, "has no value."
    opener = text[start]
    if opener == "{":
        depth = 1
        index = start + 1
        while index < len(text):
            if text[index] == "{":
                depth += 1
            elif text[index] == "}":
                depth -= 1
                if depth == 0:
                    return text[start + 1 : index], index, None
            index += 1
        return text[start + 1 :], len(text), "has an unterminated braced value."
    if opener == '"':
        index = start + 1
        while index < len(text):
            if text[index] == '"' and text[index - 1] != "\\":
                return text[start + 1 : index], index, None
            index += 1
        return text[start + 1 :], len(text), "has an unterminated quoted value."

    comma = text.find(",", start)
    if comma == -1:
        comma = len(text)
    return text[start:comma], comma, None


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
