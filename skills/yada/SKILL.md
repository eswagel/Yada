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

1. Prefer the strongest identifier available: DOI first, then canonical publisher URL, then title.
2. Run `scripts/yada_cite.py cite` for user-facing citation text, or `resolve` when the caller needs structured metadata, CSL JSON, or BibTeX.
3. Return the tool output as the source of truth. Do not invent missing citation fields.
4. If the result is `unresolved`, say that Yada could not resolve the source and ask for a DOI, title, or alternate URL.
5. Preserve `citation_key`, DOI, or URL in drafts so later calls can refer to the same source.

## Commands

Use one input per call:

```powershell
python scripts/yada_cite.py cite --doi "10.1364/oe.442532"
python scripts/yada_cite.py cite --url "https://opg.optica.org/oe/fulltext.cfm?uri=oe-29-23-37525"
python scripts/yada_cite.py resolve --title "Analysis of complex multidimensional optical spectra by linear prediction"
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

## Zotero

This skill is web-metadata first. It does not require a local Zotero server or global `yada` install. If a project checkout with the full `yada` CLI is available and the user explicitly asks to use Zotero integration, prefer that project CLI; otherwise use the bundled script.

