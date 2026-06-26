from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Resolve citation metadata from public web metadata.")
    parser.add_argument("command", choices=["cite", "resolve"])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--doi")
    source.add_argument("--url")
    source.add_argument("--arxiv")
    source.add_argument("--title")
    parser.add_argument("--style", default="apa", help="Currently only APA-like formatting is implemented.")
    parser.add_argument("--bibtex-only", action="store_true", help="Print only the resolved BibTeX entry.")
    parser.add_argument("--key", help="Override the generated citation key.")
    parser.add_argument("--no-cache", action="store_true", help="Do not read or write Yada's metadata cache.")
    parser.add_argument("--cache-dir", help="Override the metadata cache directory.")
    parser.add_argument(
        "--translation-server-url",
        default=os.environ.get("YADA_TRANSLATION_SERVER_URL"),
        help="Optional Zotero translation-server base URL, for example http://127.0.0.1:1969.",
    )
    args = parser.parse_args(argv)

    result = resolve_source(
        doi=args.doi,
        url=args.url,
        arxiv=args.arxiv,
        title=args.title,
        style=args.style,
        cache_dir=Path(args.cache_dir) if args.cache_dir else None,
        use_cache=not args.no_cache,
        translation_server_url=args.translation_server_url,
    )
    if result["status"] == "resolved" and args.key:
        apply_key_override(result, args.key)
    if result["status"] == "resolved" and args.bibtex_only:
        sys.stdout.write(result["bibtex"] + "\n")
        return 0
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


def resolve_source(
    *,
    doi: str | None,
    url: str | None,
    arxiv: str | None,
    title: str | None,
    style: str,
    cache_dir: Path | None,
    use_cache: bool,
    translation_server_url: str | None,
) -> dict[str, Any]:
    input_value = {
        key: value
        for key, value in {"doi": doi, "url": url, "arxiv": arxiv, "title": title}.items()
        if value
    }
    try:
        if doi:
            item = doi_work(doi, cache_dir=cache_dir, use_cache=use_cache)
        elif arxiv:
            item = arxiv_work(arxiv, cache_dir=cache_dir, use_cache=use_cache)
        elif url:
            item = url_work(
                url,
                cache_dir=cache_dir,
                use_cache=use_cache,
                translation_server_url=translation_server_url,
            )
        elif title:
            work = crossref_query(title, expected_title=title, cache_dir=cache_dir, use_cache=use_cache)
            item = item_from_crossref(work)
        else:
            raise CitationError("Provide a DOI, URL, arXiv ID, or title.")
    except TranslationAmbiguous as exc:
        return {
            "status": "ambiguous",
            "input": input_value,
            "candidates": exc.candidates,
            "message": "Zotero translation-server returned multiple possible items. Choose one rather than guessing.",
        }
    except (CitationError, ValueError, ET.ParseError, json.JSONDecodeError) as exc:
        return {"status": "unresolved", "input": input_value, "message": str(exc)}

    return {
        "status": "resolved",
        "style": style,
        "resolved_by": "web-metadata",
        "metadata_provider": item["metadata_provider"],
        "input": input_value,
        **{key: value for key, value in item.items() if key != "metadata_provider"},
        "message": "Resolved from public metadata. Verify against publisher metadata for final manuscripts.",
    }


def url_work(
    url: str,
    *,
    cache_dir: Path | None,
    use_cache: bool,
    translation_server_url: str | None,
) -> dict[str, Any]:
    if arxiv_id := arxiv_id_from_text(url):
        return arxiv_work(arxiv_id, cache_dir=cache_dir, use_cache=use_cache)
    if is_pmlr_url(url):
        try:
            return pmlr_work(url, cache_dir=cache_dir, use_cache=use_cache)
        except CitationError:
            if translation_server_url:
                return translation_server_work(url, translation_server_url)
            raise
    if openreview_id := openreview_id_from_url(url):
        try:
            return openreview_work(openreview_id, url, cache_dir=cache_dir, use_cache=use_cache)
        except CitationError:
            if translation_server_url:
                return translation_server_work(url, translation_server_url)
            raise
    if (server := server_from_url(url)) and (bio_doi := biorxiv_doi_from_text(url)):
        return biorxiv_work(bio_doi, server, cache_dir=cache_dir, use_cache=use_cache)
    if query := bibliographic_query_from_url(url):
        return item_from_crossref(crossref_query(query, cache_dir=cache_dir, use_cache=use_cache))
    try:
        found_doi = doi_from_url(url)
    except CitationError:
        found_doi = None
    if found_doi:
        return doi_work(found_doi, cache_dir=cache_dir, use_cache=use_cache)
    if translation_server_url:
        return translation_server_work(url, translation_server_url)
    raise CitationError("Could not extract a DOI or supported repository identifier from the URL.")


