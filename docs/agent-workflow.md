# Agent Workflow

Agents should call Yada instead of formatting citations themselves.

## Skill Install

The bundled skills are plain `SKILL.md` directories intended to work with Codex, Claude Code, and OpenCode. Install by linking them so updates to this checkout are picked up without copying files.

Windows PowerShell:

```powershell
.\scripts\install-agent-skills.ps1
```

macOS/Linux:

```sh
sh ./scripts/install-agent-skills.sh
```

Install one target at a time:

```powershell
.\scripts\install-agent-skills.ps1 -Target codex
.\scripts\install-agent-skills.ps1 -Target claude
.\scripts\install-agent-skills.ps1 -Target opencode
```

```sh
sh ./scripts/install-agent-skills.sh codex
sh ./scripts/install-agent-skills.sh claude
sh ./scripts/install-agent-skills.sh opencode
```

Default global target directories:

- Codex: `~/.codex/skills`
- Claude Code: `~/.claude/skills`
- OpenCode: `$XDG_CONFIG_HOME/opencode/skills` or `~/.config/opencode/skills`

For repo-local testing instead of global install, use `-ProjectLocal` in PowerShell or `PROJECT_LOCAL=1` with the shell script. Use `-Force` or `FORCE=1` only to replace an existing linked skill.

## Preferred Flow

1. For bibliography/reference-file tasks or tasks with webpage/documentation/software URLs, run `yada doctor` before resolving sources.
2. If `doctor` returns `needs_setup` and the task includes non-DOI webpage/documentation/software URLs, stop before resolving the full bibliography and route to Yada Zotero setup.
3. Turn user notes, draft references, or source lists into structured JSON/JSONL before running Yada.
4. Pass all reliable evidence available: DOI, arXiv ID, canonical URL, exact title, authors, year, venue, and source-type hint can be combined in one call.
5. Use `yada batch` or `yada bibliography` for multiple sources; inspect each item independently.
6. Treat `warnings` and `warning_details` as actionable, especially warnings that Zotero is not configured or that a URL points to a file/download rather than a canonical landing page.
7. Treat `status: resolved` as usable citation data only after checking provider, title, year, and warnings.
8. If a URL alone is unresolved, retry with exact title, DOI, arXiv ID, authors, year, venue, or other identifiers already present in the draft or source page.
9. Inspect `metadata_merge`, `metadata_merge.field_records`, `metadata_merge.mismatches`, `mismatched_supplied_fields`, `supplied_fields_used`, and `supplied_fields_unused` on resolved results.
10. If Yada resolves entirely from caller-provided fields, `metadata_provider` is `Supplied metadata`; verify those fields came from the source or draft.
11. Treat `status: unresolved` after evidence-combining as a stop condition for that item. Do not invent missing fields.
12. Preserve `citation_key`, DOI, arXiv ID, or URL in drafts so future calls refer to the same source.

## Bibliography Summary Fields

For bibliography compact stdout, lead with:

- artifact paths
- `source_count`
- `entries_written`
- `unresolved_count`
- `resolution_status_counts`
- `agent_summary.unresolved_keys`
- `agent_summary.high_risk_warning_keys`
- `agent_summary.bibtex_quality_keys`
- `agent_summary.attention_keys`
- `agent_summary.review_reasons_by_key`

Do not treat compact stdout as a diagnostic report; inspect the full report or optional agent report only when those counts/keys need explanation. High-risk means high-severity warnings, not every unresolved or quality-review item.

The optional agent report is a concise JSON object with artifact paths, counts, unresolved keys, review-needed keys, terse review reasons by key, high-risk warning keys, warnings by key, warning details by key, status counts, quality-aware resolution status counts, resolution-quality counts, and BibTeX quality findings. It intentionally omits the full `results` payload.

## Response Shape

Example resolved item:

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
