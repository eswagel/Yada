from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .cli import load_batch_entries, resolve_batch


URL_RE = re.compile(r"https?://[^\s)>\]]+")


def load_bibliography_entries(path: Path) -> list[dict]:
    if path.suffix.lower() in {".json", ".jsonl"}:
        return load_batch_entries(path)
    return entries_from_references_markdown(path.read_text(encoding="utf-8-sig"))


def entries_from_references_markdown(text: str) -> list[dict]:
    entries: list[dict] = []
    section: str | None = None
    current: list[str] = []

    def flush() -> None:
        if current:
            entry = entry_from_markdown_block(current, section=section)
            if entry:
                entries.append(entry)
            current.clear()

    for line in text.splitlines():
        if line.startswith("## ") and not line.startswith("### "):
            flush()
            section = line[3:].strip()
            continue
        if line.startswith("### "):
            flush()
            current.append(line)
            continue
        if current:
            current.append(line)
    flush()
    return entries


def entry_from_markdown_block(lines: list[str], *, section: str | None) -> dict | None:
    heading = lines[0].lstrip("#").strip()
    body = "\n".join(lines[1:])
    link = first_url_from_field(body, "Link") or first_url(body)
    citation = field_value(body, "Citation")
    title = quoted_title(heading) or quoted_title(citation or "") or title_from_heading(heading)
    year = year_from_text(heading) or year_from_text(citation or "")
    authors = authors_from_citation(citation) or authors_from_heading(heading)

    entry: dict[str, Any] = {
        "title": title,
        "year": year,
        "authors": authors,
        "url": link,
        "section": section,
        "summary": first_meaningful_paragraph(body),
    }
    if link and (arxiv := arxiv_from_text(link)):
        entry["arxiv"] = arxiv
    if link and (doi := doi_from_text(link)):
        entry["doi"] = doi
    entry = {key: value for key, value in entry.items() if value}
    if not any(entry.get(field) for field in ("doi", "url", "arxiv", "title")):
        return None
    if "key" not in entry and title:
        entry["key"] = citation_key(authors, title, year)
    return entry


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


def first_url_from_field(text: str, field: str) -> str | None:
    if value := field_value(text, field):
        return first_url(value)
    return None


def first_url(text: str) -> str | None:
    match = URL_RE.search(text)
    return match.group(0).rstrip(".,") if match else None


def field_value(text: str, field: str) -> str | None:
    pattern = rf"^\s*\*\*{re.escape(field)}:\*\*\s*(.+?)\s*$"
    match = re.search(pattern, text, flags=re.IGNORECASE | re.MULTILINE)
    return match.group(1).strip() if match else None


def quoted_title(text: str) -> str | None:
    for pattern in (r'"([^"]+)"', r"\u201c([^\u201d]+)\u201d"):
        if match := re.search(pattern, text):
            return clean_text(match.group(1))
    return None


def title_from_heading(heading: str) -> str | None:
    title = re.sub(r"\(\d{4}\)\s*$", "", heading).strip()
    title = re.split(r"\s+--\s+|\s+\u2014\s+|\s+-\s+", title, maxsplit=1)[-1].strip()
    return clean_text(title) if title else None


def year_from_text(text: str) -> str | None:
    match = re.search(r"\b(19|20)\d{2}\b", text)
    return match.group(0) if match else None


def authors_from_citation(citation: str | None) -> list[str]:
    if not citation:
        return []
    lead = citation.split(",", 1)[0].strip()
    return split_author_text(lead)


def authors_from_heading(heading: str) -> list[str]:
    lead = re.split(r"\s+--\s+|\s+\u2014\s+|\s+-\s+", heading, maxsplit=1)[0]
    lead = re.sub(r"\bet al\.\b", "", lead, flags=re.IGNORECASE).strip()
    return split_author_text(lead)


def split_author_text(text: str) -> list[str]:
    text = text.replace(" and ", " & ")
    return [clean_text(part) for part in re.split(r"\s*&\s*|\s*,\s*(?=[A-Z])", text) if clean_text(part)]


def first_meaningful_paragraph(text: str) -> str | None:
    skip_prefixes = ("**Citation:**", "**Link:**")
    for block in re.split(r"\n\s*\n", text):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines or any(lines[0].startswith(prefix) for prefix in skip_prefixes):
            continue
        if lines[0].startswith("**"):
            continue
        return clean_text(" ".join(lines))
    return None


def arxiv_from_text(text: str) -> str | None:
    match = re.search(r"(?:arxiv\.org/(?:abs|pdf)/|arxiv:)(\d{4}\.\d{4,5}(?:v\d+)?)", text, re.IGNORECASE)
    return match.group(1) if match else None


def doi_from_text(text: str) -> str | None:
    match = re.search(r"(?:doi\.org/|doi:\s*)?(10\.\d{4,9}/[^\s)>,]+)", text, re.IGNORECASE)
    return match.group(1).rstrip(".,") if match else None


def citation_key(authors: list[str], title: str, year: str | None) -> str:
    lead = authors[0].split()[-1] if authors else "source"
    words = [word.lower() for word in re.findall(r"[A-Za-z0-9]+", title) if len(word) > 2]
    stem = "".join([lead.lower(), *(word.capitalize() for word in words[:2]), year or ""])
    return re.sub(r"[^A-Za-z0-9]+", "", stem) or "source"


def clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()
