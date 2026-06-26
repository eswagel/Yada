from __future__ import annotations

import html
import hashlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .models import (
    ResolvedItem,
    SourceInput,
    ambiguous_response,
    resolved_response,
    unresolved_response,
)
from .warnings import warning_detail


class WebMetadataResolver:
    mode = "web-metadata"

    def __init__(
        self,
        cache_dir: str | Path | None = None,
        use_cache: bool = True,
        translation_server_url: str | None = None,
    ):
        self.cache_dir = Path(cache_dir) if cache_dir else _default_cache_dir()
        self.use_cache = use_cache
        self.warnings: list[str] = []
        self.warning_details: list[dict[str, Any]] = []
        self.fallback_warnings: list[str] = []
        self.fallback_warning_details: list[dict[str, Any]] = []
        self._pending_fallback_warnings: list[str] = []
        self._pending_fallback_warning_details: list[dict[str, Any]] = []
        self._pending_file_download_warnings: list[str] = []
        self._pending_file_download_warning_details: list[dict[str, Any]] = []
        self.translation_server = (
            None
            if translation_server_url in {None, "", "none"}
            else TranslationServerClient(translation_server_url)
        )

    def resolve(self, source: SourceInput, *, style: str = "apa", create_minimal: bool = False) -> dict:
        del create_minimal
        self.warnings = []
        self.warning_details = []
        self.fallback_warnings = []
        self.fallback_warning_details = []
        self._pending_fallback_warnings = []
        self._pending_fallback_warning_details = []
        self._pending_file_download_warnings = []
        self._pending_file_download_warning_details = []
        try:
            item = self._resolve_item(source)
        except TranslationAmbiguous as exc:
            return ambiguous_response(
                source,
                exc.candidates,
                mode=self.mode,
                message="Zotero translation-server returned multiple possible items. Choose one rather than guessing.",
            )
        except _METADATA_FAILURES as exc:
            result = unresolved_response(source, mode=self.mode, message=str(exc))
            self._classify_pending_file_download_warnings(result)
            self._attach_warnings(result)
            return result

        result = resolved_response(source, item, mode=self.mode, style=style)
        result["resolved_by"] = "web-metadata"
        result["metadata_provider"] = item.raw.get("metadata_provider", "Crossref")
        result["zotero_item_id"] = None
        self._classify_pending_file_download_warnings(result)
        self._apply_source_type_hint(source, item, result)
        self._merge_supplied_metadata(source, item, result)
        self._classify_pending_fallback_warnings(result["metadata_provider"])
        self._attach_warnings(result)
        if result["metadata_provider"] == "Supplied metadata":
            result["message"] = "Resolved from caller-supplied metadata after public lookup failed. Verify supplied fields."
        else:
            result["message"] = "Resolved from public metadata. Verify against publisher metadata for final manuscripts."
        result["resolution_quality"] = _resolution_quality(result)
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
            try:
                if _is_biorxiv_doi(source.doi):
                    return self._biorxiv_or_medrxiv_work(source.doi)
                return self._crossref_work(source.doi)
            except WebMetadataError as exc:
                if supplied := _item_from_supplied_source(source):
                    self._warn_identifier_lookup_failed("DOI", source.doi, exc)
                    return supplied
                raise

        if source.arxiv:
            try:
                return self._arxiv_work(source.arxiv)
            except WebMetadataError as exc:
                if supplied := _item_from_supplied_source(source):
                    self._warn_identifier_lookup_failed("arXiv", source.arxiv, exc)
                    return supplied
                raise

        if source.url:
            self._warn_if_file_download_url(source.url)
            arxiv_id = source.arxiv or _arxiv_id_from_text(source.url)
            if arxiv_id:
                return self._arxiv_work(arxiv_id)

            if _is_pmlr_url(source.url):
                return self._pmlr_work(source.url)

            if openreview_id := _openreview_id_from_url(source.url):
                return self._openreview_work(openreview_id, source.url)

            if reason := _non_record_platform_page_reason(source.url):
                self._warn_non_record_platform_page(source.url, reason)
                if supplied := _item_from_supplied_source(source):
                    return supplied
                raise WebMetadataError(reason)

            bio_server = _server_from_doi_or_url(source.url)
            bio_doi = _biorxiv_doi_from_text(source.url)
            if bio_server and bio_doi:
                return self._biorxiv_work(bio_doi, bio_server)

            query = _bibliographic_query_from_url(source.url)
            if query:
                try:
                    return self._crossref_query(query, expected_title=source.title, expected_year=source.year)
                except WebMetadataError:
                    pass

            doi = self._doi_from_url(source.url)
            if doi:
                try:
                    return self._crossref_work(doi)
                except WebMetadataError:
                    if not source.title:
                        raise

            if self.translation_server:
                try:
                    return self._translation_server_work(source.url)
                except WebMetadataError as exc:
                    self._add_pending_fallback_warning(
                        "translation_server_failed",
                        str(exc),
                        [
                            "Retry with a reachable Zotero translation-server.",
                            "Provide a DOI, arXiv ID, publisher landing page, exact title, authors, and year.",
                        ],
                        url=source.url,
                    )
            else:
                self._warn_zotero_not_configured()

            if source.title:
                try:
                    item = self._crossref_query(source.title, expected_title=source.title, expected_year=source.year)
                    if source.url and not item.url:
                        item.url = source.url
                    return item
                except WebMetadataError:
                    pass

            if webpage := self._webpage_work(source.url, expected_title=source.title):
                return webpage

            if supplied := _item_from_supplied_source(source):
                return supplied

            raise WebMetadataError("Could not extract enough citation metadata from the URL.")

        if source.title:
            try:
                return self._crossref_query(source.title, expected_title=source.title, expected_year=source.year)
            except WebMetadataError:
                if supplied := _item_from_supplied_source(source):
                    return supplied
                raise

        raise WebMetadataError("Web fallback requires a DOI, URL, arXiv ID, or title.")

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
                doi = match.group(1) if match.lastindex else match.group(0)
                return _clean_doi(html.unescape(doi))
        return None

    def _crossref_work(self, doi: str) -> ResolvedItem:
        encoded = urllib.parse.quote(_clean_doi(doi), safe="")
        data = self._request_json_cached(f"https://api.crossref.org/works/{encoded}")
        return _item_from_crossref(data["message"])

    def _crossref_query(
        self,
        query: str,
        expected_title: str | None = None,
        expected_year: str | None = None,
    ) -> ResolvedItem:
        params = urllib.parse.urlencode({"rows": "1", "query.bibliographic": query})
        data = self._request_json_cached(f"https://api.crossref.org/works?{params}")
        items = data.get("message", {}).get("items", [])
        if not items:
            raise WebMetadataError(f"Crossref found no works for query: {query}")
        item = _item_from_crossref(items[0])
        if expected_title:
            score = _title_similarity(expected_title, item.title or "")
            item.raw["yada_title_similarity"] = score
            if score < 0.72:
                raise WebMetadataError(
                    f"Crossref candidate title did not match strongly enough ({score:.2f})."
                )
        if expected_year and item.year and item.year != expected_year:
            raise WebMetadataError(f"Crossref candidate year {item.year} did not match supplied year {expected_year}.")
        return item

    def _arxiv_work(self, arxiv_id: str) -> ResolvedItem:
        clean_id = _clean_arxiv_id(arxiv_id)
        if not clean_id:
            raise WebMetadataError(f"Invalid arXiv identifier: {arxiv_id}")
        url = f"https://export.arxiv.org/api/query?{urllib.parse.urlencode({'id_list': clean_id})}"
        data = self._request_text_cached(url)
        return _item_from_arxiv(data, clean_id)

    def _biorxiv_work(self, doi: str, server: str) -> ResolvedItem:
        clean_doi = _clean_doi(doi)
        encoded = urllib.parse.quote(clean_doi, safe="/")
        url = f"https://api.biorxiv.org/details/{server}/{encoded}/na/json"
        data = self._request_json_cached(url)
        rows = data.get("collection") or []
        if not rows:
            raise WebMetadataError(f"{server} found no entry for DOI {clean_doi}.")
        return _item_from_biorxiv(rows[-1], server)

    def _biorxiv_or_medrxiv_work(self, doi: str) -> ResolvedItem:
        errors = []
        for server in ("biorxiv", "medrxiv"):
            try:
                return self._biorxiv_work(doi, server)
            except WebMetadataError as exc:
                errors.append(str(exc))
        raise WebMetadataError("; ".join(errors))

    def _pmlr_work(self, url: str) -> ResolvedItem:
        body = self._request_text_cached(url)
        bibtex = _extract_pmlr_bibtex(body)
        if not bibtex:
            raise WebMetadataError("PMLR page did not expose embedded BibTeX.")
        return _item_from_bibtex(bibtex, url, provider="PMLR")

    def _openreview_work(self, note_id: str, source_url: str) -> ResolvedItem:
        errors = []
        for base_url in ("https://api2.openreview.net", "https://api.openreview.net"):
            for key in ("id", "forum"):
                api_url = f"{base_url}/notes?{urllib.parse.urlencode({key: note_id})}"
                try:
                    data = self._request_json_cached(api_url)
                    notes = data.get("notes") or []
                    if notes:
                        return _item_from_openreview(notes[0], source_url)
                    errors.append(f"{base_url} returned no notes for {key}={note_id}.")
                except WebMetadataError as exc:
                    errors.append(str(exc))
        raise WebMetadataError("; ".join(errors))

    def _translation_server_work(self, url: str) -> ResolvedItem:
        if not self.translation_server:
            raise WebMetadataError("Translation server is not configured.")
        return self.translation_server.translate_url(url)

    def _webpage_work(self, url: str, expected_title: str | None = None) -> ResolvedItem | None:
        try:
            body = self._request_text_cached(url)
        except WebMetadataError:
            return None
        return _item_from_webpage(body, url, expected_title=expected_title)

    def _request_json_cached(self, url: str) -> dict[str, Any]:
        try:
            data = json.loads(self._request_text_cached(url))
        except json.JSONDecodeError as exc:
            raise WebMetadataError(f"Metadata provider returned malformed JSON for {url}: {exc.msg}.") from exc
        if not isinstance(data, dict):
            raise WebMetadataError(f"Metadata provider returned unexpected JSON for {url}.")
        return data

    def _request_text_cached(self, url: str) -> str:
        if not self.use_cache:
            return _request_text(url)

        cache_path = self.cache_dir / f"{hashlib.sha256(url.encode('utf-8')).hexdigest()}.json"
        if cache_path.exists():
            return cache_path.read_text(encoding="utf-8")

        text = _request_text(url)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(text, encoding="utf-8")
        return text

    def _warn_zotero_not_configured(self) -> None:
        notice = (
            "Zotero translation-server is not configured. Web-page citation results may be less reliable. "
            "Run `python scripts/yada_cite.py doctor` for setup guidance, or pass --translation-server-url."
        )
        self._add_warning(
            "zotero_translation_server_not_configured",
            notice,
            [
                "Run `python scripts/yada_cite.py doctor` for setup guidance.",
                "Pass --translation-server-url when a Zotero translation-server is available.",
                "For bibliography tasks, verify webpage metadata before using it.",
            ],
        )
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            marker = self.cache_dir / "zotero_notice_seen"
            if not marker.exists():
                marker.write_text(notice, encoding="utf-8")
        except OSError:
            pass

    def _warn_if_file_download_url(self, url: str) -> None:
        if not _looks_like_file_download_url(url):
            return
        self._add_pending_file_download_warning(
            "file_download_url_not_canonical",
            (
                "URL appears to point to a file, download endpoint, or binary document rather than a canonical "
                "scholarly landing page; citation metadata may be limited."
            ),
            [
                "Find and retry with a DOI or arXiv ID.",
                "Retry with a repository record or publisher landing page.",
                "If no canonical identifier exists, provide the exact title, authors, year, and venue.",
            ],
            url=url,
        )

    def _warn_identifier_lookup_failed(self, identifier_type: str, identifier: str, exc: Exception) -> None:
        self._add_warning(
            "identifier_lookup_failed",
            (
                f"{identifier_type} metadata lookup failed for {identifier}; "
                "Yada fell back to caller-supplied metadata."
            ),
            [
                f"Verify the {identifier_type} value and retry with a working identifier.",
                "Check supplied title, authors, year, and venue against the source before final use.",
                f"Original lookup error: {exc}",
            ],
        )

    def _warn_non_record_platform_page(self, url: str, reason: str) -> None:
        self._add_warning(
            "non_record_platform_page",
            reason,
            [
                "Retry with a concrete record URL, DOI, arXiv ID, or OpenReview forum URL.",
                "Do not use metadata from platform landing pages as a citation record.",
                "If no public record exists, provide exact title, authors, year, and venue and verify manually.",
            ],
            url=url,
        )

    def _add_warning(
        self,
        code: str,
        message: str,
        suggested_actions: list[str],
        *,
        url: str | None = None,
    ) -> None:
        detail = warning_detail(code, message, suggested_actions, url=url)
        if not _has_warning_detail(self.warning_details, detail):
            self.warning_details.append(detail)
        if message not in self.warnings:
            self.warnings.append(message)

    def _add_pending_fallback_warning(
        self,
        code: str,
        message: str,
        suggested_actions: list[str],
        *,
        url: str | None = None,
    ) -> None:
        detail = warning_detail(code, message, suggested_actions, url=url)
        if not _has_warning_detail(self._pending_fallback_warning_details, detail):
            self._pending_fallback_warning_details.append(detail)
        if message not in self._pending_fallback_warnings:
            self._pending_fallback_warnings.append(message)

    def _add_pending_file_download_warning(
        self,
        code: str,
        message: str,
        suggested_actions: list[str],
        *,
        url: str | None = None,
    ) -> None:
        detail = warning_detail(code, message, suggested_actions, url=url)
        if not _has_warning_detail(self._pending_file_download_warning_details, detail):
            self._pending_file_download_warning_details.append(detail)
        if message not in self._pending_file_download_warnings:
            self._pending_file_download_warnings.append(message)

    def _attach_warnings(self, result: dict[str, Any]) -> None:
        if self.warnings:
            result["warnings"] = list(dict.fromkeys(self.warnings))
        if self.warning_details:
            result["warning_details"] = _dedupe_warning_details(self.warning_details)
        if self.fallback_warnings:
            result["fallback_warnings"] = list(dict.fromkeys(self.fallback_warnings))
        if self.fallback_warning_details:
            result["fallback_warning_details"] = _dedupe_warning_details(self.fallback_warning_details)

    def _classify_pending_fallback_warnings(self, metadata_provider: str) -> None:
        if not self._pending_fallback_warnings:
            return
        if metadata_provider in _FALLBACK_WARNING_PROVIDERS:
            self.fallback_warnings.extend(self._pending_fallback_warnings)
            self.fallback_warning_details.extend(self._pending_fallback_warning_details)
        else:
            self.warnings.extend(self._pending_fallback_warnings)
            self.warning_details.extend(self._pending_fallback_warning_details)
        self._pending_fallback_warnings = []
        self._pending_fallback_warning_details = []

    def _classify_pending_file_download_warnings(self, result: dict[str, Any]) -> None:
        if not self._pending_file_download_warnings:
            return
        if _file_download_warning_is_fallback(result):
            self.fallback_warnings.extend(self._pending_file_download_warnings)
            self.fallback_warning_details.extend(self._pending_file_download_warning_details)
        else:
            self.warnings = [*self._pending_file_download_warnings, *self.warnings]
            self.warning_details = [*self._pending_file_download_warning_details, *self.warning_details]
        self._pending_file_download_warnings = []
        self._pending_file_download_warning_details = []

    def _merge_supplied_metadata(self, source: SourceInput, item: ResolvedItem, result: dict[str, Any]) -> None:
        if result["metadata_provider"] == "Supplied metadata":
            return
        provenance = _merge_supplied_metadata(item, source)
        if not provenance:
            return
        result.update(item.as_dict())
        result.update(provenance)
        if provenance.get("mismatched_supplied_fields"):
            fields = ", ".join(provenance["mismatched_supplied_fields"])
            self._add_warning(
                "metadata_conflict",
                f"Public metadata conflicts with caller-supplied metadata for: {fields}.",
                [
                    "Verify that the supplied DOI, arXiv ID, URL, title, authors, year, and venue describe the same work.",
                    "Keep public DOI or arXiv metadata authoritative only after confirming the record is the intended work.",
                    "Correct mismatched caller-supplied fields or retry with the canonical identifier.",
                ],
            )
        if provenance.get("supplied_fields_used"):
            used = ", ".join(provenance["supplied_fields_used"])
            self._add_warning(
                "supplied_metadata_field_fill",
                f"Filled missing public metadata fields from caller-supplied input: {used}.",
                [
                    "Verify supplied fields against the source before final use.",
                    "Keep DOI or arXiv identifiers from public metadata as authoritative when present.",
                ],
            )

    def _apply_source_type_hint(self, source: SourceInput, item: ResolvedItem, result: dict[str, Any]) -> None:
        if not source.source_type:
            return
        source_type = _normalize_source_type(source.source_type)
        if not source_type:
            self._add_warning(
                "unsupported_source_type",
                f"Unsupported source_type hint ignored: {source.source_type}.",
                [
                    "Use a common source_type such as article, book, report, dataset, software, website, preprint, conference paper, or documentation.",
                    "Omit source_type to use Yada's detected source type.",
                ],
            )
            return
        if not _apply_source_type_hint(item, source_type):
            return
        result.update(item.as_dict())


