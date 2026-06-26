from __future__ import annotations

import html
import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .models import ResolvedItem, SourceInput, resolved_response, unresolved_response


class WebMetadataResolver:
    mode = "web-metadata"

    def __init__(self, cache_dir: str | Path = ".yada-cache"):
        self.cache_dir = Path(cache_dir)

    def resolve(self, source: SourceInput, *, style: str = "apa", create_minimal: bool = False) -> dict:
        del create_minimal
        try:
            item = self._resolve_item(source)
        except WebMetadataError as exc:
            return unresolved_response(source, mode=self.mode, message=str(exc))

        result = resolved_response(source, item, mode=self.mode, style=style)
        result["metadata_provider"] = "Crossref"
        result["zotero_item_id"] = None
        result["message"] = (
            "Resolved from public metadata, not a Zotero library item. "
            "Use local Zotero for final source-of-truth storage."
        )
        return result

    def bibliography(self, item_keys: list[str], *, style: str = "apa") -> dict:
        return {
            "status": "unresolved",
            "mode": self.mode,
            "style": style,
            "items": item_keys,
            "bibliography": "",
            "missing": item_keys,
            "message": "Web fallback cannot build bibliographies from Zotero item keys.",
        }

    def _resolve_item(self, source: SourceInput) -> ResolvedItem:
        if source.doi:
            return self._crossref_work(source.doi)

        if source.url:
            query = _bibliographic_query_from_url(source.url)
            if query:
                try:
                    return self._crossref_query(query)
                except WebMetadataError:
                    pass

            doi = self._doi_from_url(source.url)
            if doi:
                return self._crossref_work(doi)

            raise WebMetadataError("Could not extract a DOI or searchable bibliographic token from the URL.")

        if source.title:
            return self._crossref_query(source.title)

        if source.arxiv:
            raise WebMetadataError("arXiv web fallback is not implemented yet.")

        raise WebMetadataError("Web fallback requires a DOI, URL, or title.")

    def _doi_from_url(self, url: str) -> str | None:
        parsed = urllib.parse.urlsplit(url)
        if parsed.netloc.lower() in {"doi.org", "dx.doi.org"}:
            return parsed.path.strip("/")

        try:
            body = _request_text(url)
        except WebMetadataError:
            body = ""

        for pattern in (
            r'<meta[^>]+name=["\']citation_doi["\'][^>]+content=["\']([^"\']+)["\']',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']citation_doi["\']',
            r'<meta[^>]+name=["\']dc\.identifier["\'][^>]+content=["\'](?:doi:)?([^"\']+)["\']',
            r'\b10\.\d{4,9}/[-._;()/:A-Z0-9]+\b',
        ):
            match = re.search(pattern, body, flags=re.IGNORECASE)
            if match:
                return _clean_doi(html.unescape(match.group(1)))
        return None

    def _crossref_work(self, doi: str) -> ResolvedItem:
        encoded = urllib.parse.quote(_clean_doi(doi), safe="")
        data = self._request_json_cached(f"https://api.crossref.org/works/{encoded}")
        return _item_from_crossref(data["message"])

    def _crossref_query(self, query: str) -> ResolvedItem:
        params = urllib.parse.urlencode({"rows": "1", "query.bibliographic": query})
        data = self._request_json_cached(f"https://api.crossref.org/works?{params}")
        items = data.get("message", {}).get("items", [])
        if not items:
            raise WebMetadataError(f"Crossref found no works for query: {query}")
        return _item_from_crossref(items[0])

    def _request_json_cached(self, url: str) -> dict[str, Any]:
        cache_path = self.cache_dir / f"{hashlib.sha256(url.encode('utf-8')).hexdigest()}.json"
        if cache_path.exists():
            return json.loads(cache_path.read_text(encoding="utf-8"))

        data = _request_json(url)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return data


class WebMetadataError(RuntimeError):
    pass


