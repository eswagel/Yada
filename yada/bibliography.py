from __future__ import annotations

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
) -> dict:
    batch = resolve_batch(entries, resolver=resolver, style=style, source_path=source_path)
    preserve_bibliography_fields(batch["results"], entries)
    resolved = [item for item in batch["results"] if item.get("status") == "resolved"]
    unresolved = [item for item in batch["results"] if item.get("status") != "resolved"]
    markdown = bibliography_markdown(batch["results"])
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
        "markdown_output": str(markdown_output) if markdown_output else None,
        "bibtex_output": str(bibtex_output) if bibtex_output else None,
        "resolved_count": len(resolved),
        "unresolved_count": len(unresolved),
        "results": batch["results"],
    }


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


def bibliography_markdown(results: list[dict]) -> str:
    lines = ["# Bibliography", ""]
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

