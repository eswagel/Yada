from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .demo import DemoResolver
from .models import SourceInput
from .web import WebMetadataResolver


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.demo:
        resolver = DemoResolver()
    else:
        resolver = WebMetadataResolver(
            cache_dir=args.cache_dir,
            use_cache=not args.no_cache,
            translation_server_url=args.translation_server_url,
        )

    if args.command in {"resolve", "cite"}:
        source = SourceInput(doi=args.doi, url=args.url, arxiv=args.arxiv, title=args.title)
        result = resolver.resolve(source, style=args.style)
        if result["status"] == "resolved" and args.key:
            apply_key_override(result, args.key)
        if result["status"] == "resolved" and args.bibtex_only:
            sys.stdout.write((result.get("bibtex") or "") + "\n")
            return 0
        if args.command == "cite" and result["status"] == "resolved":
            result = {
                "status": "resolved",
                "mode": result["mode"],
                "style": result["style"],
                "resolved_by": result.get("resolved_by"),
                "metadata_provider": result.get("metadata_provider"),
                "input": result["input"],
                "formatted_citation": result.get("formatted_citation"),
                "formatted_bibliography_entry": result.get("formatted_bibliography_entry"),
                "message": result.get("message"),
            }
        print_json(result)
        return 0 if result["status"] == "resolved" else 2

    if args.command == "check":
        result = check_draft(Path(args.draft))
        print_json(result)
        return 0 if result["status"] == "ok" else 2

    parser.error("Unknown command")
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="yada",
        description="Resolve citation inputs through public web metadata.",
    )
    parser.add_argument("--demo", action="store_true", help="Use built-in fixtures instead of live metadata services.")
    parser.add_argument("--no-cache", action="store_true", help="Do not read or write Yada's metadata cache.")
    parser.add_argument("--cache-dir", help="Override the metadata cache directory.")
    parser.add_argument(
        "--translation-server-url",
        default=os.environ.get("YADA_TRANSLATION_SERVER_URL"),
        help="Optional Zotero translation-server base URL, for example http://127.0.0.1:1969.",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    for name in ("resolve", "cite"):
        command = subparsers.add_parser(name, help=f"{name} a DOI, URL, arXiv ID, or title.")
        add_source_args(command)
        command.add_argument("--style", default="apa", help="CSL style name, such as apa or chicago-note-bibliography.")
        command.add_argument("--bibtex-only", action="store_true", help="Print only the resolved BibTeX entry.")
        command.add_argument("--key", help="Override the generated citation key.")

    check = subparsers.add_parser("check", help="Find structured citation placeholders in a draft.")
    check.add_argument("draft", help="Markdown or text file to scan.")

    return parser


def add_source_args(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--doi")
    group.add_argument("--url")
    group.add_argument("--arxiv")
    group.add_argument("--title")


def check_draft(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    placeholders = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        start = 0
        while True:
            begin = line.find("[[cite:", start)
            if begin == -1:
                break
            end = line.find("]]", begin)
            if end == -1:
                placeholders.append({"line": line_number, "status": "malformed", "text": line[begin:]})
                break
            placeholders.append({"line": line_number, "status": "found", "text": line[begin : end + 2]})
            start = end + 2

    return {
        "status": "ok",
        "draft": str(path),
        "placeholder_count": len(placeholders),
        "placeholders": placeholders,
        "message": "Use placeholders like [[cite:doi=10.1103/physrevlett.24.156]].",
    }


def print_json(payload: dict) -> None:
    json.dump(payload, sys.stdout, indent=2, sort_keys=False)
    sys.stdout.write("\n")


def apply_key_override(result: dict, key: str) -> None:
    old_key = result.get("citation_key")
    result["citation_key"] = key
    if isinstance(result.get("csl_json"), dict):
        result["csl_json"]["id"] = key
    if old_key and result.get("bibtex"):
        result["bibtex"] = result["bibtex"].replace(f"{{{old_key},", f"{{{key},", 1)


if __name__ == "__main__":
    raise SystemExit(main())
