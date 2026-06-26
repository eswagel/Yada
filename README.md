# Yada Yada

Yada Yada is a small citation plumbing layer for AI agents. The point is to stop agents from hand-writing citations when standard metadata services and Zotero can resolve, store, and format the source correctly.

This prototype provides a `yada` CLI with an automatic resolver chain:

- `--demo`: fully offline fixtures, useful for testing agent workflows without touching a Zotero library.
- default mode: use public web metadata first, then optionally use local Zotero if web resolution fails.
- `--zotero-first`: try local Zotero before public web metadata.
- `--local-only`: search only a running Zotero local API at `http://127.0.0.1:23119/api`.

## Install for local development

```powershell
python -m pip install -e .
```

After installation, use `yada` directly:

```powershell
yada cite --url "https://opg.optica.org/oe/fulltext.cfm?uri=oe-29-23-37525"
```

For source-checkout usage before installing, the repository also includes local launchers.

Windows:

```powershell
.\yada.ps1 cite --url "https://opg.optica.org/oe/fulltext.cfm?uri=oe-29-23-37525"
.\yada.cmd cite --url "https://opg.optica.org/oe/fulltext.cfm?uri=oe-29-23-37525"
```

macOS/Linux:

```sh
./yada cite --url "https://opg.optica.org/oe/fulltext.cfm?uri=oe-29-23-37525"
```

No runtime dependencies are required beyond Python 3.10+ for the current prototype.

## Demo mode

```powershell
yada --demo resolve --doi "10.1103/physrevlett.24.156"
yada --demo cite --url "https://www.zotero.org/support/quick_start_guide" --style apa
yada --demo bib --items DEMO-DOI-ASHKIN-1970 DEMO-URL-ZOTERO-QUICKSTART --style apa
```

All commands return structured JSON. A successful `resolve` response includes stable item identity, metadata, CSL JSON, BibTeX, and a formatted bibliography entry.

## Codex skill

For agent use, install the bundled skill instead of relying on a global CLI:

```powershell
Copy-Item -Recurse -Force .\skills\yada "$env:USERPROFILE\.codex\skills\yada"
```

Then ask Codex to cite with `$yada` or `@Yada`. The skill includes a self-contained citation script, so an agent can resolve DOI/URL citations without a global `yada` command or local Zotero server.

## Automatic mode

Run:

```powershell
yada resolve --doi "10.1103/physrevlett.24.156" --style apa
yada resolve --url "https://opg.optica.org/oe/fulltext.cfm?uri=oe-29-23-37525" --style apa
yada bib --items ABCD1234 EFGH5678 --style chicago-note-bibliography
```

Yada Yada starts with public web metadata because most agent-discovered sources are online. DOI inputs and many publisher URLs are resolved through Crossref. Web responses include `metadata_provider` and a message saying whether the item is stored in Zotero.

If web metadata cannot resolve a source, Yada Yada can still use Zotero as an optional fallback. It searches the local library for an existing item by DOI, URL, item key, title, or arXiv ID. If the local API is unreachable, it tries to launch Zotero from `ZOTERO_PATH`, `PATH`, or common Windows install locations, then retries.

Use Zotero-first or Zotero-only mode when you want strict library behavior:

```powershell
yada --zotero-first resolve --url "https://www.zotero.org/support/quick_start_guide" --style apa
yada --local-only resolve --url "https://www.zotero.org/support/quick_start_guide" --style apa
```

If no local Zotero item is found, Yada Yada returns an explicit `unresolved` response rather than guessing. You can opt into a low-confidence placeholder item:

```powershell
yada resolve --doi "10.1103/physrevlett.24.156" --create-minimal
```

Use `--create-minimal` carefully. It creates a Zotero item with only the supplied DOI or URL and a placeholder title, so it is useful for preserving a handle but not for final bibliography quality.

## Draft placeholder check

Yada Yada can scan markdown or text drafts for structured citation placeholders:

```powershell
yada check draft.md
```

Placeholder form:

```text
[[cite:doi=10.1103/physrevlett.24.156]]
```

The current command only reports placeholders. Replacement is intentionally left for the next iteration once citation-handle conventions are settled.

## Agent contract

Agents should call Yada Yada instead of formatting citations themselves.

Preferred flow:

1. Pass the strongest identifier available: DOI, ISBN, PMID, arXiv ID, canonical URL, or Zotero item key.
2. Treat `status: resolved` as usable citation data.
3. Treat `status: ambiguous` as a required user or caller choice.
4. Treat `status: unresolved` as a stop condition. Do not invent missing fields.
5. Preserve `zotero_item_id` or `citation_key` in drafts so future calls refer to the same source.

Example response shape:

```json
{
  "status": "resolved",
  "mode": "auto",
  "style": "apa",
  "created": false,
  "resolved_by": "web-metadata",
  "metadata_provider": "Crossref",
  "input": {
    "doi": "10.1103/physrevlett.24.156"
  },
  "zotero_item_id": null,
  "citation_key": "AshkinAcceleration1970",
  "title": "Acceleration and Trapping of Particles by Radiation Pressure",
  "authors": ["Arthur Ashkin"],
  "year": "1970",
  "doi": "10.1103/physrevlett.24.156",
  "url": "https://doi.org/10.1103/physrevlett.24.156",
  "csl_json": {},
  "bibtex": "...",
  "formatted_citation": null,
  "formatted_bibliography_entry": "..."
}
```

## Current limitations

- The local adapter does not yet drive Zotero's browser translators to import metadata from arbitrary URLs.
- Inline citation formatting is not implemented for local mode; formatted bibliography entries are delegated to Zotero.
- Web fallback currently focuses on DOI/Crossref metadata. arXiv, ISBN, and PMID are accepted at the interface level but not yet deeply resolved.
- Duplicate detection is conservative and limited to exact DOI, URL, or title matches returned by Zotero search.
