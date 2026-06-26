from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Resolve citation metadata from public web metadata.")
    parser.add_argument("command", choices=["cite", "resolve"])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--doi")
    source.add_argument("--url")
    source.add_argument("--title")
    parser.add_argument("--style", default="apa", help="Currently only APA-like formatting is implemented.")
    args = parser.parse_args(argv)

    result = resolve_source(doi=args.doi, url=args.url, title=args.title, style=args.style)
    if args.command == "cite" and result["status"] == "resolved":
        result = {
            "status": "resolved",
            "style": result["style"],
            "resolved_by": result["resolved_by"],
            "metadata_provider": result["metadata_provider"],
            "input": result["input"],
            "formatted_citation": result["formatted_citation"],
            "formatted_bibliography_entry": result["formatted_bibliography_entry"],
            "message": result["message"],
        }

    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0 if result["status"] == "resolved" else 2


def resolve_source(*, doi: str | None, url: str | None, title: str | None, style: str) -> dict[str, Any]:
    input_value = {key: value for key, value in {"doi": doi, "url": url, "title": title}.items() if value}
    try:
        if doi:
            work = crossref_work(doi)
        elif url:
            query = bibliographic_query_from_url(url)
            if query:
                work = crossref_query(query)
            else:
                found_doi = doi_from_url(url)
                if not found_doi:
                    raise CitationError("Could not extract a DOI or searchable article token from the URL.")
                work = crossref_work(found_doi)
        elif title:
            work = crossref_query(title)
        else:
            raise CitationError("Provide a DOI, URL, or title.")
    except CitationError as exc:
        return {"status": "unresolved", "input": input_value, "message": str(exc)}

    item = item_from_crossref(work)
    return {
        "status": "resolved",
        "style": style,
        "resolved_by": "web-metadata",
        "metadata_provider": "Crossref",
        "input": input_value,
        **item,
        "message": "Resolved from public metadata. Verify against Zotero or publisher metadata for final manuscripts.",
    }


def crossref_work(doi: str) -> dict[str, Any]:
    encoded = urllib.parse.quote(clean_doi(doi), safe="")
    data = request_json_cached(f"https://api.crossref.org/works/{encoded}")
    return data["message"]


def crossref_query(query: str) -> dict[str, Any]:
    params = urllib.parse.urlencode({"rows": "1", "query.bibliographic": query})
    data = request_json_cached(f"https://api.crossref.org/works?{params}")
    items = data.get("message", {}).get("items", [])
    if not items:
        raise CitationError(f"Crossref found no works for query: {query}")
    return items[0]


