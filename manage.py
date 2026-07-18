#!/usr/bin/env python3
"""Mawid CLI.

Usage:
    manage.py sync <file.md>     sync one Business File
    manage.py sync --all         sync every businesses/*.md file
"""
import sys
from pathlib import Path

from mawid import db
from mawid.compiler import sync_file
from mawid.parser import ParseError
from mawid.validator import ValidationError

BUSINESSES_DIR = Path(__file__).parent / "businesses"


def cmd_sync(target: str) -> int:
    files = sorted(BUSINESSES_DIR.glob("*.md")) if target == "--all" else [Path(target)]
    if not files:
        print(f"no business files found in {BUSINESSES_DIR}")
        return 1

    ok = True
    for f in files:
        conn = db.get_conn()
        try:
            report = sync_file(f, conn)
            print("\n".join(report.lines()))
        except (ValidationError, ParseError) as e:
            ok = False
            errors = e.errors if isinstance(e, ValidationError) else [str(e)]
            print(f"FAILED to sync '{f}' — database untouched, old data stays live:")
            for err in errors:
                print(f"  ✗ {err}")
        finally:
            conn.close()
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] != "sync":
        print(__doc__)
        return 2
    return cmd_sync(argv[1])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
