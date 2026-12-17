"""
YouTube transcripts for Tools -> YouTube transcript. No Dash here.

Each video is saved as two files in config.TRANSCRIPTS_DIR
(~/data/transcripts, outside the repo so nothing here is ever committed),
through core.textstore:

    <video_id>.txt    the spoken text as one block, no timestamps
    <video_id>.json   title, link, language, words, when it was saved

Transcripts are a short-lived cache: purge() deletes the ones older than
TRANSCRIPT_KEEP_DAYS (Data -> Config, default 7). The Tools page and the
script both call it, so nothing needs a cron line.

The fetch itself uses youtube-transcript-api, imported only inside fetch()
so the page still opens if that package is missing from the venv.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from core import config, textstore
from core.textstore import Store, tokens  # noqa: F401  (tokens: re-exported)

KEEP_DAYS_KEY = "TRANSCRIPT_KEEP_DAYS"
KEEP_DAYS = 7
DEFAULT_LANGUAGES = ("en", "tr")

_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_SPLIT = re.compile(r"[\s,]+")


# --- links -------------------------------------------------------------------

def video_id(link: str) -> str:
    """The 11-character video ID of a YouTube link, or of a bare ID.

    Handles watch?v=, youtu.be/, shorts/, live/, embed/, m. and music.
    links, with or without https://. ValueError when there is no ID."""
    s = str(link or "").strip()
    if _ID.match(s):
        return s
    if "://" not in s:
        s = "https://" + s
    u = urlparse(s)
    host = (u.hostname or "").lower()
    for prefix in ("www.", "m.", "music."):
        host = host.removeprefix(prefix)
    parts = [p for p in u.path.split("/") if p]
    vid = None
    if host == "youtu.be" and parts:
        vid = parts[0]
    elif host in ("youtube.com", "youtube-nocookie.com"):
        if not parts or parts[0] == "watch":
            vid = parse_qs(u.query).get("v", [None])[0]
        elif parts[0] in ("shorts", "live", "embed", "v") and len(parts) > 1:
            vid = parts[1]
    if vid and _ID.match(vid):
        return vid
    raise ValueError(f"not a YouTube video link: {link}")


def parse_links(text: str) -> tuple[list[str], list[str]]:
    """(video IDs in order without repeats, pieces that were not links) from
    pasted text: one link per line, or separated by spaces or commas."""
    ids, bad = [], []
    for piece in _SPLIT.split(str(text or "")):
        if not piece:
            continue
        try:
            vid = video_id(piece)
        except ValueError:
            bad.append(piece)
            continue
        if vid not in ids:
            ids.append(vid)
    return ids, bad


def watch_url(vid: str) -> str:
    return f"https://www.youtube.com/watch?v={vid}"


def languages(text: str | None) -> list[str]:
    """'en, tr' -> ['en', 'tr']; empty -> the defaults."""
    out = [p.lower() for p in _SPLIT.split(str(text or "")) if p]
    return out or list(DEFAULT_LANGUAGES)


# --- fetching ----------------------------------------------------------------

def fetch(vid: str, langs: list[str] | None = None) -> dict:
    """Download one transcript. Returns text plus language details. Raises
    the library's own errors; explain() turns them into one line."""
    from youtube_transcript_api import YouTubeTranscriptApi

    got = YouTubeTranscriptApi().fetch(vid, languages=langs or
                                       list(DEFAULT_LANGUAGES))
    text = " ".join(" ".join(s.text.split()) for s in got if s.text.strip())
    return {"text": text, "language": got.language_code,
            "auto": bool(got.is_generated)}


def title(vid: str) -> str | None:
    """The video's title from YouTube's oEmbed endpoint (no key needed).
    None when it cannot be had; a missing title is not worth failing for."""
    try:
        import requests
        r = requests.get("https://www.youtube.com/oembed",
                         params={"url": watch_url(vid), "format": "json"},
                         timeout=10)
        r.raise_for_status()
        return (r.json().get("title") or "").strip() or None
    except Exception:
        return None


_REASONS = {
    "TranscriptsDisabled": "captions are turned off for this video",
    "NoTranscriptFound": "no transcript in the languages asked for",
    "VideoUnavailable": "the video is unavailable (private or removed?)",
    "VideoUnplayable": "the video cannot be played here",
    "AgeRestricted": "the video is age-restricted",
    "InvalidVideoId": "not a valid video ID",
    "IpBlocked": "YouTube is blocking requests from this machine for now "
                 "- try again later",
    "RequestBlocked": "YouTube is blocking requests from this machine for "
                      "now - try again later",
    "PoTokenRequired": "YouTube wants a browser check for this video",
}


def explain(err: Exception) -> str:
    """One readable line for a fetch error (the library's own messages run
    to a dozen lines)."""
    for cls in type(err).__mro__:
        if cls.__name__ in _REASONS:
            return _REASONS[cls.__name__]
    first = str(err).strip().splitlines()[0] if str(err).strip() else ""
    return (first or type(err).__name__)[:200]


def fetch_and_save(vid: str, langs: list[str] | None = None,
                   path: Path | None = None) -> dict:
    """Fetch, add the title, save. Returns the saved details."""
    got = fetch(vid, langs)
    meta = {"id": vid, "title": title(vid), "url": watch_url(vid),
            "language": got["language"], "auto": got["auto"]}
    return save(vid, got["text"], meta, path)


# --- the saved files ---------------------------------------------------------
# A core.textstore.Store over TRANSCRIPTS_DIR. The path argument on each
# function is for tests; the app always uses the configured folder.

STORE = Store(lambda: config.TRANSCRIPTS_DIR, r"[A-Za-z0-9_-]{11}", ".txt")


def folder(path: Path | None = None) -> Path:
    return STORE.folder(path)


def save(vid: str, text: str, meta: dict | None = None,
         path: Path | None = None) -> dict:
    meta = {**(meta or {})}
    meta.setdefault("url", watch_url(vid) if STORE.valid(vid) else None)
    return STORE.save(vid, text, meta, path)


def exists(vid: str, path: Path | None = None) -> bool:
    return STORE.exists(vid, path)


def load_text(vid: str, path: Path | None = None) -> str | None:
    return STORE.load_text(vid, path)


def details(vid: str, path: Path | None = None) -> dict | None:
    meta = STORE.details(vid, path)
    if meta is not None:
        meta.setdefault("url", watch_url(vid))
    return meta


def saved(path: Path | None = None) -> list[dict]:
    """Every saved transcript, newest first."""
    rows = STORE.saved(path)
    for r in rows:
        r.setdefault("url", watch_url(r["id"]))
    return rows


def delete(vid: str, path: Path | None = None) -> bool:
    return STORE.delete(vid, path)


def purge(days: int | None = None, path: Path | None = None,
          now: float | None = None) -> list[str]:
    """Delete transcripts older than ``days`` (by when they were saved).
    Returns the IDs removed."""
    return STORE.purge(keep_days() if days is None else days, path, now)


def keep_days() -> int:
    """TRANSCRIPT_KEEP_DAYS from Data -> Config, 7 if unset or unreadable."""
    return textstore.keep_days(KEEP_DAYS_KEY, KEEP_DAYS,
                               "Days a YouTube transcript is kept (Tools)")
