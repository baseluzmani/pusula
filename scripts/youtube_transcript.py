#!/usr/bin/env python3
"""
Fetch YouTube transcripts into ~/data/transcripts/<video_id>.txt.

Tools -> YouTube transcript runs this in the background; it works the same
from a terminal:

    cd ~/pusula
    .venv/bin/python scripts/youtube_transcript.py "https://youtu.be/abc123def45"
    .venv/bin/python scripts/youtube_transcript.py URL1 URL2 --languages en,tr

Languages is the order to try: "en,tr" takes English if the video has it,
otherwise Turkish. Transcripts older than TRANSCRIPT_KEEP_DAYS (Data ->
Config, default 7) are deleted at the end of each run.

The last line is "== finished ok", or "== finished failed" if any link
could not be fetched (the others are still saved).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import transcripts as tr  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("links", nargs="+", help="YouTube links or video IDs")
    ap.add_argument("--languages", default=",".join(tr.DEFAULT_LANGUAGES),
                    help="order to try, e.g. en,tr")
    args = ap.parse_args(argv)

    ids, bad = tr.parse_links(" ".join(args.links))
    langs = tr.languages(args.languages)
    for piece in bad:
        print(f"skipped, not a YouTube link: {piece}")
    print(f"{len(ids)} video(s), languages {', '.join(langs)}", flush=True)

    saved = 0
    for vid in ids:
        print(f"{vid}: fetching...", flush=True)
        try:
            meta = tr.fetch_and_save(vid, langs)
        except Exception as err:          # one bad video must not stop the rest
            print(f"{vid}: failed - {tr.explain(err)}", flush=True)
            continue
        saved += 1
        kind = "auto captions" if meta.get("auto") else "captions"
        print(f"{vid}: saved {meta['words']:,} words "
              f"(~{meta['tokens']:,} tokens, {meta.get('language')} {kind})"
              f" - {meta.get('title') or 'no title'}", flush=True)

    days = tr.keep_days()
    removed = tr.purge(days)
    if removed:
        print(f"deleted {len(removed)} transcript(s) older than {days} days")

    ok = bool(ids) and saved == len(ids) and not bad
    print(f"== finished {'ok' if ok else 'failed'}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
