#!/usr/bin/env python3
"""
Companies -> Documents -> PDF: one saved web page as a PDF.

    cd ~/pusula
    .venv/bin/python scripts/company_pdf.py 12       # the document's id

The page runs this in the background and then downloads the result. The last
line is "== finished ok" or "== finished failed".
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import company_pdf  # noqa: E402
from core.repo import companies as repo  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("document", type=int)
    args = ap.parse_args(argv)
    ok = False
    try:
        doc = repo.document(args.document)
        if doc is None:
            raise RuntimeError("That document is no longer saved.")
        made = company_pdf.make(doc)
        print(f"{made.stat().st_size / 1024 / 1024:.1f} MB", flush=True)
        ok = True
    except Exception as err:                          # noqa: BLE001
        print(err, flush=True)
    print(f"== finished {'ok' if ok else 'failed'}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
