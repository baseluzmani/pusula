#!/usr/bin/env python3
"""
Companies -> Documents -> Text: one saved document as text for Claude.

    cd ~/pusula
    .venv/bin/python scripts/company_text.py 12       # the document's id

A long annual report can take a minute, so the page runs this in the
background. The last line is "== finished ok" or "== finished failed".
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import companies as co  # noqa: E402
from core import company_text  # noqa: E402
from core.repo import companies as repo  # noqa: E402


def heading(doc: dict) -> str:
    company = repo.company(doc["company"])
    label = co.period_label(doc["period_end"], company["year_end_month"])
    return f"{company['name']} {label} - {doc['title']}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("document", type=int)
    args = ap.parse_args(argv)
    doc = repo.document(args.document)
    ok = False
    if doc is None:
        print("That document is no longer saved.", flush=True)
    else:
        print(f"{heading(doc)}: converting...", flush=True)
        try:
            text = company_text.build(
                doc, heading(doc),
                progress=lambda n, of: print(f"  page {n} of {of}",
                                             flush=True))
            print(f"{len(text.split()):,} words", flush=True)
            ok = True
        except Exception as err:                      # noqa: BLE001
            print(f"failed - {err}", flush=True)
    print(f"== finished {'ok' if ok else 'failed'}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
