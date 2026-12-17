#!/usr/bin/env python3
"""
Turn PDFs into Markdown text for Claude (Tools -> PDF to text runs this).

From the page, the arguments are ids of uploads waiting in
~/data/pdf_text/incoming. From a terminal, give PDF files instead:

    cd ~/pusula
    .venv/bin/python scripts/pdf_to_text.py ~/Downloads/factsheet.pdf
    .venv/bin/python scripts/pdf_to_text.py a.pdf b.pdf --pages "1-3, 7"

The result is saved in ~/data/pdf_text and shows on the Tools tab. Results
older than PDF_TEXT_KEEP_DAYS (Data -> Config, default 7) are deleted at the
end of each run. The last line is "== finished ok", or "== finished failed"
if any PDF could not be converted (the others are still saved).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import pdftext as pt  # noqa: E402


def _resolve(arg: str) -> str:
    """An upload id as is; a PDF file is stashed first and its id used."""
    if pt.STORE.valid(arg) and pt.waiting(arg):
        return arg
    path = Path(arg).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"not a waiting upload or a file: {arg}")
    return pt.stash(path.name, path.read_bytes())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("items", nargs="+", help="upload ids or PDF files")
    ap.add_argument("--pages", default="", help='e.g. "1-3, 7"; empty = all')
    args = ap.parse_args(argv)

    done = 0
    for item in args.items:
        try:
            pid = _resolve(item)
            name = pt.waiting(pid)[1]
            print(f"{name}: converting...", flush=True)
            meta = pt.convert_and_save(
                pid, args.pages,
                progress=lambda n, of: print(f"  page {n} of {of}",
                                             flush=True))
        except Exception as err:      # one bad file must not stop the rest
            print(f"{item}: failed - {err}", flush=True)
            continue
        done += 1
        note = " - looks like a scan, little text found" \
            if meta.get("scanned") else ""
        print(f"{meta['title']}: saved pages {meta['pages']} of "
              f"{meta['pages_total']}, {meta['tables']} table(s), "
              f"{meta['words']:,} words (~{meta['tokens']:,} tokens){note}",
              flush=True)

    days = pt.keep_days()
    removed = pt.purge(days)
    if removed:
        print(f"deleted {len(removed)} result(s) older than {days} days")

    ok = done == len(args.items)
    print(f"== finished {'ok' if ok else 'failed'}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
