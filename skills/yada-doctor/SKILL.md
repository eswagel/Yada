---
name: yada-doctor
description: Diagnose whether Yada's Zotero translation-server backend is available and whether bibliography tasks can reliably cite non-DOI webpages. Use when Yada reports needs_setup, when a user asks whether Yada/Zotero citation support is ready, or before citing bibliography/reference files with webpage, documentation, software, publisher landing-page, or other non-DOI URL sources.
license: MIT
metadata:
  compatibility: codex, claude-code, opencode
---

# Yada Doctor

Use this skill to check Yada's citation runtime before a bibliography workflow that includes non-DOI web sources.

Run from this skill directory:

```powershell
python ..\yada\scripts\yada_cite.py doctor
```

On macOS/Linux:

```sh
python3 ../yada/scripts/yada_cite.py doctor
```

## Interpretation

- `ok`: Zotero translation-server is reachable. Continue with Yada and pass `--translation-server-url http://127.0.0.1:1969` if `YADA_TRANSLATION_SERVER_URL` is not set.
- `needs_setup`: For bibliography/reference-file tasks with non-DOI webpage, documentation, software, or publisher landing-page URLs, stop before resolving the full bibliography. Tell the user direct Yada can still handle DOI/arXiv/direct repository metadata, but web-page citations are less reliable without Zotero. Route to `yada-zotero-setup`.

## Output Contract

Summarize:

- `status`
- checked translation-server URL and reachability
- detected local tools: Docker, git, npm
- `recommendation`
- `agent_action`

Do not install or start anything from this skill.