def request_json_cached(url: str) -> dict[str, Any]:
    cache_dir = Path.cwd() / ".yada-cache"
    cache_path = cache_dir / f"{hashlib.sha256(url.encode('utf-8')).hexdigest()}.json"
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    request = urllib.request.Request(url, headers={"User-Agent": "YadaSkill/0.1 (mailto:none@example.com)"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError) as exc:
        raise CitationError(f"Could not fetch public metadata: {exc}") from exc

    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data


def doi_from_url(url: str) -> str | None:
    parsed = urllib.parse.urlsplit(url)
    if parsed.netloc.lower() in {"doi.org", "dx.doi.org"}:
        return parsed.path.strip("/")

    request = urllib.request.Request(url, headers={"User-Agent": "YadaSkill/0.1 (mailto:none@example.com)"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            charset = response.headers.get_content_charset() or "utf-8"
            body = response.read().decode(charset, errors="replace")
    except (urllib.error.URLError, urllib.error.HTTPError) as exc:
        raise CitationError(f"Could not fetch URL metadata: {exc}") from exc

    patterns = (
        r'<meta[^>]+name=["\']citation_doi["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']citation_doi["\']',
        r"\b10\.\d{4,9}/[-._;()/:A-Z0-9]+\b",
    )
    for pattern in patterns:
        match = re.search(pattern, body, flags=re.IGNORECASE)
        if match:
            return clean_doi(html.unescape(match.group(1)))
    return None


def item_from_crossref(work: dict[str, Any]) -> dict[str, Any]:
    doi = clean_doi(work.get("DOI", ""))
    title = first(work.get("title")) or "Untitled"
    authors = [author_name(author) for author in work.get("author", [])]
    authors = [author for author in authors if author]
    year = year_from_crossref(work)
    url = work.get("URL") or (f"https://doi.org/{doi}" if doi else None)
    citation_key = citation_key_for(authors, title, year)
    return {
        "citation_key": citation_key,
        "title": title,
        "authors": authors,
        "year": year,
        "doi": doi,
        "url": url,
        "csl_json": csl_json_for(work, citation_key),
        "bibtex": bibtex_for(work, citation_key),
        "formatted_citation": formatted_citation(authors, year),
        "formatted_bibliography_entry": formatted_bibliography(work, authors, year),
    }


def csl_json_for(work: dict[str, Any], citation_key: str) -> dict[str, Any]:
    return {
        "id": citation_key,
        "type": "article-journal" if work.get("type") == "journal-article" else work.get("type", "article"),
        "title": first(work.get("title")),
        "author": [
            {"given": author.get("given"), "family": author.get("family")}
            for author in work.get("author", [])
            if author.get("given") or author.get("family")
        ],
        "issued": {"date-parts": [[int(year)]]} if (year := year_from_crossref(work)) else None,
        "container-title": first(work.get("container-title")),
        "volume": work.get("volume"),
        "issue": work.get("issue"),
        "page": work.get("page"),
        "DOI": clean_doi(work.get("DOI", "")) or None,
        "URL": work.get("URL"),
    }


def formatted_citation(authors: list[str], year: str | None) -> str:
    if not authors:
        return f"({year})" if year else ""
    lead = authors[0].split()[-1]
    if len(authors) == 2:
        lead = f"{lead} & {authors[1].split()[-1]}"
    elif len(authors) > 2:
        lead = f"{lead} et al."
    return f"({lead}, {year})" if year else f"({lead})"


def formatted_bibliography(work: dict[str, Any], authors: list[str], year: str | None) -> str:
    author_text = format_authors_apa(authors)
    title = first(work.get("title")) or "Untitled"
    journal = first(work.get("container-title"))
    volume = work.get("volume")
    issue = work.get("issue")
    page = work.get("page")
    doi = clean_doi(work.get("DOI", ""))
    parts = []
    if author_text:
        parts.append(f"{author_text} ({year})." if year else f"{author_text}.")
    parts.append(f"{title}.")
    if journal:
        journal_part = journal
        if volume:
            journal_part += f", {volume}"
            if issue:
                journal_part += f"({issue})"
        if page:
            journal_part += f", {page}"
        parts.append(f"{journal_part}.")
    if doi:
        parts.append(f"https://doi.org/{doi}")
    return " ".join(parts)


def bibtex_for(work: dict[str, Any], citation_key: str) -> str:
    fields = {
        "title": first(work.get("title")),
        "author": " and ".join(bibtex_author(author) for author in work.get("author", [])),
        "year": year_from_crossref(work),
        "journal": first(work.get("container-title")),
        "volume": work.get("volume"),
        "number": work.get("issue"),
        "pages": work.get("page"),
        "doi": clean_doi(work.get("DOI", "")),
        "url": work.get("URL"),
    }
    lines = [f"@article{{{citation_key},"]
    for key, value in fields.items():
        if value:
            lines.append(f"  {key} = {{{value}}},")
    lines[-1] = lines[-1].rstrip(",")
    lines.append("}")
    return "\n".join(lines)


def bibliographic_query_from_url(url: str) -> str | None:
    parsed = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qs(parsed.query)
    for key in ("uri", "id", "article"):
        if query.get(key):
            return query[key][0]
    path_bits = [bit for bit in parsed.path.split("/") if bit]
    return path_bits[-1] if path_bits else None


def format_authors_apa(authors: list[str]) -> str:
    if not authors:
        return ""
    if len(authors) == 1:
        return apa_name(authors[0])
    return ", ".join(apa_name(author) for author in authors[:-1]) + f", & {apa_name(authors[-1])}"


def apa_name(name: str) -> str:
    parts = name.split()
    if len(parts) == 1:
        return name
    return f"{parts[-1]}, {' '.join(f'{part[0]}.' for part in parts[:-1] if part)}"


def author_name(author: dict[str, Any]) -> str:
    return " ".join(part for part in [author.get("given"), author.get("family")] if part)


def bibtex_author(author: dict[str, Any]) -> str:
    family = author.get("family")
    given = author.get("given")
    return f"{family}, {given}" if family and given else family or given or ""


def citation_key_for(authors: list[str], title: str, year: str | None) -> str:
    lead = authors[0].split()[-1] if authors else "source"
    words = re.findall(r"[A-Za-z0-9]+", title)
    return re.sub(r"[^A-Za-z0-9]+", "", f"{lead}{words[0] if words else ''}{year or ''}") or "source"


def year_from_crossref(work: dict[str, Any]) -> str | None:
    for key in ("published-print", "published-online", "published", "issued", "created"):
        parts = work.get(key, {}).get("date-parts")
        if parts and parts[0]:
            return str(parts[0][0])
    return None


def first(values: Any) -> str | None:
    if isinstance(values, list) and values:
        return values[0]
    return values if isinstance(values, str) else None


def clean_doi(value: str) -> str:
    value = value.strip()
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value, flags=re.IGNORECASE)
    value = re.sub(r"^doi:\s*", "", value, flags=re.IGNORECASE)
    return value.rstrip(".,;")


class CitationError(RuntimeError):
    pass


if __name__ == "__main__":
    raise SystemExit(main())