def doi_work(doi: str, *, cache_dir: Path | None, use_cache: bool) -> dict[str, Any]:
    if biorxiv_doi_from_text(doi):
        errors = []
        for server in ("biorxiv", "medrxiv"):
            try:
                return biorxiv_work(doi, server, cache_dir=cache_dir, use_cache=use_cache)
            except CitationError as exc:
                errors.append(str(exc))
        raise CitationError("; ".join(errors))
    return item_from_crossref(crossref_work(doi, cache_dir=cache_dir, use_cache=use_cache))


def crossref_work(doi: str, *, cache_dir: Path | None, use_cache: bool) -> dict[str, Any]:
    encoded = urllib.parse.quote(clean_doi(doi), safe="")
    data = request_json_cached(f"https://api.crossref.org/works/{encoded}", cache_dir=cache_dir, use_cache=use_cache)
    return data["message"]


def crossref_query(
    query: str,
    *,
    cache_dir: Path | None,
    use_cache: bool,
    expected_title: str | None = None,
) -> dict[str, Any]:
    params = urllib.parse.urlencode({"rows": "1", "query.bibliographic": query})
    data = request_json_cached(f"https://api.crossref.org/works?{params}", cache_dir=cache_dir, use_cache=use_cache)
    items = data.get("message", {}).get("items", [])
    if not items:
        raise CitationError(f"Crossref found no works for query: {query}")
    work = items[0]
    if expected_title:
        score = title_similarity(expected_title, first(work.get("title")) or "")
        if score < 0.72:
            raise CitationError(f"Crossref candidate title did not match strongly enough ({score:.2f}).")
    return work


def arxiv_work(arxiv_id: str, *, cache_dir: Path | None, use_cache: bool) -> dict[str, Any]:
    clean_id = clean_arxiv_id(arxiv_id)
    if not clean_id:
        raise CitationError(f"Invalid arXiv identifier: {arxiv_id}")
    url = f"https://export.arxiv.org/api/query?{urllib.parse.urlencode({'id_list': clean_id})}"
    return item_from_arxiv(request_text_cached(url, cache_dir=cache_dir, use_cache=use_cache), clean_id)


def biorxiv_work(doi: str, server: str, *, cache_dir: Path | None, use_cache: bool) -> dict[str, Any]:
    clean = clean_doi(doi)
    encoded = urllib.parse.quote(clean, safe="/")
    data = request_json_cached(
        f"https://api.biorxiv.org/details/{server}/{encoded}/na/json",
        cache_dir=cache_dir,
        use_cache=use_cache,
    )
    rows = data.get("collection") or []
    if not rows:
        raise CitationError(f"{server} found no entry for DOI {clean}.")
    return item_from_biorxiv(rows[-1], server)


def pmlr_work(url: str, *, cache_dir: Path | None, use_cache: bool) -> dict[str, Any]:
    body = request_text_cached(url, cache_dir=cache_dir, use_cache=use_cache)
    bibtex = extract_pmlr_bibtex(body)
    if not bibtex:
        raise CitationError("PMLR page did not expose embedded BibTeX.")
    return item_from_bibtex(bibtex, url, provider="PMLR")


def openreview_work(
    note_id: str,
    source_url: str,
    *,
    cache_dir: Path | None,
    use_cache: bool,
) -> dict[str, Any]:
    errors = []
    for base_url in ("https://api2.openreview.net", "https://api.openreview.net"):
        for key in ("id", "forum"):
            api_url = f"{base_url}/notes?{urllib.parse.urlencode({key: note_id})}"
            try:
                data = request_json_cached(api_url, cache_dir=cache_dir, use_cache=use_cache)
                notes = data.get("notes") or []
                if len(notes) > 1:
                    raise TranslationAmbiguous([candidate_summary(item_from_openreview(note, source_url)) for note in notes])
                if notes:
                    return item_from_openreview(notes[0], source_url)
                errors.append(f"{base_url} returned no notes for {key}={note_id}.")
            except CitationError as exc:
                errors.append(str(exc))
    raise CitationError("; ".join(errors))


