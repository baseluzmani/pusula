"""
A folder of saved texts for the Tools tabs. No Dash here.

Each item is two files, named by its id:

    <id><ext>    the text (.txt for transcripts, .md for PDF text)
    <id>.json    details: title, words, tokens, saved_at and anything the
                 tool adds

Items are a short-lived cache: purge() deletes those older than a number of
days, by when the text file was written. Ids are checked against a pattern
before any path is built from them, so an id from a browser can never point
outside the folder.

Used by core.transcripts (YouTube) and core.pdftext (PDF to text).
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

TOKENS_PER_WORD = 1.33          # rough English average for Claude


def tokens(words: int | None) -> int:
    """Rough number of Claude tokens for this many English words."""
    return int(round((words or 0) * TOKENS_PER_WORD))


class Store:
    def __init__(self, folder: Callable[[], Path], id_pattern: str,
                 ext: str = ".txt"):
        self._folder = folder           # called each time: tests repoint it
        self._id = re.compile(id_pattern)
        self.ext = ext

    def folder(self, path: Path | None = None) -> Path:
        return Path(path) if path else self._folder()

    def valid(self, item_id) -> bool:
        return bool(self._id.fullmatch(str(item_id or "")))

    def _files(self, item_id, path) -> tuple[Path, Path]:
        if not self.valid(item_id):
            raise ValueError(f"not a valid id: {item_id}")
        base = self.folder(path)
        return base / f"{item_id}{self.ext}", base / f"{item_id}.json"

    def save(self, item_id: str, text: str, meta: dict | None = None,
             path: Path | None = None) -> dict:
        txt, js = self._files(item_id, path)
        txt.parent.mkdir(parents=True, exist_ok=True)
        words = len(text.split())
        meta = {**(meta or {}), "id": item_id, "words": words,
                "tokens": tokens(words),
                "saved_at": datetime.now().isoformat(timespec="seconds")}
        txt.write_text(text, encoding="utf-8")
        js.write_text(json.dumps(meta, ensure_ascii=False, indent=1),
                      encoding="utf-8")
        return meta

    def exists(self, item_id, path: Path | None = None) -> bool:
        try:
            return self._files(item_id, path)[0].exists()
        except ValueError:
            return False

    def load_text(self, item_id, path: Path | None = None) -> str | None:
        try:
            return self._files(item_id, path)[0].read_text(encoding="utf-8")
        except (OSError, ValueError):
            return None

    def details(self, item_id, path: Path | None = None) -> dict | None:
        """Saved details; rebuilt from the text alone if the .json is
        missing or broken."""
        try:
            txt, js = self._files(item_id, path)
        except ValueError:
            return None
        if not txt.exists():
            return None
        try:
            meta = json.loads(js.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            words = len(txt.read_text(encoding="utf-8").split())
            meta = {"words": words, "tokens": tokens(words)}
        if not meta.get("saved_at"):
            meta["saved_at"] = (meta.get("fetched_at") or datetime.fromtimestamp(
                txt.stat().st_mtime).isoformat(timespec="seconds"))
        meta.setdefault("title", None)
        meta["id"] = item_id
        return meta

    def saved(self, path: Path | None = None) -> list[dict]:
        """Every saved item, newest first."""
        base = self.folder(path)
        if not base.exists():
            return []
        rows = [self.details(p.stem, path)
                for p in base.glob(f"*{self.ext}") if self.valid(p.stem)]
        return sorted((r for r in rows if r),
                      key=lambda r: r.get("saved_at") or "", reverse=True)

    def delete(self, item_id, path: Path | None = None) -> bool:
        try:
            files = self._files(item_id, path)
        except ValueError:
            return False
        gone = False
        for f in files:
            if f.exists():
                f.unlink()
                gone = True
        return gone

    def purge(self, days: int, path: Path | None = None,
              now: float | None = None) -> list[str]:
        """Delete items older than ``days``. Returns the ids removed."""
        base = self.folder(path)
        if not base.exists():
            return []
        cutoff = (now or time.time()) - max(0, days) * 86400
        removed = []
        for p in base.glob(f"*{self.ext}"):
            if self.valid(p.stem) and p.stat().st_mtime < cutoff:
                self.delete(p.stem, path)
                removed.append(p.stem)
        return removed


def keep_days(key: str, default: int, description: str) -> int:
    """A Data -> Config day count, registered on first use; the default if
    the database cannot be read."""
    try:
        from core.repo import settings
        settings.ensure(key, default, "int", description)
        return int(settings.get(key, default))
    except Exception:
        return default
