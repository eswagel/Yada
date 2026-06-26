---
name: yada-zotero-setup
description: Set up or explain setup for Yada's optional Zotero translation-server backend. Use when Yada doctor reports needs_setup, when a user asks to enable more reliable Yada citation for webpages/documentation/software/non-DOI URLs, or when an agent must prepare Yada for bibliography tasks with web sources. Detect-only by default; install or start translation-server only after explicit user confirmation.
---

# Yada Zotero Setup

Use this skill when Yada needs Zotero translation-server for reliable webpage citation metadata.

Default behavior is detect-only:

```powershell
python ..\yada\scripts\yada_cite.py setup
```

On macOS/Linux:

```sh
python3 ../yada/scripts/yada_cite.py setup
```

The setup command does not install, download, or start anything.

## Full Setup

Only run setup commands after the user explicitly confirms they want a Zotero translation-server backend.

Preferred Docker command when Docker is available:

```powershell
docker run -d -p 1969:1969 --rm --name yada-zotero-translation-server zotero/translation-server
```

Alternative source setup when git and npm are available:

```powershell
git clone --recurse-submodules https://github.com/zotero/translation-server
cd translation-server
npm install
npm start
```

Then configure Yada:

```powershell
$env:YADA_TRANSLATION_SERVER_URL = "http://127.0.0.1:1969"
```

Or pass the URL per command:

```powershell
python ..\yada\scripts\yada_cite.py batch sources.json --translation-server-url "http://127.0.0.1:1969"
```

## Safety

Running Docker, cloning translation-server, or running `npm install` requires network and may download code. Ask for confirmation immediately before running those commands. Do not silently install or start translation-server during citation.

After setup, run:

```powershell
python ..\yada\scripts\yada_cite.py doctor
```

Continue the bibliography workflow only after doctor reports `ok`, or after the user explicitly accepts degraded non-Zotero web citation quality.
