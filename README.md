# Yada

Yada is a small citation plumbing layer for AI agents. It helps agents resolve citation metadata from public sources instead of hand-writing BibTeX, CSL JSON, or bibliography entries.

The current alpha provides:

- a `yada` CLI for DOI, URL, arXiv ID, title, batch, and bibliography workflows
- bundled agent skills for Codex, Claude Code, and OpenCode
- structured JSON output with formatted citations, CSL JSON, BibTeX, warnings, and review summaries
- conservative `unresolved` results when metadata cannot be matched confidently

## Quick Start

Install for local development:

```powershell
python -m pip install -e .
```

Resolve a source:

```powershell
yada cite --url "https://opg.optica.org/oe/fulltext.cfm?uri=oe-29-23-37525"
yada cite --doi "10.1364/oe.442532" --bibtex-only --key swagel2021linear
```

Build a `.bib` file from structured sources:

```powershell
yada bibliography sources.json --bibtex-output REFERENCES.bib --progress
```

## Agent Skills

For agent use, install the bundled skills by linking them into your agent's skills directory:

```powershell
.\scripts\install-agent-skills.ps1
```

```sh
sh ./scripts/install-agent-skills.sh
```

Install one target at a time with `codex`, `claude`, or `opencode`:

```powershell
.\scripts\install-agent-skills.ps1 -Target claude
```

Then ask the agent to cite with Yada, `$yada`, or `@Yada`. The skill runs the bundled citation script, so a global `yada` CLI install is not required for agent use.

## Bibliography Input

Yada expects agents to turn notes or drafts into structured JSON/JSONL before resolving citations:

```json
{
  "items": [
    {
      "key": "swagel2021linear",
      "doi": "10.1364/oe.442532",
      "title": "Analysis of complex multidimensional optical spectra by linear prediction",
      "authors": ["E. Swagel", "J. Paul"],
      "year": "2021",
      "container": "Optics Express"
    },
    {
      "key": "exampleLibrary",
      "url": "https://example.org/library",
      "title": "Example Library",
      "source_type": "software"
    }
  ]
}
```

## Zotero Support

Yada works without Zotero for DOI, arXiv, PMLR, OpenReview, bioRxiv/medRxiv, direct web metadata, and supplied metadata. For reliable webpage/documentation/software citation, Yada can optionally use Zotero translation-server.

```powershell
yada doctor
yada setup
```

Setup is explicit. Yada does not silently download or start Zotero translation-server during citation.

## Documentation

- [CLI reference](docs/cli.md)
- [Agent workflow](docs/agent-workflow.md)
- [Zotero setup and safety](docs/zotero.md)
- [Source types and venue support](docs/source-types.md)

## Status

Yada is alpha software. APIs and output fields may change while the workflow is tested across real bibliography tasks.

Current limitations:

- Crossref is the main DOI/publisher metadata source.
- Title lookup is intentionally conservative and may return `unresolved` rather than a weak match.
- Bibliography replacement inside drafts is not implemented yet.
