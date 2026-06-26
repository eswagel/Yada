# Yada Yada

Yada Yada is a small citation plumbing layer for AI agents. The point is to stop agents from hand-writing citations when public metadata services can resolve and format source details.

The current prototype provides:

- a `yada` CLI for DOI, URL, arXiv ID, and title inputs
- a bundled Codex skill for agent use via `$yada` or `@Yada`
- structured JSON output with formatted citations, bibliography entries, CSL JSON, and BibTeX
- conservative `unresolved` results when metadata cannot be matched confidently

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

## Codex skill

For agent use, install the bundled skill instead of relying on a global CLI:

```powershell
New-Item -ItemType Junction -Path "$env:USERPROFILE\.codex\skills\yada" -Target "$PWD\skills\yada"
```

Then ask Codex to cite with `$yada` or `@Yada`. The skill includes a self-contained citation script, so an agent can resolve DOI/URL citations without a global `yada` command.

## Commands

```powershell
yada resolve --doi "10.1364/oe.442532"
yada cite --url "https://opg.optica.org/oe/fulltext.cfm?uri=oe-29-23-37525"
yada cite --arxiv "2107.10724"
yada resolve --title "Analysis of complex multidimensional optical spectra by linear prediction"
yada cite --doi "10.1364/oe.442532" --bibtex-only --key swagel2021linear
```

Useful flags:

- `--bibtex-only`: print only the BibTeX entry.
- `--key`: override the generated citation key.
- `--no-cache`: skip metadata cache reads and writes.
- `--cache-dir`: choose a specific metadata cache directory.

The default cache lives outside the working repository:

- Windows: `%LOCALAPPDATA%\YadaYada\cache`
- macOS/Linux: `$XDG_CACHE_HOME/yada-yada` or `~/.cache/yada-yada`

## Demo mode

```powershell
yada --demo resolve --doi "10.1103/physrevlett.24.156"
```

Demo mode uses offline fixtures. Live citation work should use normal mode.

## Draft placeholder check

Yada Yada can scan markdown or text drafts for structured citation placeholders:

```powershell
yada check draft.md
```

Placeholder form:

```text
[[cite:doi=10.1103/physrevlett.24.156]]
```

The current command only reports placeholders. Replacement is intentionally left for a later iteration.

## Agent contract

Agents should call Yada Yada instead of formatting citations themselves.

Preferred flow:

1. Pass the strongest identifier available: DOI, arXiv ID, canonical URL, or exact title.
2. Treat `status: resolved` as usable citation data.
3. Treat `status: unresolved` as a stop condition. Do not invent missing fields.
4. Preserve `citation_key`, DOI, arXiv ID, or URL in drafts so future calls refer to the same source.

Example response shape:

```json
{
  "status": "resolved",
  "mode": "web-metadata",
  "style": "apa",
  "metadata_provider": "Crossref",
  "input": {
    "doi": "10.1364/oe.442532"
  },
  "citation_key": "SwagelAnalysis2021",
  "title": "Analysis of complex multidimensional optical spectra by linear prediction",
  "authors": ["E. Swagel", "J. Paul"],
  "year": "2021",
  "doi": "10.1364/oe.442532",
  "url": "https://doi.org/10.1364/oe.442532",
  "csl_json": {},
  "bibtex": "...",
  "formatted_citation": "(Swagel et al., 2021)",
  "formatted_bibliography_entry": "..."
}
```

## Current limitations

- Crossref is the main DOI/publisher metadata source.
- arXiv is handled directly, but other preprint repositories are still being added.
- Title lookup is intentionally conservative and may return `unresolved` rather than a weak match.
- Bibliography replacement inside drafts is not implemented yet.
