from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class SourceInput:
    doi: str | None = None
    url: str | None = None
    arxiv: str | None = None
    title: str | None = None
    authors: tuple[str, ...] = ()
    year: str | None = None
    container: str | None = None
    source_type: str | None = None
    item_key: str | None = None

    def as_dict(self) -> dict[str, Any]:
        payload = {
            key: value
            for key, value in {
                "doi": self.doi,
                "url": self.url,
                "arxiv": self.arxiv,
                "title": self.title,
                "year": self.year,
                "container": self.container,
                "source_type": self.source_type,
                "item_key": self.item_key,
            }.items()
            if value
        }
        if self.authors:
            payload["authors"] = list(self.authors)
        return payload

    def primary_query(self) -> str:
        for value in (self.item_key, self.doi, self.arxiv, self.url, self.title):
            if value:
                return value
        raise ValueError("At least one source identifier is required.")


@dataclass
class ResolvedItem:
    zotero_item_id: str | None
    citation_key: str | None = None
    title: str | None = None
    authors: list[str] = field(default_factory=list)
    year: str | None = None
    doi: str | None = None
    url: str | None = None
    csl_json: dict[str, Any] | list[dict[str, Any]] | None = None
    bibtex: str | None = None
    formatted_citation: str | None = None
    formatted_bibliography_entry: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "zotero_item_id": self.zotero_item_id,
            "citation_key": self.citation_key,
            "title": self.title,
            "authors": self.authors,
            "year": self.year,
            "doi": self.doi,
            "url": self.url,
            "csl_json": self.csl_json,
            "bibtex": self.bibtex,
            "formatted_citation": self.formatted_citation,
            "formatted_bibliography_entry": self.formatted_bibliography_entry,
        }


def resolved_response(
    source: SourceInput,
    item: ResolvedItem,
    *,
    mode: str,
    style: str,
    created: bool = False,
) -> dict[str, Any]:
    payload = {
        "status": "resolved",
        "mode": mode,
        "style": style,
        "created": created,
        "input": source.as_dict(),
    }
    payload.update(item.as_dict())
    return payload


def ambiguous_response(
    source: SourceInput,
    candidates: list[ResolvedItem],
    *,
    mode: str,
    message: str,
) -> dict[str, Any]:
    return {
        "status": "ambiguous",
        "mode": mode,
        "input": source.as_dict(),
        "candidates": [
            {
                key: value
                for key, value in candidate.as_dict().items()
                if key in {"zotero_item_id", "citation_key", "title", "authors", "year", "doi", "url"}
            }
            for candidate in candidates
        ],
        "message": message,
    }


def unresolved_response(source: SourceInput, *, mode: str, message: str) -> dict[str, Any]:
    return {
        "status": "unresolved",
        "mode": mode,
        "input": source.as_dict(),
        "message": message,
    }