def _request_text(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": _user_agent()})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            charset = response.headers.get_content_charset() or "utf-8"
            return response.read().decode(charset, errors="replace")
    except (urllib.error.URLError, urllib.error.HTTPError) as exc:
        raise WebMetadataError(f"Could not fetch URL metadata: {exc}") from exc


def _request_json(url: str) -> dict[str, Any]:
    return json.loads(_request_text(url))


def _item_from_crossref(work: dict[str, Any]) -> ResolvedItem:
    doi = _clean_doi(work.get("DOI", ""))
    title = _first(work.get("title"))
    authors = [_crossref_author_name(author) for author in work.get("author", [])]
    authors = [author for author in authors if author]
    year = _year_from_crossref(work)
    url = work.get("URL") or (f"https://doi.org/{doi}" if doi else None)
    citation_key = _citation_key(authors, title, year)
    csl_json = _crossref_to_csl(work, citation_key)

    item = ResolvedItem(
        zotero_item_id=None,
        citation_key=citation_key,
        title=title,
        authors=authors,
        year=year,
        doi=doi,
        url=url,
        csl_json=csl_json,
        raw=work,
    )
    item.formatted_citation = _formatted_citation(authors, year)
    item.formatted_bibliography_entry = _formatted_bibliography(work, authors, year)
    item.bibtex = _bibtex(work, citation_key)
    return item


def _crossref_to_csl(work: dict[str, Any], citation_key: str) -> dict[str, Any]:
    doi = _clean_doi(work.get("DOI", ""))
    return {
        "id": citation_key,
        "type": "article-journal" if work.get("type") == "journal-article" else work.get("type", "article"),
        "title": _first(work.get("title")),
        "author": [
            {"given": author.get("given"), "family": author.get("family")}
            for author in work.get("author", [])
            if author.get("family") or author.get("given")
        ],
        "issued": {"date-parts": [[int(work_year)]]} if (work_year := _year_from_crossref(work)) else None,
        "container-title": _first(work.get("container-title")),
        "volume": work.get("volume"),
        "issue": work.get("issue"),
        "page": work.get("page"),
        "DOI": doi or None,
        "URL": work.get("URL"),
    }


def _formatted_citation(authors: list[str], year: str | None) -> str:
    if not authors:
        return f"({year})" if year else ""
    lead = authors[0].split()[-1]
    if len(authors) == 2:
        second = authors[1].split()[-1]
        lead = f"{lead} & {second}"
    elif len(authors) > 2:
        lead = f"{lead} et al."
    return f"({lead}, {year})" if year else f"({lead})"


def _formatted_bibliography(work: dict[str, Any], authors: list[str], year: str | None) -> str:
    author_text = _format_authors_apa(authors)
    title = _first(work.get("title")) or "Untitled"
    journal = _first(work.get("container-title"))
    volume = work.get("volume")
    issue = work.get("issue")
    page = work.get("page")
    doi = _clean_doi(work.get("DOI", ""))

    parts = []
    if author_text:
        parts.append(f"{author_text} ({year})." if year else f"{author_text}.")
    elif year:
        parts.append(f"({year}).")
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


def _bibtex(work: dict[str, Any], citation_key: str) -> str:
    fields = {
        "title": _first(work.get("title")),
        "author": " and ".join(_bibtex_author(author) for author in work.get("author", [])),
        "year": _year_from_crossref(work),
        "journal": _first(work.get("container-title")),
        "volume": work.get("volume"),
        "number": work.get("issue"),
        "pages": work.get("page"),
        "doi": _clean_doi(work.get("DOI", "")),
        "url": work.get("URL"),
    }
    lines = [f"@article{{{citation_key},"]
    for key, value in fields.items():
        if value:
            lines.append(f"  {key} = {{{value}}},")
    if len(lines) > 1:
        lines[-1] = lines[-1].rstrip(",")
    lines.append("}")
    return "\n".join(lines)


def _bibliographic_query_from_url(url: str) -> str | None:
    parsed = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qs(parsed.query)
    for key in ("uri", "id", "article"):
        if query.get(key):
            return query[key][0]
    path_bits = [bit for bit in parsed.path.split("/") if bit]
    return path_bits[-1] if path_bits else None


def _format_authors_apa(authors: list[str]) -> str:
    if not authors:
        return ""
    if len(authors) == 1:
        return _apa_name(authors[0])
    if len(authors) <= 20:
        return ", ".join(_apa_name(author) for author in authors[:-1]) + f", & {_apa_name(authors[-1])}"
    return ", ".join(_apa_name(author) for author in authors[:19]) + f", ... {_apa_name(authors[-1])}"


def _apa_name(name: str) -> str:
    parts = name.split()
    if len(parts) == 1:
        return name
    family = parts[-1]
    initials = " ".join(f"{part[0]}." for part in parts[:-1] if part)
    return f"{family}, {initials}"


def _crossref_author_name(author: dict[str, Any]) -> str:
    return " ".join(part for part in [author.get("given"), author.get("family")] if part)


def _bibtex_author(author: dict[str, Any]) -> str:
    family = author.get("family")
    given = author.get("given")
    if family and given:
        return f"{family}, {given}"
    return family or given or ""


def _citation_key(authors: list[str], title: str | None, year: str | None) -> str:
    lead = authors[0].split()[-1] if authors else "source"
    title_word = ""
    if title:
        words = re.findall(r"[A-Za-z0-9]+", title)
        title_word = words[0] if words else ""
    return re.sub(r"[^A-Za-z0-9]+", "", f"{lead}{title_word}{year or ''}") or "source"


def _year_from_crossref(work: dict[str, Any]) -> str | None:
    for key in ("published-print", "published-online", "published", "issued", "created"):
        parts = work.get(key, {}).get("date-parts")
        if parts and parts[0]:
            return str(parts[0][0])
    return None


def _first(values: Any) -> str | None:
    if isinstance(values, list) and values:
        return values[0]
    if isinstance(values, str):
        return values
    return None


def _clean_doi(value: str) -> str:
    value = value.strip()
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value, flags=re.IGNORECASE)
    value = re.sub(r"^doi:\s*", "", value, flags=re.IGNORECASE)
    return value.rstrip(".,;")


def _user_agent() -> str:
    return "YadaYada/0.1 (https://github.com/local/yada-yada; mailto:none@example.com)"