def translation_server_work(url: str, base_url: str) -> dict[str, Any]:
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/web",
        method="POST",
        data=url.encode("utf-8"),
        headers={"Content-Type": "text/plain", "User-Agent": "YadaSkill/0.1 (mailto:none@example.com)"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        if exc.code == 300:
            try:
                payload = json.loads(body)
            except json.JSONDecodeError as json_exc:
                raise CitationError("Translation server returned malformed multiple-choice data.") from json_exc
        else:
            raise CitationError(f"Translation server request failed with HTTP {exc.code}: {body}") from exc
    except urllib.error.URLError as exc:
        raise CitationError(f"Could not reach translation server at {base_url}.") from exc

    if isinstance(payload, dict) and payload.get("items"):
        candidates = [
            candidate_summary(item_from_zotero_translation({"key": key, **value}))
            for key, value in payload["items"].items()
        ]
        raise TranslationAmbiguous(candidates)
    if not isinstance(payload, list) or not payload:
        raise CitationError("Translation server returned no translated items.")
    items = [item_from_zotero_translation(item) for item in payload]
    if len(items) > 1:
        raise TranslationAmbiguous([candidate_summary(item) for item in items])
    return items[0]


def request_json_cached(url: str, *, cache_dir: Path | None, use_cache: bool) -> dict[str, Any]:
    return json.loads(request_text_cached(url, cache_dir=cache_dir, use_cache=use_cache))


def request_text_cached(url: str, *, cache_dir: Path | None, use_cache: bool) -> str:
    if not use_cache:
        return request_text(url)
    resolved_cache_dir = cache_dir or default_cache_dir()
    cache_path = resolved_cache_dir / f"{hashlib.sha256(url.encode('utf-8')).hexdigest()}.json"
    if cache_path.exists():
        return cache_path.read_text(encoding="utf-8")
    text = request_text(url)
    resolved_cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(text, encoding="utf-8")
    return text


def request_text(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "YadaSkill/0.1 (mailto:none@example.com)"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            charset = response.headers.get_content_charset() or "utf-8"
            return response.read().decode(charset, errors="replace")
    except (urllib.error.URLError, urllib.error.HTTPError) as exc:
        raise CitationError(f"Could not fetch public metadata: {exc}") from exc


def doi_from_url(url: str) -> str | None:
    parsed = urllib.parse.urlsplit(url)
    if parsed.netloc.lower() in {"doi.org", "dx.doi.org"}:
        return parsed.path.strip("/")

    body = request_text(url)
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
    return item_payload(
        provider="Crossref",
        citation_key=citation_key,
        title=title,
        authors=authors,
        year=year,
        doi=doi,
        url=url,
        work=work,
    )


def item_from_arxiv(feed_xml: str, arxiv_id: str) -> dict[str, Any]:
    ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    root = ET.fromstring(feed_xml)
    entry = root.find("atom:entry", ns)
    if entry is None:
        raise CitationError(f"arXiv found no entry for {arxiv_id}.")
    title = xml_text(entry.find("atom:title", ns))
    authors = [xml_text(author.find("atom:name", ns)) for author in entry.findall("atom:author", ns)]
    authors = [author for author in authors if author]
    published = xml_text(entry.find("atom:published", ns))
    year = published[:4] if re.match(r"^\d{4}", published) else None
    doi = xml_text(entry.find("arxiv:doi", ns)) or None
    url = f"https://arxiv.org/abs/{arxiv_id}"
    work = {
        "title": [title],
        "author": [name_to_crossref_author(author) for author in authors],
        "published-online": {"date-parts": [[year]]} if year else {},
        "container-title": ["arXiv"],
        "DOI": doi or "",
        "URL": url,
        "type": "posted-content",
        "archivePrefix": "arXiv",
        "eprint": arxiv_id,
    }
    return item_payload(
        provider="arXiv",
        citation_key=citation_key_for(authors, title, year),
        title=title,
        authors=authors,
        year=year,
        doi=doi,
        url=url,
        work=work,
    )


def item_from_biorxiv(row: dict[str, Any], server: str) -> dict[str, Any]:
    doi = clean_doi(row.get("doi", ""))
    title = row.get("title") or "Untitled"
    authors = split_biorxiv_authors(row.get("authors", ""))
    year = year_from_date(row.get("date"))
    url = f"https://doi.org/{doi}" if doi else None
    work = {
        "title": [title],
        "author": [name_to_crossref_author(author) for author in authors],
        "published-online": {"date-parts": [[year]]} if year else {},
        "container-title": [server],
        "DOI": doi,
        "URL": url,
        "type": "posted-content",
        "archivePrefix": server,
        "eprint": doi,
    }
    return item_payload(
        provider=server,
        citation_key=citation_key_for(authors, title, year),
        title=title,
        authors=authors,
        year=year,
        doi=doi,
        url=url,
        work=work,
    )


def item_from_zotero_translation(item: dict[str, Any]) -> dict[str, Any]:
    data = item.get("data", item)
    title = data.get("title") or "Untitled"
    authors = [zotero_creator_name(creator) for creator in data.get("creators", [])]
    authors = [author for author in authors if author]
    year = year_from_date(data.get("date"))
    doi = clean_doi(data.get("DOI", "") or data.get("doi", "")) or None
    url = data.get("url") or data.get("URL") or (f"https://doi.org/{doi}" if doi else None)
    work = {
        "title": [title],
        "author": [name_to_crossref_author(author) for author in authors],
        "published-online": {"date-parts": [[year]]} if year else {},
        "container-title": [data.get("publicationTitle") or data.get("websiteTitle") or ""],
        "volume": data.get("volume"),
        "issue": data.get("issue"),
        "page": data.get("pages") or data.get("page"),
        "DOI": doi or "",
        "URL": url,
        "type": data.get("itemType", "article"),
    }
    return item_payload(
        provider="Zotero translation-server",
        citation_key=citation_key_for(authors, title, year),
        title=title,
        authors=authors,
        year=year,
        doi=doi,
        url=url,
        work=work,
    )


def item_from_bibtex(bibtex: str, source_url: str, *, provider: str) -> dict[str, Any]:
    key, fields = parse_bibtex_entry(bibtex)
    title = fields.get("title") or "Untitled"
    authors = split_bibtex_authors(fields.get("author", ""))
    year = year_from_date(fields.get("year"))
    doi = clean_doi(fields.get("doi", "")) or None
    url = fields.get("url") or source_url
    citation_key = key or citation_key_for(authors, title, year)
    work = {
        "title": [title],
        "author": [name_to_crossref_author(author) for author in authors],
        "published-online": {"date-parts": [[year]]} if year else {},
        "container-title": [fields.get("booktitle") or fields.get("journal") or provider],
        "volume": fields.get("volume"),
        "page": fields.get("pages"),
        "DOI": doi or "",
        "URL": url,
        "type": "paper-conference" if fields.get("booktitle") else "article",
    }
    item = item_payload(
        provider=provider,
        citation_key=citation_key,
        title=title,
        authors=authors,
        year=year,
        doi=doi,
        url=url,
        work=work,
    )
    item["bibtex"] = bibtex
    return item


def item_from_openreview(note: dict[str, Any], source_url: str) -> dict[str, Any]:
    content = note.get("content") or {}
    title = openreview_value(content.get("title")) or "Untitled"
    authors_value = openreview_value(content.get("authors")) or []
    authors = authors_value if isinstance(authors_value, list) else split_bibtex_authors(str(authors_value))
    venue = openreview_value(content.get("venue")) or openreview_value(content.get("venueid")) or "OpenReview"
    year = year_from_date(str(note.get("pdate") or note.get("cdate") or note.get("tcdate") or ""))
    if not year:
        year = year_from_date(str(openreview_value(content.get("year")) or ""))
    url = source_url or f"https://openreview.net/forum?id={note.get('id') or note.get('forum')}"
    work = {
        "title": [title],
        "author": [name_to_crossref_author(author) for author in authors],
        "published-online": {"date-parts": [[year]]} if year else {},
        "container-title": [venue],
        "URL": url,
        "type": "paper-conference",
    }
    return item_payload(
        provider="OpenReview",
        citation_key=citation_key_for(authors, title, year),
        title=title,
        authors=authors,
        year=year,
        doi=None,
        url=url,
        work=work,
    )


def candidate_summary(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "citation_key": item.get("citation_key"),
        "title": item.get("title"),
        "authors": item.get("authors", []),
        "year": item.get("year"),
        "doi": item.get("doi"),
        "url": item.get("url"),
        "metadata_provider": item.get("metadata_provider"),
    }


def item_payload(
    *,
    provider: str,
    citation_key: str,
    title: str,
    authors: list[str],
    year: str | None,
    doi: str | None,
    url: str | None,
    work: dict[str, Any],
) -> dict[str, Any]:
    return {
        "metadata_provider": provider,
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
    year = year_from_crossref(work)
    return {
        "id": citation_key,
        "type": "article-journal" if work.get("type") == "journal-article" else work.get("type", "article"),
        "title": first(work.get("title")),
        "author": [
            {"given": author.get("given"), "family": author.get("family")}
            for author in work.get("author", [])
            if author.get("given") or author.get("family")
        ],
        "issued": {"date-parts": [[int(year)]]} if year and year.isdigit() else None,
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
        "archivePrefix": work.get("archivePrefix"),
        "eprint": work.get("eprint"),
    }
    lines = [f"@article{{{citation_key},"]
    for key, value in fields.items():
        if value:
            lines.append(f"  {key} = {{{value}}},")
    if len(lines) > 1:
        lines[-1] = lines[-1].rstrip(",")
    lines.append("}")
    return "\n".join(lines)


def bibliographic_query_from_url(url: str) -> str | None:
    parsed = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qs(parsed.query)
    if parsed.netloc.lower().endswith("opg.optica.org") and query.get("uri"):
        return query["uri"][0]
    return None


def is_pmlr_url(url: str) -> bool:
    return urllib.parse.urlsplit(url).netloc.lower().endswith("proceedings.mlr.press")


def extract_pmlr_bibtex(html_body: str) -> str | None:
    match = re.search(
        r'<code[^>]+id=["\']bibtex["\'][^>]*>(.*?)</code>',
        html_body,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if not match:
        return None
    return html.unescape(re.sub(r"<[^>]+>", "", match.group(1))).strip()


def openreview_id_from_url(url: str) -> str | None:
    parsed = urllib.parse.urlsplit(url)
    if not parsed.netloc.lower().endswith("openreview.net"):
        return None
    query = urllib.parse.parse_qs(parsed.query)
    return query.get("id", [None])[0]


def arxiv_id_from_text(value: str) -> str | None:
    parsed = urllib.parse.urlsplit(value)
    text = parsed.path if parsed.scheme and parsed.netloc else value
    match = re.search(
        r"(?:arxiv:|/(?:abs|pdf)/)?(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)",
        text,
        re.IGNORECASE,
    )
    return clean_arxiv_id(match.group(1)) if match else None


def clean_arxiv_id(value: str) -> str:
    value = value.strip()
    value = re.sub(r"^arxiv:", "", value, flags=re.IGNORECASE)
    value = re.sub(r"\.pdf$", "", value, flags=re.IGNORECASE)
    return value


def biorxiv_doi_from_text(value: str) -> str | None:
    match = re.search(r"10\.1101/\d{4}\.\d{2}\.\d{2}\.\d+(?:v\d+)?", value, re.IGNORECASE)
    return clean_doi(match.group(0)) if match else None


def server_from_url(value: str) -> str | None:
    host = urllib.parse.urlsplit(value).netloc.lower()
    if "medrxiv.org" in host:
        return "medrxiv"
    if "biorxiv.org" in host:
        return "biorxiv"
    return None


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
            year = str(parts[0][0])
            return year if re.match(r"^\d{4}$", year) else None
    return None


def year_from_date(value: str | None) -> str | None:
    if not value:
        return None
    match = re.search(r"\b(\d{4})\b", value)
    return match.group(1) if match else None


def first(values: Any) -> str | None:
    if isinstance(values, list) and values:
        return values[0]
    return values if isinstance(values, str) else None


def clean_doi(value: str) -> str:
    value = value.strip()
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value, flags=re.IGNORECASE)
    value = re.sub(r"^doi:\s*", "", value, flags=re.IGNORECASE)
    return value.rstrip(".,;")


def parse_bibtex_entry(bibtex: str) -> tuple[str | None, dict[str, str]]:
    key_match = re.search(r"@\w+\s*\{\s*([^,\s]+)", bibtex)
    key = key_match.group(1) if key_match else None
    fields: dict[str, str] = {}
    for match in re.finditer(r"(\w+)\s*=\s*([\{\"])", bibtex):
        name = match.group(1).lower()
        opener = match.group(2)
        value, _ = read_bibtex_value(bibtex, match.end(), opener)
        fields[name] = re.sub(r"\s+", " ", value).strip()
    return key, fields


def read_bibtex_value(text: str, start: int, opener: str) -> tuple[str, int]:
    if opener == '"':
        end = text.find('"', start)
        return (text[start:end] if end != -1 else text[start:]), end
    depth = 1
    pos = start
    while pos < len(text) and depth:
        if text[pos] == "{":
            depth += 1
        elif text[pos] == "}":
            depth -= 1
        pos += 1
    return text[start : pos - 1], pos


def split_bibtex_authors(value: str) -> list[str]:
    if not value:
        return []
    return [normalize_bibtex_author(author.strip()) for author in re.split(r"\s+and\s+", value) if author.strip()]


def normalize_bibtex_author(name: str) -> str:
    name = name.strip("{} ")
    if "," not in name:
        return name
    family, given = [part.strip() for part in name.split(",", 1)]
    return f"{given} {family}".strip()


def openreview_value(value: Any) -> Any:
    if isinstance(value, dict) and "value" in value:
        return value["value"]
    return value


def title_similarity(expected: str, actual: str) -> float:
    expected_tokens = set(title_tokens(expected))
    actual_tokens = set(title_tokens(actual))
    if not expected_tokens or not actual_tokens:
        return 0.0
    return len(expected_tokens & actual_tokens) / len(expected_tokens | actual_tokens)


def title_tokens(value: str) -> list[str]:
    return [token for token in re.findall(r"[a-z0-9]+", value.lower()) if len(token) > 2]


def xml_text(element: ET.Element | None) -> str:
    if element is None or element.text is None:
        return ""
    return re.sub(r"\s+", " ", element.text).strip()


def name_to_crossref_author(name: str) -> dict[str, str]:
    parts = name.split()
    if len(parts) <= 1:
        return {"family": name}
    return {"given": " ".join(parts[:-1]), "family": parts[-1]}


def zotero_creator_name(creator: dict[str, Any]) -> str:
    if creator.get("name"):
        return str(creator["name"])
    return " ".join(str(part) for part in [creator.get("firstName"), creator.get("lastName")] if part)


def split_biorxiv_authors(value: str) -> list[str]:
    if not value:
        return []
    return [normalize_author_name(author.strip()) for author in re.split(r";|\s+and\s+", value) if author.strip()]


def normalize_author_name(name: str) -> str:
    if "," not in name:
        return name
    family, given = [part.strip() for part in name.split(",", 1)]
    return f"{given} {family}".strip()


def default_cache_dir() -> Path:
    if local_app_data := os.environ.get("LOCALAPPDATA"):
        return Path(local_app_data) / "Yada" / "cache"
    if xdg_cache := os.environ.get("XDG_CACHE_HOME"):
        return Path(xdg_cache) / "yada"
    return Path.home() / ".cache" / "yada"


def apply_key_override(result: dict[str, Any], key: str) -> None:
    old_key = result.get("citation_key")
    result["citation_key"] = key
    if isinstance(result.get("csl_json"), dict):
        result["csl_json"]["id"] = key
    if old_key and result.get("bibtex"):
        result["bibtex"] = result["bibtex"].replace(f"{{{old_key},", f"{{{key},", 1)


class CitationError(RuntimeError):
    pass


class TranslationAmbiguous(CitationError):
    def __init__(self, candidates: list[dict[str, Any]]):
        super().__init__("Translation server returned multiple candidate items.")
        self.candidates = candidates


if __name__ == "__main__":
    raise SystemExit(main())
