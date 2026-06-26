from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .auto import AutoResolver
from .demo import DemoResolver
from .models import SourceInput
from .zotero import ZoteroLocalClient


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.demo:
        resolver = DemoResolver()
    elif args.local_only:
        resolver = ZoteroLocalClient(base_url=args.zotero_url, library=args.library)
    else:
        resolver = AutoResolver(
            zotero_url=args.zotero_url,
            library=args.library,
            launch_zotero=not args.no_launch_zotero,
            web_first=not args.zotero_first,
            use_zotero=not args.no_zotero,
        )

    if args.command in {"resolve", "cite"}:
        source = SourceInput(doi=args.doi, url=args.url, arxiv=args.arxiv, title=args.title, item_key=args.item)
        result = resolver.resolve(source, style=args.style, create_minimal=args.create_minimal)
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

    if args.command == "bib":
        result = resolver.bibliography(args.items, style=args.style)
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
        description="Resolve citation inputs through web metadata and optional Zotero integration.",
    )
    parser.add_argument("--demo", action="store_true", help="Use built-in fixtures instead of a Zotero library.")
    parser.add_argument("--local-only", action="store_true", help="Only use the Zotero local API.")
    parser.add_argument("--no-zotero", action="store_true", help="Do not use local Zotero after web metadata fails.")
    parser.add_argument("--zotero-first", action="store_true", help="Try local Zotero before public web metadata.")
    parser.add_argument("--no-launch-zotero", action="store_true", help="Do not try to launch Zotero automatically.")
    parser.add_argument("--zotero-url", default="http://127.0.0.1:23119/api", help="Zotero local API base URL.")
    parser.add_argument("--library", default="users/0", help="Zotero library path, for example users/0.")

    subparsers = parser.add_subparsers(dest="command", required=True)

    for name in ("resolve", "cite"):
        command = subparsers.add_parser(name, help=f"{name} a DOI, URL, arXiv ID, title, or Zotero item key.")
        add_source_args(command)
        command.add_argument("--style", default="apa", help="CSL style name, such as apa or chicago-note-bibliography.")
        command.add_argument(
            "--create-minimal",
            action="store_true",
            help="Create a low-confidence placeholder Zotero item if no match exists.",
        )

    bib = subparsers.add_parser("bib", help="Build a formatted bibliography from Zotero item keys.")
    bib.add_argument("--items", nargs="+", required=True, help="Zotero item keys or demo fixture IDs.")
    bib.add_argument("--style", default="apa", help="CSL style name.")

    check = subparsers.add_parser("check", help="Find structured citation placeholders in a draft.")
    check.add_argument("draft", help="Markdown or text file to scan.")

    return parser


def add_source_args(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--doi")
    group.add_argument("--url")
    group.add_argument("--arxiv")
    group.add_argument("--title")
    group.add_argument("--item", help="Existing Zotero item key.")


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


if __name__ == "__main__":
    raise SystemExit(main())
