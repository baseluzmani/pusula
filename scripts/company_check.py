#!/usr/bin/env python3
"""
Companies -> Check for new: new SEC filings and earnings dates.

    cd ~/pusula
    .venv/bin/python scripts/company_check.py                 # all
    .venv/bin/python scripts/company_check.py --company shell

The page runs this in the background and shows its output. The last line is
"== finished ok", or "== finished failed" if any company could not be checked
(the others are still saved). The work is in importers/company_check.py.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.edgar import SecError  # noqa: E402
from importers import company_check  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--company", action="append", help="company id, e.g. shell")
    args = ap.parse_args(argv)
    try:
        got = company_check.run(args.company,
                                say=lambda line: print(line, flush=True))
        ok = not got["failed"]
    except SecError as err:
        print(err, flush=True)
        ok = False
    print(f"== finished {'ok' if ok else 'failed'}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
