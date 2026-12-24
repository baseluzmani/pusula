"""
Companies: a saved web page as a PDF, made by the Chrome or Chromium on the
MiniPC. No Dash. Used when a PDF is asked for; it is not kept with the reports
(files older than a day are removed the next time one is made).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from core import company_files as files

BROWSERS = ("google-chrome", "google-chrome-stable", "chromium",
            "chromium-browser")
TIMEOUT = 240
KEEP_SECONDS = 24 * 3600
NEEDS = ("Saving as PDF needs Google Chrome on the MiniPC. Until it is there, "
         "open the file and use your browser's Print, then Save as PDF.")


def _folder() -> Path:
    return Path(files.config.COMPANY_DIR) / "_pdf"


def browser() -> str | None:
    return next((p for p in map(shutil.which, BROWSERS) if p), None)


def path(doc_id: int) -> Path:
    return _folder() / f"{int(doc_id)}.pdf"


def make(doc: dict) -> Path:
    """Write the PDF and return its path. RuntimeError in plain words."""
    source, chrome = files.file_path(doc), browser()
    if source is None:
        raise RuntimeError("That file is no longer saved.")
    if chrome is None:
        raise RuntimeError(NEEDS)
    _folder().mkdir(parents=True, exist_ok=True)
    for old in _folder().glob("*.pdf"):
        if time.time() - old.stat().st_mtime > KEEP_SECONDS:
            old.unlink(missing_ok=True)
    out = path(doc["id"])
    out.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(prefix="pusula_pdf_") as tmp:
        page = Path(tmp) / "page.html"
        page.write_bytes(files.without_scripts(source.read_bytes()))
        # The page comes from outside: no other site can be reached from it.
        cmd = [chrome, "--headless", "--disable-gpu", "--no-first-run",
               "--no-pdf-header-footer", f"--user-data-dir={tmp}/profile",
               "--host-resolver-rules=MAP * ~NOTFOUND",
               f"--print-to-pdf={out}", page.as_uri()]
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            cmd.insert(1, "--no-sandbox")       # Chrome refuses root without it
        try:
            done = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=TIMEOUT)
        except subprocess.TimeoutExpired as err:
            raise RuntimeError("Chrome took too long on this file.") from err
    if not out.is_file() or out.stat().st_size < 1000:
        last = (done.stderr or "").strip().splitlines()[-1:] or ["no message"]
        raise RuntimeError(f"Chrome could not make the PDF: {last[0][:200]}")
    return out
