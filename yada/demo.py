from __future__ import annotations

from .models import ResolvedItem, SourceInput, resolved_response, unresolved_response


_FIXTURES: list[ResolvedItem] = [
    ResolvedItem(
        zotero_item_id="DEMO-DOI-ASHKIN-1970",
        citation_key="ashkinAccelerationTrappingParticles1970",
        title="Acceleration and Trapping of Particles by Radiation Pressure",
        authors=["Arthur Ashkin"],
        year="1970",
        doi="10.1103/physrevlett.24.156",
        url="https://doi.org/10.1103/physrevlett.24.156",
        csl_json={
            "id": "DEMO-DOI-ASHKIN-1970",
            "type": "article-journal",
            "title": "Acceleration and Trapping of Particles by Radiation Pressure",
            "author": [{"family": "Ashkin", "given": "Arthur"}],
            "issued": {"date-parts": [[1970]]},
            "DOI": "10.1103/physrevlett.24.156",
        },
        bibtex=(
            "@article{ashkinAccelerationTrappingParticles1970,\n"
            "  title = {Acceleration and Trapping of Particles by Radiation Pressure},\n"
            "  author = {Ashkin, Arthur},\n"
            "  year = {1970},\n"
            "  journal = {Physical Review Letters},\n"
            "  doi = {10.1103/physrevlett.24.156}\n"
            "}"
        ),
        formatted_citation="(Ashkin, 1970)",
        formatted_bibliography_entry=(
            "Ashkin, A. (1970). Acceleration and trapping of particles by radiation pressure. "
            "Physical Review Letters."
        ),
    ),
    ResolvedItem(
        zotero_item_id="DEMO-URL-ZOTERO-QUICKSTART",
        citation_key="zoteroQuickStartGuide",
        title="Zotero Quick Start Guide",
        authors=["Corporation for Digital Scholarship"],
        year="2026",
        url="https://www.zotero.org/support/quick_start_guide",
        csl_json={
            "id": "DEMO-URL-ZOTERO-QUICKSTART",
            "type": "webpage",
            "title": "Zotero Quick Start Guide",
            "author": [{"literal": "Corporation for Digital Scholarship"}],
            "issued": {"date-parts": [[2026]]},
            "URL": "https://www.zotero.org/support/quick_start_guide",
        },
        bibtex=(
            "@misc{zoteroQuickStartGuide,\n"
            "  title = {Zotero Quick Start Guide},\n"
            "  author = {{Corporation for Digital Scholarship}},\n"
            "  year = {2026},\n"
            "  url = {https://www.zotero.org/support/quick_start_guide}\n"
            "}"
        ),
        formatted_citation="(Corporation for Digital Scholarship, 2026)",
        formatted_bibliography_entry=(
            "Corporation for Digital Scholarship. (2026). Zotero Quick Start Guide."
        ),
    ),
]


class DemoResolver:
    mode = "demo"

    def resolve(self, source: SourceInput, *, style: str = "apa", create_minimal: bool = False) -> dict:
        del create_minimal
        query = source.primary_query().lower()
        for item in _FIXTURES:
            identifiers = {item.zotero_item_id.lower()}
            if item.doi:
                identifiers.add(item.doi.lower())
            if item.url:
                identifiers.add(item.url.lower())
            if item.citation_key:
                identifiers.add(item.citation_key.lower())
            if query in identifiers:
                return resolved_response(source, item, mode=self.mode, style=style)

        return unresolved_response(
            source,
            mode=self.mode,
            message=(
                "No demo fixture matched this source. Try "
                "'10.1103/physrevlett.24.156' or "
                "'https://www.zotero.org/support/quick_start_guide'."
            ),
        )

    def bibliography(self, item_keys: list[str], *, style: str = "apa") -> dict:
        entries: list[str] = []
        missing: list[str] = []
        for key in item_keys:
            source = SourceInput(item_key=key)
            result = self.resolve(source, style=style)
            if result["status"] == "resolved" and result.get("formatted_bibliography_entry"):
                entries.append(result["formatted_bibliography_entry"])
            else:
                missing.append(key)
        return {
            "status": "resolved" if not missing else "unresolved",
            "mode": self.mode,
            "style": style,
            "items": item_keys,
            "bibliography": "\n\n".join(entries),
            "missing": missing,
        }