class WebMetadataError(RuntimeError):
    pass


_METADATA_FAILURES = (
    WebMetadataError,
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    ET.ParseError,
    json.JSONDecodeError,
    UnicodeError,
)


_FALLBACK_WARNING_PROVIDERS = {
    "arXiv",
    "PMLR",
    "OpenReview",
    "Crossref",
    "Supplied metadata",
}


_STRONG_PUBLIC_METADATA_PROVIDERS = {
    "arXiv",
    "PMLR",
    "OpenReview",
    "Crossref",
    "biorxiv",
    "medrxiv",
}


_FILE_DOWNLOAD_EXTENSIONS = {
    ".bib",
    ".csv",
    ".doc",
    ".docx",
    ".epub",
    ".gz",
    ".pdf",
    ".ppt",
    ".pptx",
    ".rar",
    ".rtf",
    ".tar",
    ".tex",
    ".txt",
    ".xls",
    ".xlsx",
    ".xml",
    ".zip",
}


_FILE_DOWNLOAD_SEGMENTS = {"download", "downloads", "file", "files", "attachment", "attachments"}


class TranslationAmbiguous(WebMetadataError):
    def __init__(self, candidates: list[ResolvedItem]):
        super().__init__("Translation server returned multiple candidate items.")
        self.candidates = candidates


