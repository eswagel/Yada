from __future__ import annotations

import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parents[3]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    try:
        from yada.cli import main as yada_main
    except ImportError as exc:
        raise SystemExit(
            "Could not import the Yada package. Use the linked repository skill, "
            "or install Yada with `python -m pip install -e <repo>`."
        ) from exc
    return yada_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
