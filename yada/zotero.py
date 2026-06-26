from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .models import (
    ResolvedItem,
    SourceInput,
    ambiguous_response,
    resolved_response,
    unresolved_response,
)


class ZoteroError(RuntimeError):
    pass


class ZoteroLocalClient:
    """Small wrapper around Zotero's local HTTP API surface."""

    mode = "local-zotero"

    def __init__(self, base_url: str = "http://127.0.0.1:23119/api", library: str = "users/0"):
        self.base_url = base_url.rstrip("/")
        self.library = library.strip("/")

    def resolve(self, source: SourceInput, *, style: str = "apa", create_minimal: bool = False) -> dict:
        try:
            matches = self._find_candidates(source)
        except ZoteroError as exc:
            return unresolved_response(source, mode=self.mode, message=str(exc))

        if len(matches) > 1:
            return ambiguous_response(
                source,
                matches,
                mode=self.mode,
                message="Multiple Zotero items matched this source. Choose one rather than guessing.",
            )

        if matches:
            return resolved_response(
                source,
                self._hydrate(matches[0], style=style),
                mode=self.mode,
                style=style,
            )

        if create_minimal:
            try:
                created = self._create_minimal_item(source)
                return resolved_response(
                    source,
                    self._hydrate(created, style=style),
                    mode=self.mode,
                    style=style,
                    created=True,
                )
            except ZoteroError as exc:
                return unresolved_response(source, mode=self.mode, message=str(exc))

        return unresolved_response(
            source,
            mode=self.mode,
            message=(
                "No matching Zotero item was found. Import the source into Zotero first, "
                "or rerun with --create-minimal to create a low-confidence placeholder item."
            ),
        )

    def bibliography(self, item_keys: list[str], *, style: str = "apa") -> dict:
        entries: list[str] = []
        missing: list[str] = []
        for key in item_keys:
            try:
                entry = self._get_text(f"{self.library}/items/{urllib.parse.quote(key)}", {"format": "bib", "style": style})
            except ZoteroError:
                missing.append(key)
                continue
            entries.append(_strip_html(entry).strip())

        return {
            "status": "resolved" if not missing else "unresolved",
            "mode": self.mode,
            "style": style,
            "items": item_keys,
            "bibliography": "\n\n".join(entries),
            "missing": missing,
        }

    def _find_candidates(self, source: SourceInput) -> list[ResolvedItem]:
        if source.item_key:
            data = self._get_json(f"{self.library}/items/{urllib.parse.quote(source.item_key)}", {"format": "json"})
            return [self._item_from_zotero_json(data)]

        query = source.primary_query()
        rows = self._get_json(
            f"{self.library}/items",
            {
                "format": "json",
                "q": query,
                "qmode": "everything",
                "limit": "10",
            },
        )
        candidates = [self._item_from_zotero_json(row) for row in rows]
        return [candidate for candidate in candidates if _matches_source(candidate, source)]

    def _hydrate(self, item: ResolvedItem, *, style: str) -> ResolvedItem:
        key = item.zotero_item_id
        item.formatted_bibliography_entry = _strip_html(
            self._get_text(f"{self.library}/items/{urllib.parse.quote(key)}", {"format": "bib", "style": style})
        ).strip()
        item.csl_json = self._get_json(f"{self.library}/items/{urllib.parse.quote(key)}", {"format": "csljson"})
        try:
            item.bibtex = self._get_text(f"{self.library}/items/{urllib.parse.quote(key)}", {"format": "bibtex"}).strip()
        except ZoteroError:
            item.bibtex = None
        item.formatted_citation = None
        return item

    def _create_minimal_item(self, source: SourceInput) -> ResolvedItem:
        if not (source.doi or source.url):
            raise ZoteroError("--create-minimal currently requires a DOI or URL.")

        item_type = "webpage" if source.url and not source.doi else "journalArticle"
        template = self._get_json(f"{self.library}/items/new", {"itemType": item_type})
        template["title"] = source.title or _placeholder_title(source)
        if source.doi:
            template["DOI"] = source.doi
        if source.url:
            template["url"] = source.url

        response = self._post_json(f"{self.library}/items", [template])
        created = response.get("successful", {})
        if not created:
            raise ZoteroError(f"Zotero did not create an item: {response}")
        first = next(iter(created.values()))
        key = first.get("key")
        if not key:
            raise ZoteroError(f"Zotero created an item but did not return a key: {response}")
        return self._item_from_zotero_json(self._get_json(f"{self.library}/items/{key}", {"format": "json"}))

    def _get_json(self, path: str, params: dict[str, str]) -> Any:
        text = self._request("GET", path, params=params)
        return json.loads(text)

    def _get_text(self, path: str, params: dict[str, str]) -> str:
        return self._request("GET", path, params=params)

    def _post_json(self, path: str, payload: Any) -> Any:
        text = self._request("POST", path, data=json.dumps(payload).encode("utf-8"))
        return json.loads(text)

    def _request(self, method: str, path: str, params: dict[str, str] | None = None, data: bytes | None = None) -> str:
        url = f"{self.base_url}/{path.lstrip('/')}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(
            url,
            method=method,
            data=data,
            headers={
                "Content-Type": "application/json",
                "Zotero-API-Version": "3",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise ZoteroError(f"Zotero API request failed with HTTP {exc.code}: {body}") from exc
        except urllib.error.URLError as exc:
            raise ZoteroError(
                "Could not reach Zotero local API at "
                f"{self.base_url}. Start Zotero and enable local API access."
            ) from exc

    def _item_from_zotero_json(self, row: dict[str, Any]) -> ResolvedItem:
        data = row.get("data", row)
        creators = data.get("creators") or []
        return ResolvedItem(
            zotero_item_id=data.get("key") or row.get("key") or "",
            citation_key=data.get("citationKey"),
            title=data.get("title"),
            authors=[_creator_name(creator) for creator in creators if _creator_name(creator)],
            year=_year_from_date(data.get("date")),
            doi=data.get("DOI") or data.get("doi"),
            url=data.get("url"),
            raw=row,
        )


def _matches_source(item: ResolvedItem, source: SourceInput) -> bool:
    if source.doi and item.doi and source.doi.lower() == item.doi.lower():
        return True
    if source.url and item.url and _normalize_url(source.url) == _normalize_url(item.url):
        return True
    if source.title and item.title and source.title.lower() == item.title.lower():
        return True
    return False


def _creator_name(creator: dict[str, Any]) -> str:
    if creator.get("name"):
        return str(creator["name"])
    parts = [creator.get("firstName"), creator.get("lastName")]
    return " ".join(str(part) for part in parts if part)


def _year_from_date(date: str | None) -> str | None:
    if not date:
        return None
    match = re.search(r"\b(\d{4})\b", date)
    return match.group(1) if match else None


def _normalize_url(value: str) -> str:
    parsed = urllib.parse.urlsplit(value.strip())
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip("/")
    return urllib.parse.urlunsplit((scheme, netloc, path, parsed.query, ""))


def _strip_html(value: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", value, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\n{3,}", "\n\n", text)


def _placeholder_title(source: SourceInput) -> str:
    if source.doi:
        return f"Unresolved DOI: {source.doi}"
    if source.url:
        return f"Unresolved URL: {source.url}"
    return "Unresolved source"