class TranslationServerClient:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    def translate_url(self, url: str) -> ResolvedItem:
        payload = self._request_web(url)
        if isinstance(payload, dict) and payload.get("items"):
            candidates = [
                _item_from_zotero_translation({"key": key, **value})
                for key, value in payload["items"].items()
            ]
            raise TranslationAmbiguous(candidates)
        if not isinstance(payload, list) or not payload:
            raise WebMetadataError("Translation server returned no translated items.")
        items = [_item_from_zotero_translation(item) for item in payload]
        if len(items) > 1:
            raise TranslationAmbiguous(items)
        return items[0]

    def _request_web(self, url: str) -> Any:
        request = urllib.request.Request(
            f"{self.base_url}/web",
            method="POST",
            data=url.encode("utf-8"),
            headers={"Content-Type": "text/plain", "User-Agent": _user_agent()},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                try:
                    return json.loads(response.read().decode("utf-8"))
                except json.JSONDecodeError as exc:
                    raise WebMetadataError("Translation server returned malformed JSON.") from exc
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            if exc.code == 300:
                try:
                    return json.loads(body)
                except json.JSONDecodeError as json_exc:
                    raise WebMetadataError("Translation server returned malformed multiple-choice data.") from json_exc
            raise WebMetadataError(f"Translation server request failed with HTTP {exc.code}: {body}") from exc
        except urllib.error.URLError as exc:
            raise WebMetadataError(f"Could not reach translation server at {self.base_url}.") from exc


def _resolution_quality(result: dict[str, Any]) -> str:
    if result.get("metadata_provider") == "Supplied metadata":
        return "resolved_supplied"
    if result.get("warnings") or not result.get("authors") or not result.get("year"):
        return "resolved_partial"
    return "resolved_public"


def _file_download_warning_is_fallback(result: dict[str, Any]) -> bool:
    if result.get("status") != "resolved":
        return False
    if result.get("metadata_provider") not in _STRONG_PUBLIC_METADATA_PROVIDERS:
        return False
    return _has_complete_core_metadata(result)


def _has_complete_core_metadata(result: dict[str, Any]) -> bool:
    return bool(result.get("title") and result.get("authors") and result.get("year"))


def _has_warning_detail(details: list[dict[str, Any]], detail: dict[str, Any]) -> bool:
    return _warning_detail_key(detail) in {_warning_detail_key(existing) for existing in details}


def _dedupe_warning_details(details: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deduped = []
    seen = set()
    for detail in details:
        key = _warning_detail_key(detail)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(detail)
    return deduped


def _warning_detail_key(detail: dict[str, Any]) -> tuple[object, object, object]:
    return (detail.get("code"), detail.get("message"), detail.get("url"))


def _looks_like_file_download_url(url: str) -> bool:
    parsed = urllib.parse.urlsplit(url)
    path = urllib.parse.unquote(parsed.path).lower()
    suffix = Path(path).suffix
    if suffix in _FILE_DOWNLOAD_EXTENSIONS:
        return True
    segments = {segment for segment in path.split("/") if segment}
    if segments & _FILE_DOWNLOAD_SEGMENTS:
        return True
    query = urllib.parse.parse_qs(parsed.query.lower())
    if any(key in {"download", "attachment"} for key in query):
        return True
    if any(value in {"download", "attachment"} for values in query.values() for value in values):
        return True
    return False


def _request_text(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": _user_agent()})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            content_type = response.headers.get_content_type().lower()
            if content_type in {"application/pdf", "application/octet-stream"}:
                raise WebMetadataError(
                    f"URL returned {content_type}; Yada cannot extract citation metadata from binary content."
                )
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
    item.raw["metadata_provider"] = "Crossref"
    return item


def _item_from_arxiv(feed_xml: str, arxiv_id: str) -> ResolvedItem:
    ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    root = ET.fromstring(feed_xml)
    entry = root.find("atom:entry", ns)
    if entry is None:
        raise WebMetadataError(f"arXiv found no entry for {arxiv_id}.")
    title = _xml_text(entry.find("atom:title", ns))
    authors = [_xml_text(author.find("atom:name", ns)) for author in entry.findall("atom:author", ns)]
    authors = [author for author in authors if author]
    published = _xml_text(entry.find("atom:published", ns))
    year = published[:4] if re.match(r"^\d{4}", published) else None
    doi = _xml_text(entry.find("arxiv:doi", ns)) or None
    url = f"https://arxiv.org/abs/{arxiv_id}"
    citation_key = _citation_key(authors, title, year)
    work = {
        "title": [title],
        "author": [_name_to_crossref_author(author) for author in authors],
        "published-online": {"date-parts": [[year]]} if year else {},
        "container-title": ["arXiv"],
        "DOI": doi or "",
        "URL": url,
        "type": "posted-content",
        "archivePrefix": "arXiv",
        "eprint": arxiv_id,
    }
    item = ResolvedItem(
        zotero_item_id=None,
        citation_key=citation_key,
        title=title,
        authors=authors,
        year=year,
        doi=doi,
        url=url,
        csl_json=_crossref_to_csl(work, citation_key),
        raw=work,
    )
    item.formatted_citation = _formatted_citation(authors, year)
    item.formatted_bibliography_entry = _formatted_bibliography(work, authors, year)
    item.bibtex = _bibtex(work, citation_key)
    item.raw["metadata_provider"] = "arXiv"
    return item


def _item_from_biorxiv(row: dict[str, Any], server: str) -> ResolvedItem:
    doi = _clean_doi(row.get("doi", ""))
    title = row.get("title") or "Untitled"
    authors = _split_biorxiv_authors(row.get("authors", ""))
    year = _year_from_date(row.get("date"))
    url = f"https://doi.org/{doi}" if doi else None
    citation_key = _citation_key(authors, title, year)
    work = {
        "title": [title],
        "author": [_name_to_crossref_author(author) for author in authors],
        "published-online": {"date-parts": [[year]]} if year else {},
        "container-title": [server],
        "DOI": doi,
        "URL": url,
        "type": "posted-content",
        "archivePrefix": server,
        "eprint": doi,
    }
    item = ResolvedItem(
        zotero_item_id=None,
        citation_key=citation_key,
        title=title,
        authors=authors,
        year=year,
        doi=doi,
        url=url,
        csl_json=_crossref_to_csl(work, citation_key),
        raw={**row, "metadata_provider": server},
    )
    item.formatted_citation = _formatted_citation(authors, year)
    item.formatted_bibliography_entry = _formatted_bibliography(work, authors, year)
    item.bibtex = _bibtex(work, citation_key)
    return item


def _item_from_zotero_translation(item: dict[str, Any]) -> ResolvedItem:
    data = item.get("data", item)
    title = data.get("title") or "Untitled"
    authors = [_zotero_creator_name(creator) for creator in data.get("creators", [])]
    authors = [author for author in authors if author]
    year = _year_from_date(data.get("date"))
    doi = _clean_doi(data.get("DOI", "") or data.get("doi", "")) or None
    url = data.get("url") or data.get("URL") or (f"https://doi.org/{doi}" if doi else None)
    citation_key = _citation_key(authors, title, year)
    work = {
        "title": [title],
        "author": [_name_to_crossref_author(author) for author in authors],
        "published-online": {"date-parts": [[year]]} if year else {},
        "container-title": [data.get("publicationTitle") or data.get("websiteTitle") or ""],
        "volume": data.get("volume"),
        "issue": data.get("issue"),
        "page": data.get("pages") or data.get("page"),
        "DOI": doi or "",
        "URL": url,
        "type": data.get("itemType", "article"),
    }
    item_result = ResolvedItem(
        zotero_item_id=None,
        citation_key=citation_key,
        title=title,
        authors=authors,
        year=year,
        doi=doi,
        url=url,
        csl_json=_crossref_to_csl(work, citation_key),
        raw={**data, "metadata_provider": "Zotero translation-server"},
    )
    item_result.formatted_citation = _formatted_citation(authors, year)
    item_result.formatted_bibliography_entry = _formatted_bibliography(work, authors, year)
    item_result.bibtex = _bibtex(work, citation_key)
    return item_result


def _item_from_bibtex(bibtex: str, source_url: str, *, provider: str) -> ResolvedItem:
    key, fields = _parse_bibtex_entry(bibtex)
    title = fields.get("title") or "Untitled"
    authors = _split_bibtex_authors(fields.get("author", ""))
    year = _year_from_date(fields.get("year"))
    doi = _clean_doi(fields.get("doi", "")) or None
    url = fields.get("url") or source_url
    work = {
        "title": [title],
        "author": [_name_to_crossref_author(author) for author in authors],
        "published-online": {"date-parts": [[year]]} if year else {},
        "container-title": [fields.get("booktitle") or fields.get("journal") or provider],
        "volume": fields.get("volume"),
        "page": fields.get("pages"),
        "DOI": doi or "",
        "URL": url,
        "type": "paper-conference" if fields.get("booktitle") else "article",
    }
    item = ResolvedItem(
        zotero_item_id=None,
        citation_key=key or _citation_key(authors, title, year),
        title=title,
        authors=authors,
        year=year,
        doi=doi,
        url=url,
        csl_json=_crossref_to_csl(work, key or _citation_key(authors, title, year)),
        raw={**fields, "metadata_provider": provider},
    )
    item.formatted_citation = _formatted_citation(authors, year)
    item.formatted_bibliography_entry = _formatted_bibliography(work, authors, year)
    item.bibtex = bibtex
    return item


def _item_from_openreview(note: dict[str, Any], source_url: str) -> ResolvedItem:
    content = note.get("content") or {}
    title = _openreview_value(content.get("title")) or "Untitled"
    authors_value = _openreview_value(content.get("authors")) or []
    authors = authors_value if isinstance(authors_value, list) else _split_bibtex_authors(str(authors_value))
    venue = _openreview_value(content.get("venue")) or _openreview_value(content.get("venueid")) or "OpenReview"
    year = _year_from_date(str(note.get("pdate") or note.get("cdate") or note.get("tcdate") or ""))
    if not year:
        year = _year_from_date(str(_openreview_value(content.get("year")) or ""))
    if not year:
        year = _year_from_date(str(venue))
    url = source_url or f"https://openreview.net/forum?id={note.get('id') or note.get('forum')}"
    citation_key = _citation_key(authors, title, year)
    work = {
        "title": [title],
        "author": [_name_to_crossref_author(author) for author in authors],
        "published-online": {"date-parts": [[year]]} if year else {},
        "container-title": [venue],
        "URL": url,
        "type": "paper-conference",
    }
    item = ResolvedItem(
        zotero_item_id=None,
        citation_key=citation_key,
        title=title,
        authors=authors,
        year=year,
        doi=None,
        url=url,
        csl_json=_crossref_to_csl(work, citation_key),
        raw={**note, "metadata_provider": "OpenReview"},
    )
    item.formatted_citation = _formatted_citation(authors, year)
    item.formatted_bibliography_entry = _formatted_bibliography(work, authors, year)
    item.bibtex = _bibtex(work, citation_key)
    return item


def _item_from_webpage(html_body: str, source_url: str, expected_title: str | None = None) -> ResolvedItem | None:
    title = (
        _first_meta(html_body, "citation_title")
        or _first_meta(html_body, "dc.title")
        or _first_meta(html_body, "og:title", attr="property")
        or _first_meta(html_body, "twitter:title")
        or _html_title(html_body)
        or expected_title
    )
    if not title:
        return None
    if expected_title and _title_similarity(expected_title, title) < 0.5:
        title = expected_title

    authors = _all_meta(html_body, "citation_author")
    if not authors:
        if author := _first_meta(html_body, "author"):
            authors = _split_web_authors(author)
    authors = [_clean_text(author) for author in authors if _clean_text(author)]

    date = (
        _first_meta(html_body, "citation_publication_date")
        or _first_meta(html_body, "article:published_time", attr="property")
        or _first_meta(html_body, "dc.date")
        or _first_meta(html_body, "date")
    )
    year = _year_from_date(date)
    site = _first_meta(html_body, "og:site_name", attr="property") or urllib.parse.urlsplit(source_url).netloc
    citation_key = _citation_key(authors, title, year)
    work = {
        "title": [title],
        "author": [_name_to_crossref_author(author) for author in authors],
        "published-online": {"date-parts": [[year]]} if year else {},
        "container-title": [site],
        "URL": source_url,
        "type": "webpage",
    }
    item = ResolvedItem(
        zotero_item_id=None,
        citation_key=citation_key,
        title=title,
        authors=authors,
        year=year,
        doi=None,
        url=source_url,
        csl_json=_crossref_to_csl(work, citation_key),
        raw={"metadata_provider": "Web page metadata", "site": site},
    )
    item.formatted_citation = _formatted_citation(authors, year) or f"({title})"
    item.formatted_bibliography_entry = _formatted_bibliography(work, authors, year)
    item.bibtex = _bibtex(work, citation_key)
    return item


def _item_from_supplied_source(source: SourceInput) -> ResolvedItem | None:
    if not source.title:
        return None
    if not any((source.authors, source.year, source.container, source.url, source.doi)):
        return None
    authors = list(source.authors)
    citation_key = _citation_key(authors, source.title, source.year)
    work = {
        "title": [source.title],
        "author": [_name_to_crossref_author(author) for author in authors],
        "published-online": {"date-parts": [[source.year]]} if source.year else {},
        "container-title": [source.container] if source.container else [],
        "DOI": source.doi or "",
        "URL": source.url or (f"https://doi.org/{source.doi}" if source.doi else None),
        "type": "webpage" if source.url and not source.doi else "article",
    }
    item = ResolvedItem(
        zotero_item_id=None,
        citation_key=citation_key,
        title=source.title,
        authors=authors,
        year=source.year,
        doi=source.doi,
        url=work["URL"],
        csl_json=_crossref_to_csl(work, citation_key),
        raw={"metadata_provider": "Supplied metadata"},
    )
    item.formatted_citation = _formatted_citation(authors, source.year) or f"({source.title})"
    item.formatted_bibliography_entry = _formatted_bibliography(work, authors, source.year)
    item.bibtex = _bibtex(work, citation_key)
    return item


def _merge_supplied_metadata(item: ResolvedItem, source: SourceInput) -> dict[str, Any] | None:
    supplied = _supplied_metadata_fields(source)
    if not supplied:
        return None

    used: list[str] = []
    unused: list[str] = []
    field_sources = _public_metadata_sources(item)
    work = _work_from_item(item)
    public_values = _public_metadata_values(item, work)

    if supplied.get("authors"):
        if not item.authors:
            item.authors = list(supplied["authors"])
            work["author"] = [_name_to_crossref_author(author) for author in item.authors]
            field_sources["authors"] = "supplied_fill"
            used.append("authors")
        else:
            unused.append("authors")

    if supplied.get("year"):
        if not item.year:
            item.year = supplied["year"]
            work["published-online"] = {"date-parts": [[item.year]]}
            field_sources["year"] = "supplied_fill"
            used.append("year")
        else:
            unused.append("year")

    if supplied.get("title"):
        if not item.title:
            item.title = supplied["title"]
            work["title"] = [item.title]
            field_sources["title"] = "supplied_fill"
            used.append("title")
        else:
            unused.append("title")

    if supplied.get("container"):
        if not _first(work.get("container-title")):
            work["container-title"] = [supplied["container"]]
            field_sources["container"] = "supplied_fill"
            used.append("container")
        else:
            unused.append("container")

    if supplied.get("url"):
        if not item.url and not work.get("URL"):
            item.url = supplied["url"]
            work["URL"] = item.url
            field_sources["url"] = "supplied_fill"
            used.append("url")
        else:
            unused.append("url")

    for identifier in ("doi", "arxiv"):
        if supplied.get(identifier):
            unused.append(identifier)

    if not used and not unused:
        return None

    item.citation_key = item.citation_key or _citation_key(item.authors, item.title, item.year)
    item.csl_json = _crossref_to_csl(work, item.citation_key)
    item.formatted_citation = _formatted_citation(item.authors, item.year) or (f"({item.title})" if item.title else None)
    item.formatted_bibliography_entry = _formatted_bibliography(work, item.authors, item.year)
    item.bibtex = _bibtex(work, item.citation_key)

    for field in unused:
        field_sources[field] = "unused_supplied"
    field_records = _metadata_merge_field_records(field_sources, public_values, supplied, used, unused)
    mismatches = [record for record in field_records if record.get("mismatch")]
    metadata_merge = {
        "fields": field_sources,
        "field_records": field_records,
        "supplied_fields_used": used,
        "supplied_fields_unused": unused,
    }
    if mismatches:
        metadata_merge["mismatches"] = mismatches
    result = {
        "metadata_merge": metadata_merge,
        "supplied_fields_used": used,
        "supplied_fields_unused": unused,
    }
    if mismatches:
        result["mismatched_supplied_fields"] = [record["field"] for record in mismatches]
    return result


_PROVENANCE_FIELDS = ("title", "authors", "year", "container", "url", "doi", "arxiv")
_IMPORTANT_MISMATCH_FIELDS = {"title", "authors", "year", "container"}


def _metadata_merge_field_records(
    field_sources: dict[str, str],
    public_values: dict[str, Any],
    supplied: dict[str, Any],
    used: list[str],
    unused: list[str],
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for field in _PROVENANCE_FIELDS:
        public_value = public_values.get(field)
        supplied_value = supplied.get(field)
        if public_value in (None, "", []) and supplied_value in (None, "", []):
            continue

        record: dict[str, Any] = {"field": field}
        if public_value not in (None, "", []):
            record["public_value"] = public_value
        if supplied_value not in (None, "", []):
            record["supplied_value"] = supplied_value

        if field in used:
            record["decision"] = "used_supplied_fill"
            record["reason"] = f"Public metadata did not include {field}; Yada filled it from caller-supplied input."
        elif field in unused:
            record["decision"] = "kept_public"
            if _metadata_values_match(field, public_value, supplied_value):
                record["reason"] = f"Public metadata already included {field}; supplied value matched and was not needed."
            else:
                record["reason"] = f"Public metadata already included {field}; Yada kept the public value and ignored the supplied value."
        elif field_sources.get(field) == "public":
            record["decision"] = "public_only"
            record["reason"] = f"Public metadata supplied {field}; caller did not supply this field."
        else:
            continue

        comparison: dict[str, Any] | None = None
        if public_value not in (None, "", []) and supplied_value not in (None, "", []):
            comparison = _metadata_match_details(field, public_value, supplied_value)
            record["match"] = comparison["match"]
            record["match_confidence"] = comparison["confidence"]
            record["match_details"] = comparison["details"]

        if (
            field in _IMPORTANT_MISMATCH_FIELDS
            and public_value not in (None, "", [])
            and supplied_value not in (None, "", [])
            and comparison
            and not comparison["match"]
        ):
            record["mismatch"] = True
        records.append(record)
    return records


def _metadata_values_match(field: str, public_value: Any, supplied_value: Any) -> bool:
    return _metadata_match_details(field, public_value, supplied_value)["match"]


def _metadata_match_details(field: str, public_value: Any, supplied_value: Any) -> dict[str, Any]:
    if field == "title":
        return _title_match_details(public_value, supplied_value)
    if field == "authors":
        return _author_list_match_details(public_value, supplied_value)
    if field == "container":
        return _container_match_details(public_value, supplied_value)

    public_normalized = _normalize_metadata_scalar(public_value)
    supplied_normalized = _normalize_metadata_scalar(supplied_value)
    match = public_normalized == supplied_normalized
    return {
        "match": match,
        "confidence": 1.0 if match else 0.0,
        "details": {
            "comparison": "normalized_exact",
            "public_normalized": public_normalized,
            "supplied_normalized": supplied_normalized,
        },
    }


def _title_match_details(public_value: Any, supplied_value: Any) -> dict[str, Any]:
    public_text = _normalize_metadata_scalar(public_value)
    supplied_text = _normalize_metadata_scalar(supplied_value)
    jaccard = _title_similarity(public_text, supplied_text)
    public_tokens = set(_title_tokens(public_text))
    supplied_tokens = set(_title_tokens(supplied_text))
    overlap = (
        len(public_tokens & supplied_tokens) / min(len(public_tokens), len(supplied_tokens))
        if public_tokens and supplied_tokens
        else 0.0
    )
    confidence = 1.0 if public_text == supplied_text else max(jaccard, overlap)
    return {
        "match": confidence >= 0.72,
        "confidence": round(confidence, 3),
        "details": {
            "comparison": "title_similarity",
            "jaccard": round(jaccard, 3),
            "token_overlap": round(overlap, 3),
            "threshold": 0.72,
        },
    }


def _author_list_match_details(public_value: Any, supplied_value: Any) -> dict[str, Any]:
    public_authors = _author_values(public_value)
    supplied_authors = _author_values(supplied_value)
    if not public_authors or not supplied_authors:
        return {
            "match": False,
            "confidence": 0.0,
            "details": {"comparison": "author_names", "reason": "missing_author_values"},
        }
    if len(public_authors) != len(supplied_authors):
        return {
            "match": False,
            "confidence": 0.0,
            "details": {
                "comparison": "author_names",
                "public_count": len(public_authors),
                "supplied_count": len(supplied_authors),
            },
        }

    remaining = list(supplied_authors)
    scores: list[float] = []
    for public_author in public_authors:
        best_index = -1
        best_score = -1.0
        for index, supplied_author in enumerate(remaining):
            score = _author_name_similarity(public_author, supplied_author)
            if score > best_score:
                best_index = index
                best_score = score
        if best_index >= 0:
            remaining.pop(best_index)
            scores.append(best_score)

    confidence = min(scores) if scores else 0.0
    return {
        "match": confidence >= 0.85,
        "confidence": round(confidence, 3),
        "details": {
            "comparison": "author_names",
            "threshold": 0.85,
            "pair_scores": [round(score, 3) for score in scores],
            "order_sensitive": False,
        },
    }


def _container_match_details(public_value: Any, supplied_value: Any) -> dict[str, Any]:
    public_text = _normalize_metadata_scalar(public_value)
    supplied_text = _normalize_metadata_scalar(supplied_value)
    public_tokens = _venue_tokens(public_text)
    supplied_tokens = _venue_tokens(supplied_text)
    public_token_set = set(public_tokens)
    supplied_token_set = set(supplied_tokens)
    jaccard = (
        len(public_token_set & supplied_token_set) / len(public_token_set | supplied_token_set)
        if public_tokens and supplied_tokens
        else 0.0
    )
    overlap = (
        len(public_token_set & supplied_token_set) / min(len(public_token_set), len(supplied_token_set))
        if public_tokens and supplied_tokens
        else 0.0
    )
    acronym_match = bool(public_tokens and supplied_tokens and _venue_acronym(public_tokens) == _venue_acronym(supplied_tokens))
    compact_match = _compact_metadata_text(public_text) == _compact_metadata_text(supplied_text)
    confidence = 1.0 if compact_match or acronym_match else max(jaccard, overlap)
    return {
        "match": confidence >= 0.72,
        "confidence": round(confidence, 3),
        "details": {
            "comparison": "container_similarity",
            "jaccard": round(jaccard, 3),
            "token_overlap": round(overlap, 3),
            "acronym_match": acronym_match,
            "threshold": 0.72,
        },
    }


def _author_values(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        value = [value]
    return [str(author) for author in value if _normalize_metadata_scalar(author)]


def _author_name_similarity(public_author: str, supplied_author: str) -> float:
    public_tokens = _person_name_tokens(public_author)
    supplied_tokens = _person_name_tokens(supplied_author)
    if not public_tokens or not supplied_tokens:
        return 0.0
    if public_tokens == supplied_tokens:
        return 1.0
    if set(public_tokens) == set(supplied_tokens):
        return 0.97

    public_family = public_tokens[-1]
    supplied_family = supplied_tokens[-1]
    public_given = public_tokens[:-1]
    supplied_given = supplied_tokens[:-1]
    if public_family == supplied_family:
        if _given_names_compatible(public_given, supplied_given):
            return 0.95
        return 0.72

    token_overlap = len(set(public_tokens) & set(supplied_tokens)) / len(set(public_tokens) | set(supplied_tokens))
    return token_overlap


def _person_name_tokens(value: str) -> list[str]:
    normalized = _normalize_author_name(value)
    return re.findall(r"[a-z0-9]+", normalized.casefold())


def _given_names_compatible(public_given: list[str], supplied_given: list[str]) -> bool:
    if not public_given or not supplied_given:
        return True
    public_initials = [token[0] for token in public_given if token]
    supplied_initials = [token[0] for token in supplied_given if token]
    if public_initials != supplied_initials:
        return False
    for public_token, supplied_token in zip(public_given, supplied_given):
        if public_token == supplied_token:
            continue
        if len(public_token) == 1 or len(supplied_token) == 1:
            continue
        return False
    return True


def _normalize_metadata_scalar(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip().casefold()


def _compact_metadata_text(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.casefold())


def _venue_tokens(value: str) -> list[str]:
    stopwords = {"a", "an", "and", "for", "in", "of", "on", "the"}
    return [token for token in re.findall(r"[a-z0-9]+", value.casefold()) if token not in stopwords]


def _venue_acronym(tokens: list[str]) -> str:
    return "".join(token[0] for token in tokens if token)


def _public_metadata_values(item: ResolvedItem, work: dict[str, Any] | None = None) -> dict[str, Any]:
    work = work or _work_from_item(item)
    values: dict[str, Any] = {}
    if item.title:
        values["title"] = item.title
    if item.authors:
        values["authors"] = list(item.authors)
    if item.year:
        values["year"] = item.year
    if container := _first(work.get("container-title")):
        values["container"] = container
    if item.url:
        values["url"] = item.url
    if item.doi:
        values["doi"] = item.doi
    if arxiv := _public_arxiv_value(item):
        values["arxiv"] = arxiv
    return values


def _public_arxiv_value(item: ResolvedItem) -> str | None:
    raw = item.raw if isinstance(item.raw, dict) else {}
    if raw.get("archivePrefix") == "arXiv" and raw.get("eprint"):
        return str(raw["eprint"])
    csl = item.csl_json if isinstance(item.csl_json, dict) else {}
    if csl.get("archivePrefix") == "arXiv" and csl.get("eprint"):
        return str(csl["eprint"])
    if raw.get("eprint") and raw.get("metadata_provider") == "arXiv":
        return str(raw["eprint"])
    return None


def _supplied_metadata_fields(source: SourceInput) -> dict[str, Any]:
    supplied: dict[str, Any] = {}
    if source.authors:
        supplied["authors"] = list(source.authors)
    for field in ("year", "title", "container", "url", "doi", "arxiv"):
        value = getattr(source, field)
        if value:
            supplied[field] = value
    return supplied


def _public_metadata_sources(item: ResolvedItem) -> dict[str, str]:
    sources = {}
    if item.authors:
        sources["authors"] = "public"
    if item.year:
        sources["year"] = "public"
    if item.title:
        sources["title"] = "public"
    if item.url:
        sources["url"] = "public"
    if item.doi:
        sources["doi"] = "public"
    if item.raw.get("eprint") or item.raw.get("archivePrefix") == "arXiv":
        sources["arxiv"] = "public"
    if _first(_work_from_item(item).get("container-title")):
        sources["container"] = "public"
    return sources


def _work_from_item(item: ResolvedItem) -> dict[str, Any]:
    raw = item.raw if isinstance(item.raw, dict) else {}
    csl = item.csl_json if isinstance(item.csl_json, dict) else {}
    container = (
        _first(raw.get("container-title"))
        or raw.get("publicationTitle")
        or raw.get("websiteTitle")
        or raw.get("booktitle")
        or raw.get("journal")
        or raw.get("site")
        or csl.get("container-title")
    )
    work = {
        "title": [item.title] if item.title else [],
        "author": [_name_to_crossref_author(author) for author in item.authors],
        "published-online": {"date-parts": [[item.year]]} if item.year else {},
        "container-title": [container] if container else [],
        "volume": raw.get("volume") or csl.get("volume"),
        "issue": raw.get("issue") or csl.get("issue"),
        "page": raw.get("page") or raw.get("pages") or csl.get("page"),
        "DOI": item.doi or raw.get("DOI") or raw.get("doi") or "",
        "URL": item.url or raw.get("URL") or raw.get("url") or csl.get("URL"),
        "type": raw.get("type") or csl.get("type") or "article",
        "archivePrefix": raw.get("archivePrefix"),
        "eprint": raw.get("eprint"),
    }
    return {key: value for key, value in work.items() if value not in (None, "", [])}


_SOURCE_TYPE_HINTS = {
    "article": "article",
    "article-journal": "article-journal",
    "audio": "broadcast",
    "blog": "post-weblog",
    "blog-post": "post-weblog",
    "blogpost": "post-weblog",
    "book": "book",
    "book-chapter": "chapter",
    "broadcast": "broadcast",
    "case": "legal_case",
    "chapter": "chapter",
    "conference": "paper-conference",
    "conference-paper": "paper-conference",
    "conferencepaper": "paper-conference",
    "dataset": "dataset",
    "dissertation": "thesis",
    "doctoral-dissertation": "phdthesis",
    "doctoral-thesis": "phdthesis",
    "document": "document",
    "documentation": "document",
    "encyclopedia": "entry-encyclopedia",
    "encyclopedia-entry": "entry-encyclopedia",
    "entry-encyclopedia": "entry-encyclopedia",
    "journal": "article-journal",
    "journal-article": "article-journal",
    "journalarticle": "article-journal",
    "legal-case": "legal_case",
    "legal_case": "legal_case",
    "legislation": "legislation",
    "magazine": "article-magazine",
    "magazine-article": "article-magazine",
    "master-thesis": "mastersthesis",
    "manual": "document",
    "masters-thesis": "mastersthesis",
    "mastersthesis": "mastersthesis",
    "motion-picture": "motion_picture",
    "newspaper": "article-newspaper",
    "newspaper-article": "article-newspaper",
    "paper-conference": "paper-conference",
    "patent": "patent",
    "phd-dissertation": "phdthesis",
    "phd-thesis": "phdthesis",
    "podcast": "broadcast",
    "posted-content": "posted-content",
    "preprint": "posted-content",
    "presentation": "speech",
    "proceedings-article": "paper-conference",
    "report": "report",
    "software": "software",
    "spec": "standard",
    "specification": "standard",
    "speech": "speech",
    "slides": "speech",
    "standard": "standard",
    "statute": "legislation",
    "technical-report": "report",
    "techreport": "report",
    "thesis": "thesis",
    "video": "motion_picture",
    "web-page": "webpage",
    "webpage": "webpage",
    "website": "webpage",
    "white-paper": "report",
    "whitepaper": "report",
    "working-paper": "report",
    "workingpaper": "report",
}


def _normalize_source_type(value: str | None) -> str | None:
    if not value:
        return None
    key = re.sub(r"[\s_]+", "-", value.strip().lower())
    return _SOURCE_TYPE_HINTS.get(key)


def _apply_source_type_hint(item: ResolvedItem, source_type: str) -> bool:
    work = _work_from_item(item)
    if _work_has_strong_identifier(work):
        return False
    if work.get("type") == source_type:
        return False
    work["type"] = source_type
    item.citation_key = item.citation_key or _citation_key(item.authors, item.title, item.year)
    item.csl_json = _crossref_to_csl(work, item.citation_key)
    item.formatted_bibliography_entry = _formatted_bibliography(work, item.authors, item.year)
    item.bibtex = _bibtex(work, item.citation_key)
    item.raw["source_type"] = source_type
    return True


def _work_has_strong_identifier(work: dict[str, Any]) -> bool:
    return bool(_clean_doi(work.get("DOI", "")) or work.get("archivePrefix") or work.get("eprint"))


def _crossref_to_csl(work: dict[str, Any], citation_key: str) -> dict[str, Any]:
    doi = _clean_doi(work.get("DOI", ""))
    work_type = str(work.get("type") or "article")
    csl_type = "article-journal" if work_type == "journal-article" else work_type
    if work_type in {"phdthesis", "mastersthesis"}:
        csl_type = "thesis"
    return {
        "id": citation_key,
        "type": csl_type,
        "title": _first(work.get("title")),
        "author": [
            {"given": author.get("given"), "family": author.get("family")}
            for author in work.get("author", [])
            if author.get("family") or author.get("given")
        ],
        "issued": {"date-parts": [[int(work_year)]]} if (work_year := _year_from_crossref(work)) and work_year.isdigit() else None,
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
    url = work.get("URL")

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
    elif url:
        parts.append(str(url))
    return " ".join(parts)


def _bibtex(work: dict[str, Any], citation_key: str) -> str:
    container = _first(work.get("container-title"))
    fields = {
        "title": _first(work.get("title")),
        "author": " and ".join(_bibtex_author(author) for author in work.get("author", [])),
        "year": _year_from_crossref(work),
        "doi": _clean_doi(work.get("DOI", "")),
        "url": work.get("URL"),
        "archivePrefix": work.get("archivePrefix"),
        "eprint": work.get("eprint"),
    }
    entry_type = _bibtex_entry_type(work, fields)
    if entry_type == "book":
        fields["publisher"] = container
    elif entry_type == "incollection":
        fields["booktitle"] = container
        fields["pages"] = work.get("page")
    elif entry_type == "inproceedings":
        fields["booktitle"] = container
        fields["pages"] = work.get("page")
    elif entry_type in {"phdthesis", "mastersthesis"}:
        fields["school"] = container
    elif entry_type == "techreport":
        fields["institution"] = container
        if report_type := _bibtex_report_type(work):
            fields["type"] = report_type
    elif entry_type == "misc":
        fields["howpublished"] = container
    else:
        fields["journal"] = container
        fields["volume"] = work.get("volume")
        fields["number"] = work.get("issue")
        fields["pages"] = work.get("page")
    lines = [f"@{entry_type}{{{citation_key},"]
    for key, value in fields.items():
        if value:
            lines.append(f"  {key} = {{{value}}},")
    if len(lines) > 1:
        lines[-1] = lines[-1].rstrip(",")
    lines.append("}")
    return "\n".join(lines)


def _bibtex_entry_type(work: dict[str, Any], fields: dict[str, Any]) -> str:
    work_type = str(work.get("type") or "").lower()
    article_types = {
        "article",
        "article-magazine",
        "article-newspaper",
        "article-journal",
        "journalarticle",
        "journal-article",
    }
    conference_types = {
        "conference",
        "conferencepaper",
        "paper-conference",
        "proceedings",
        "proceedings-article",
        "proceedings-series",
    }
    preprint_types = {
        "posted-content",
        "preprint",
    }
    book_types = {"book"}
    collection_types = {"book-chapter", "chapter", "entry-encyclopedia", "reference-entry"}
    report_types = {"report", "standard"}
    thesis_types = {"dissertation", "thesis", "phdthesis", "mastersthesis"}
    web_types = {
        "broadcast",
        "blogpost",
        "computerprogram",
        "dataset",
        "document",
        "documentation",
        "legal_case",
        "legislation",
        "motion_picture",
        "patent",
        "post-weblog",
        "software",
        "speech",
        "website",
        "webpage",
    }
    if work_type in conference_types:
        return "inproceedings"
    if work_type in preprint_types:
        return "article" if _bibtex_has_strong_identifier(fields) else "misc"
    if work_type in article_types:
        return "article"
    if work_type in book_types:
        return "book"
    if work_type in collection_types:
        return "incollection"
    if work_type == "mastersthesis":
        return "mastersthesis"
    if work_type in thesis_types:
        return "phdthesis"
    if work_type in report_types:
        return "techreport"
    if work_type in web_types:
        return "misc"
    if _bibtex_has_strong_identifier(fields):
        return "article"
    if fields.get("url") and not (fields.get("journal") and fields.get("author") and fields.get("year")):
        return "misc"
    return "article"


def _bibtex_has_strong_identifier(fields: dict[str, Any]) -> bool:
    return bool(fields.get("doi") or fields.get("archivePrefix") or fields.get("eprint"))


def _bibtex_report_type(work: dict[str, Any]) -> str | None:
    work_type = str(work.get("type") or "").lower()
    if work_type == "standard":
        return "Standard"
    if work_type == "report":
        return "Technical report"
    return None


def _bibliographic_query_from_url(url: str) -> str | None:
    parsed = urllib.parse.urlsplit(url)
    host = parsed.netloc.lower()
    query = urllib.parse.parse_qs(parsed.query)
    if host.endswith("opg.optica.org") and query.get("uri"):
        return query["uri"][0]
    return None


def _is_pmlr_url(url: str) -> bool:
    return urllib.parse.urlsplit(url).netloc.lower().endswith("proceedings.mlr.press")


def _extract_pmlr_bibtex(html_body: str) -> str | None:
    match = re.search(r'<code[^>]+id=["\']bibtex["\'][^>]*>(.*?)</code>', html_body, flags=re.DOTALL | re.IGNORECASE)
    if not match:
        return None
    return html.unescape(re.sub(r"<[^>]+>", "", match.group(1))).strip()


def _openreview_id_from_url(url: str) -> str | None:
    parsed = urllib.parse.urlsplit(url)
    if not parsed.netloc.lower().endswith("openreview.net"):
        return None
    path = parsed.path.strip("/").lower()
    if path not in {"forum", "pdf"}:
        return None
    query = urllib.parse.parse_qs(parsed.query)
    return query.get("id", [None])[0]


@dataclass(frozen=True)
class _PlatformRecognizer:
    name: str
    reason: str
    hosts: tuple[str, ...] = ()
    host_suffixes: tuple[str, ...] = ()
    generic_paths: tuple[str, ...] = ("",)
    is_record_url: Callable[[urllib.parse.SplitResult], bool] | None = None

    def non_record_reason(self, parsed: urllib.parse.SplitResult) -> str | None:
        host = parsed.netloc.lower()
        path = parsed.path.strip("/").lower()
        if not self._matches_host(host):
            return None
        if self.is_record_url and self.is_record_url(parsed):
            return None
        if path in self.generic_paths:
            return self.reason
        return None

    def _matches_host(self, host: str) -> bool:
        return host in self.hosts or any(host.endswith(suffix) for suffix in self.host_suffixes)


def _openreview_record_url(parsed: urllib.parse.SplitResult) -> bool:
    path = parsed.path.strip("/").lower()
    if path not in {"forum", "pdf"}:
        return False
    query = urllib.parse.parse_qs(parsed.query)
    return bool(query.get("id", [None])[0])


def _github_record_url(parsed: urllib.parse.SplitResult) -> bool:
    parts = [part for part in parsed.path.strip("/").split("/") if part]
    return len(parts) >= 2


def _semantic_scholar_record_url(parsed: urllib.parse.SplitResult) -> bool:
    parts = [part.lower() for part in parsed.path.strip("/").split("/") if part]
    return len(parts) >= 2 and parts[0] in {"paper", "reader"}


_PLATFORM_RECOGNIZERS = (
    _PlatformRecognizer(
        name="OpenReview",
        host_suffixes=("openreview.net",),
        generic_paths=("", "forum", "pdf", "group"),
        is_record_url=_openreview_record_url,
        reason="OpenReview URL does not identify a concrete forum, note, or record.",
    ),
    _PlatformRecognizer(
        name="arXiv",
        hosts=("arxiv.org", "www.arxiv.org"),
        reason="arXiv URL does not identify a concrete abstract or paper record.",
    ),
    _PlatformRecognizer(
        name="DOI",
        hosts=("doi.org", "dx.doi.org"),
        reason="DOI resolver URL does not include a DOI.",
    ),
    _PlatformRecognizer(
        name="GitHub",
        hosts=("github.com", "www.github.com"),
        is_record_url=_github_record_url,
        reason="GitHub platform URL does not identify a concrete repository, release, or source record.",
    ),
    _PlatformRecognizer(
        name="Semantic Scholar",
        hosts=("semanticscholar.org", "www.semanticscholar.org"),
        generic_paths=("", "search"),
        is_record_url=_semantic_scholar_record_url,
        reason="Semantic Scholar URL does not identify a concrete paper record.",
    ),
    _PlatformRecognizer(
        name="Zenodo",
        hosts=("zenodo.org", "www.zenodo.org"),
        reason="Zenodo URL does not identify a concrete record.",
    ),
    _PlatformRecognizer(
        name="OSF",
        hosts=("osf.io", "www.osf.io"),
        reason="OSF URL does not identify a concrete project or record.",
    ),
    _PlatformRecognizer(
        name="Figshare",
        hosts=("figshare.com", "www.figshare.com"),
        reason="Figshare URL does not identify a concrete item.",
    ),
)


def _non_record_platform_page_reason(url: str) -> str | None:
    parsed = urllib.parse.urlsplit(url)
    for recognizer in _PLATFORM_RECOGNIZERS:
        if reason := recognizer.non_record_reason(parsed):
            return reason
    return None


def _first_meta(html_body: str, name: str, *, attr: str = "name") -> str | None:
    values = _all_meta(html_body, name, attr=attr)
    return values[0] if values else None


def _all_meta(html_body: str, name: str, *, attr: str = "name") -> list[str]:
    values = []
    pattern = rf"<meta\b(?=[^>]*\b{attr}=[\"']{re.escape(name)}[\"'])(?=[^>]*\bcontent=[\"']([^\"']+)[\"'])[^>]*>"
    for match in re.finditer(pattern, html_body, flags=re.IGNORECASE):
        values.append(_clean_text(html.unescape(match.group(1))))
    reverse = rf"<meta\b(?=[^>]*\bcontent=[\"']([^\"']+)[\"'])(?=[^>]*\b{attr}=[\"']{re.escape(name)}[\"'])[^>]*>"
    for match in re.finditer(reverse, html_body, flags=re.IGNORECASE):
        value = _clean_text(html.unescape(match.group(1)))
        if value not in values:
            values.append(value)
    return values


def _html_title(html_body: str) -> str | None:
    match = re.search(r"<title[^>]*>(.*?)</title>", html_body, flags=re.IGNORECASE | re.DOTALL)
    if not match:
        return None
    return _clean_text(html.unescape(re.sub(r"<[^>]+>", "", match.group(1))))


def _split_web_authors(value: str) -> list[str]:
    return [author.strip() for author in re.split(r";|\s+and\s+|,\s*(?=[A-Z][A-Za-z.-]+(?:\s|$))", value) if author.strip()]


def _clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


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
            year = str(parts[0][0])
            return year if re.match(r"^\d{4}$", year) else None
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


def _parse_bibtex_entry(bibtex: str) -> tuple[str | None, dict[str, str]]:
    key_match = re.search(r"@\w+\s*\{\s*([^,\s]+)", bibtex)
    key = key_match.group(1) if key_match else None
    fields: dict[str, str] = {}
    for match in re.finditer(r"(\w+)\s*=\s*([\{\"])", bibtex):
        name = match.group(1).lower()
        opener = match.group(2)
        value, _ = _read_bibtex_value(bibtex, match.end(), opener)
        fields[name] = re.sub(r"\s+", " ", value).strip()
    return key, fields


def _read_bibtex_value(text: str, start: int, opener: str) -> tuple[str, int]:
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


def _split_bibtex_authors(value: str) -> list[str]:
    if not value:
        return []
    return [_normalize_bibtex_author(author.strip()) for author in re.split(r"\s+and\s+", value) if author.strip()]


def _normalize_bibtex_author(name: str) -> str:
    name = name.strip("{} ")
    if "," not in name:
        return name
    family, given = [part.strip() for part in name.split(",", 1)]
    return f"{given} {family}".strip()


def _openreview_value(value: Any) -> Any:
    if isinstance(value, dict) and "value" in value:
        return value["value"]
    return value


def _biorxiv_doi_from_text(value: str) -> str | None:
    match = re.search(r"10\.1101/\d{4}\.\d{2}\.\d{2}\.\d+(?:v\d+)?", value, re.IGNORECASE)
    return _clean_doi(match.group(0)) if match else None


def _is_biorxiv_doi(value: str) -> bool:
    return _biorxiv_doi_from_text(value) is not None


def _server_from_doi_or_url(value: str) -> str | None:
    parsed = urllib.parse.urlsplit(value)
    host = parsed.netloc.lower()
    if "medrxiv.org" in host:
        return "medrxiv"
    if "biorxiv.org" in host:
        return "biorxiv"
    return None


def _arxiv_id_from_text(value: str) -> str | None:
    parsed = urllib.parse.urlsplit(value)
    text = parsed.path if parsed.scheme and parsed.netloc else value
    match = re.search(r"(?:arxiv:|/(?:abs|pdf)/)?(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)", text, re.IGNORECASE)
    return _clean_arxiv_id(match.group(1)) if match else None


def _clean_arxiv_id(value: str) -> str:
    value = value.strip()
    value = re.sub(r"^arxiv:", "", value, flags=re.IGNORECASE)
    value = re.sub(r"\.pdf$", "", value, flags=re.IGNORECASE)
    return value


def _title_similarity(expected: str, actual: str) -> float:
    expected_tokens = set(_title_tokens(expected))
    actual_tokens = set(_title_tokens(actual))
    if not expected_tokens or not actual_tokens:
        return 0.0
    return len(expected_tokens & actual_tokens) / len(expected_tokens | actual_tokens)


def _title_tokens(value: str) -> list[str]:
    return [token for token in re.findall(r"[a-z0-9]+", value.lower()) if len(token) > 2]


def _xml_text(element: ET.Element | None) -> str:
    if element is None or element.text is None:
        return ""
    return re.sub(r"\s+", " ", element.text).strip()


def _name_to_crossref_author(name: str) -> dict[str, str]:
    parts = name.split()
    if len(parts) <= 1:
        return {"family": name}
    return {"given": " ".join(parts[:-1]), "family": parts[-1]}


def _zotero_creator_name(creator: dict[str, Any]) -> str:
    if creator.get("name"):
        return str(creator["name"])
    return " ".join(str(part) for part in [creator.get("firstName"), creator.get("lastName")] if part)


def _split_biorxiv_authors(value: str) -> list[str]:
    if not value:
        return []
    return [_normalize_author_name(author.strip()) for author in re.split(r";|\s+and\s+", value) if author.strip()]


def _normalize_author_name(name: str) -> str:
    if "," not in name:
        return name
    family, given = [part.strip() for part in name.split(",", 1)]
    return f"{given} {family}".strip()


def _year_from_date(value: str | None) -> str | None:
    if not value:
        return None
    match = re.search(r"\b(\d{4})\b", value)
    return match.group(1) if match else None


def _default_cache_dir() -> Path:
    if local_app_data := os.environ.get("LOCALAPPDATA"):
        return Path(local_app_data) / "Yada" / "cache"
    if xdg_cache := os.environ.get("XDG_CACHE_HOME"):
        return Path(xdg_cache) / "yada"
    return Path.home() / ".cache" / "yada"


def _user_agent() -> str:
    return "Yada/0.1 (https://github.com/local/yada; mailto:none@example.com)"
