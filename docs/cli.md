# CLI Reference

## Install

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
./bin/yada cite --url "https://opg.optica.org/oe/fulltext.cfm?uri=oe-29-23-37525"
```

No runtime dependencies are required beyond Python 3.10+ for the current alpha.

## Commands

```powershell
yada resolve --doi "10.1364/oe.442532"
yada cite --url "https://opg.optica.org/oe/fulltext.cfm?uri=oe-29-23-37525"
yada cite --arxiv "2107.10724"
yada resolve --title "Analysis of complex multidimensional optical spectra by linear prediction"
yada resolve --url "https://example.org/paper.pdf" --title "Exact paper title from the draft" --author "First Author" --year 2002
yada resolve --url "https://example.org/docs" --title "Library Documentation" --source-type documentation
yada cite --doi "10.1364/oe.442532" --bibtex-only --key swagel2021linear
yada batch sources.json
yada batch sources.json --output yada_results.json
yada batch sources.json --output yada_results.json --progress
yada bibliography sources.json --markdown-output REFERENCES_CLEANED.md --bibtex-output REFERENCES.bib --report-output REFERENCES_REPORT.json
yada bibliography sources.json --bibtex-output REFERENCES.bib
yada bibliography sources.json --bibtex-output REFERENCES.bib --agent-report-output REFERENCES_AGENT_REPORT.json
yada bibliography sources.json --markdown-output REFERENCES_CLEANED.md --bibtex-output REFERENCES.bib --report-output REFERENCES_REPORT.json --progress
yada doctor
yada setup
```

Useful flags:

- `--bibtex-only`: print only the BibTeX entry.
- `--key`: override the generated citation key.
- `--source-type`: optional citation type hint for `resolve`/`cite`.
- `--markdown-output`, `--bibtex-output`, `--report-output`: select bibliography artifacts to write. If any output path is specified, only the specified outputs are written.
- `--agent-report-output`: write a concise stable JSON report for automation without the full per-result payload.
- `--no-markdown`, `--no-bibtex`, `--no-report`: disable default bibliography artifacts when no explicit output path is supplied.
- `--no-cache`: skip metadata cache reads and writes.
- `--cache-dir`: choose a specific metadata cache directory.
- `--translation-server-url`: Zotero translation-server base URL, for example `http://127.0.0.1:1969`. Omit to use direct metadata only.
- `--progress`: for `batch` and `bibliography`, write concise per-item progress and final counts to stderr. Stdout remains JSON.

The default cache lives outside the working repository:

- Windows: `%LOCALAPPDATA%\Yada\cache`
- macOS/Linux: `$XDG_CACHE_HOME/yada` or `~/.cache/yada`

## Batch Citation Resolution

Use `yada batch` when an agent has several sources to resolve at once. The input can be a JSON array, an object with `items` or `entries`, or newline-delimited JSON (`.jsonl`). Each entry may include any combination of `doi`, `url`, `arxiv`, and `title`; optional supplied metadata fields `author`/`authors`, `year`, and `container`; optional `source_type`; plus an optional `key` to override the generated citation key for that item. Structured inputs also accept `type` as an alias for `source_type`.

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
      "url": "https://arxiv.org/abs/2107.10724",
      "title": "Reproducibility of COVID-19 pre-prints",
      "source_type": "preprint"
    },
    {
      "url": "https://example.org/library",
      "title": "Example Library",
      "source_type": "software"
    }
  ]
}
```

```powershell
yada --no-cache batch sources.json
yada batch sources.jsonl --style apa
yada batch sources.json --output yada_results.json --progress
```

The command returns one structured JSON response with `results`. Each result has its own `status`, so unresolved or invalid entries do not fail the entire batch.

Batch output includes stable `resolution_status_counts` for `resolved_public`, `resolved_partial`, `resolved_supplied`, `unresolved`, `invalid`, and `ambiguous`, plus compatibility `status_counts` and `resolution_quality_counts`. Use `resolution_status_counts` rather than top-level `status_counts.resolved` when judging bibliography quality.

## Bibliography Workflow

Use `yada bibliography` to build bibliography artifacts from a structured source list. The command reuses batch resolution and prints only a compact summary to stdout.

```powershell
yada bibliography sources.json --markdown-output REFERENCES_CLEANED.md --bibtex-output REFERENCES.bib --report-output REFERENCES_REPORT.json
yada bibliography sources.json --bibtex-output REFERENCES.bib
yada bibliography sources.json --bibtex-output REFERENCES.bib --agent-report-output REFERENCES_AGENT_REPORT.json
yada bibliography sources.json --no-report
yada bibliography sources.json --bibtex-output REFERENCES.bib --progress
```

Input must be JSON or JSONL. Entries use the same fields as `yada batch`, plus optional `section` and `summary` fields for cleaned markdown output.

With no output flags, default output paths are `INPUT_STEM_CLEANED.md`, `INPUT_STEM.bib`, and `INPUT_STEM_REPORT.json`. If any of `--markdown-output`, `--bibtex-output`, or `--report-output` is supplied, Yada writes only the explicitly requested outputs. `--agent-report-output` is an additional sidecar and does not change those selection rules.

The stdout summary reports artifact paths, compact counts, `resolution_status_counts`, a BibTeX quality status/count summary, and `agent_summary`. In `.bib`-only workflows with no markdown or full report output, Yada appends a `% Yada unresolved/review summary` comment block to the `.bib` so unresolved and review-needed keys are not lost.

## Demo Mode

```powershell
yada --demo resolve --doi "10.1103/physrevlett.24.156"
```

Demo mode uses offline fixtures. Live citation work should use normal mode.

## Draft Placeholder Check

Yada can scan markdown or text drafts for structured citation placeholders:

```powershell
yada check draft.md
```

Placeholder form:

```text
[[cite:doi=10.1103/physrevlett.24.156]]
```

The current command only reports placeholders. Replacement is intentionally left for a later iteration.
