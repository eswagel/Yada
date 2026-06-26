---
name: yada
description: Resolve and format citations for URLs, DOIs, publisher article links, and citation placeholders using Yada. Use when a user says "cite using Yada", "cite with @Yada", asks for citations without hand-writing metadata, provides a DOI/URL/arXiv-like source to cite, wants CSL JSON/BibTeX/bibliography output, or needs an agent to delegate citation metadata lookup instead of inventing citation fields.
---

# Yada

Use Yada whenever citation metadata should be resolved by tooling instead of freehand formatting.

## Quick Start

Run the bundled script from this skill directory:

```powershell
python scripts/yada_cite.py cite --url "https://opg.optica.org/oe/fulltext.cfm?uri=oe-29-23-37525"
python scripts/yada_cite.py resolve --doi "10.1364/oe.442532"
```

On macOS/Linux, the same script works with `python3`.

## Workflow

1. Pass all reliable evidence available. DOI, arXiv ID, canonical URL, exact title, authors, year, and venue can be combined in one call.
2. Run `scripts/yada_cite.py cite` for user-facing citation text, `resolve` when the caller needs structured metadata, CSL JSON, or BibTeX, or `batch` when there are multiple sources.
3. Return the tool output as the source of truth. Do not invent missing citation fields.
4. For batch output, inspect each item in `results` independently; an unresolved item does not make the whole batch fail.
5. If a URL alone returns `unresolved`, retry with exact title, DOI, arXiv ID, authors, year, venue, or other identifiers already present in the draft or source page.
6. If Yada resolves from caller-provided fields, `metadata_provider` is `Supplied metadata`; verify those fields came from the source or draft.
7. If the result is still `unresolved`, say that Yada could not resolve the source and ask for a DOI, title, or alternate URL.
8. Preserve `citation_key`, DOI, or URL in drafts so later calls can refer to the same source.

## Commands

Use one or more evidence fields per call:

```powershell
python scripts/yada_cite.py cite --doi "10.1364/oe.442532"
python scripts/yada_cite.py cite --url "https://opg.optica.org/oe/fulltext.cfm?uri=oe-29-23-37525"
python scripts/yada_cite.py resolve --url "https://example.org/paper.pdf" --title "Exact paper title from the draft" --author "First Author" --year 2002
python scripts/yada_cite.py cite --url "https://openreview.net/forum?id=..."
python scripts/yada_cite.py cite --url "https://example.org/page" --translation-server-url "http://127.0.0.1:1969"
python scripts/yada_cite.py resolve --title "Analysis of complex multidimensional optical spectra by linear prediction"
python scripts/yada_cite.py batch sources.json
python scripts/yada_cite.py doctor
```

Batch input may be a JSON array, an object with `items` or `entries`, or JSONL. Each entry supports `doi`, `url`, `arxiv`, `title`, optional supplied metadata fields `author`/`authors`, `year`, `container`, and optional `key`:

```json
{"items":[{"key":"swagel2021linear","doi":"10.1364/oe.442532","title":"Analysis of complex multidimensional optical spectra by linear prediction","authors":["E. Swagel","J. Paul"],"year":"2021","container":"Optics Express"}]}
```

The script returns JSON. For `cite`, the main fields are:

- `formatted_citation`
- `formatted_bibliography_entry`
- `metadata_provider`
- `message`

For `resolve`, also use:

- `doi`
- `url`
- `citation_key`
- `csl_json`
- `bibtex`

## Runtime

This skill does not require a global `yada` install. Codex runs the bundled Python script as the skill resource; the user should not need to install or call the CLI manually.

Yada works without Zotero out of the box. Without Zotero, URL/page-style citations are less reliable, so tell the user when `warnings` report that Zotero translation-server is not configured.

To use Zotero, run `python scripts/yada_cite.py doctor` and follow its setup guidance. Do not silently install or download Zotero translation-server during citation. Once a server is running, pass `--translation-server-url "http://127.0.0.1:1969"` or set `YADA_TRANSLATION_SERVER_URL`.

Treat `ambiguous` from translation-server as a required choice, not a successful citation.
