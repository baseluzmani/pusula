"""
PDF to text for Tools -> PDF to text: a PDF as Markdown to paste into
Claude. No Dash here.

What the conversion does
------------------------
- Text in reading order down each page, with a ``--- page N ---`` marker
  before each page so a question can point at a page.
- Tables (pdfplumber's table finder) as Markdown tables, in place, with
  their text left out of the running text so nothing appears twice.
  Factsheets are mostly tables, and a table read as one line per row loses
  which number belongs to which column.
- Lines repeated at the top or bottom of most pages (headers, footers,
  "Page 3 of 12") are dropped.
- An optional page range ("1-3, 7").
- A PDF with almost no text is a scan: it is reported as such (no OCR - too
  heavy for the MiniPC).

Storage
-------
Uploads wait in PDF_TEXT_DIR/incoming as <id>.pdf (+ .json with the file
name) until scripts/pdf_to_text.py converts them; the PDF is then deleted.
Results are kept through core.textstore as <id>.md + <id>.json and purged
after PDF_TEXT_KEEP_DAYS (Data -> Config, default 7). The id is the first 12
hex characters of the file's SHA-1, so the same file uploaded twice is one
item.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from core import config, textstore
from core.textstore import Store

KEEP_DAYS_KEY = "PDF_TEXT_KEEP_DAYS"
KEEP_DAYS = 7
MAX_MB = 50                       # upload limit
SCANNED_CHARS_PER_PAGE = 25       # below this on average: treat as a scan
EDGE_LINES = 2                    # lines checked at the top / bottom of a page

STORE = Store(lambda: config.PDF_TEXT_DIR, r"[0-9a-f]{12}", ".md")


def folder(path: Path | None = None) -> Path:
    return STORE.folder(path)


def incoming(path: Path | None = None) -> Path:
    return folder(path) / "incoming"


def keep_days() -> int:
    return textstore.keep_days(KEEP_DAYS_KEY, KEEP_DAYS,
                               "Days a PDF's text is kept (Tools)")


def purge(days: int | None = None, path: Path | None = None) -> list[str]:
    """Old results, and uploads that were never converted."""
    days = keep_days() if days is None else days
    removed = STORE.purge(days, path)
    inc = incoming(path)
    if inc.exists():
        import time
        cutoff = time.time() - max(1, days) * 86400
        for f in inc.iterdir():
            if f.is_file() and f.stat().st_mtime < cutoff:
                f.unlink()
    return removed


# --- uploads -----------------------------------------------------------------

def pdf_id(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()[:12]


def stash(filename: str, data: bytes, path: Path | None = None) -> str:
    """Keep an uploaded PDF until it is converted. Returns its id.
    ValueError if it is not a PDF or is too big."""
    if not data.startswith(b"%PDF"):
        raise ValueError(f"{filename} is not a PDF")
    if len(data) > MAX_MB * 1024 * 1024:
        raise ValueError(f"{filename} is over {MAX_MB} MB")
    pid = pdf_id(data)
    inc = incoming(path)
    inc.mkdir(parents=True, exist_ok=True)
    (inc / f"{pid}.pdf").write_bytes(data)
    (inc / f"{pid}.json").write_text(json.dumps({"name": filename}),
                                     encoding="utf-8")
    return pid


def waiting(pid: str, path: Path | None = None) -> tuple[Path, str] | None:
    """(pdf path, original file name) of an upload waiting to convert."""
    if not STORE.valid(pid):
        return None
    pdf = incoming(path) / f"{pid}.pdf"
    if not pdf.exists():
        return None
    try:
        name = json.loads((incoming(path) / f"{pid}.json")
                          .read_text(encoding="utf-8"))["name"]
    except (OSError, ValueError, KeyError):
        name = f"{pid}.pdf"
    return pdf, name


def discard(pid: str, path: Path | None = None) -> None:
    if STORE.valid(pid):
        for ext in (".pdf", ".json"):
            f = incoming(path) / f"{pid}{ext}"
            if f.exists():
                f.unlink()


# --- page ranges -------------------------------------------------------------

_PAGES = re.compile(r"\s*\d+(-\d*)?(\s*[,\s]\s*\d+(-\d*)?)*\s*,?\s*")


def check_pages(spec: str | None) -> None:
    """ValueError unless ``spec`` is empty or looks like '1-3, 7' / '5-'."""
    if str(spec or "").strip() and not _PAGES.fullmatch(str(spec)):
        raise ValueError(f"not a page range: {spec} (e.g. 1-3, 7)")


def parse_pages(spec: str | None, total: int) -> list[int]:
    """'1-3, 7' -> [1, 2, 3, 7] (1-based, within the document). Empty means
    every page. ValueError for anything else, or a range with no pages."""
    text = str(spec or "").strip()
    if not text:
        return list(range(1, total + 1))
    pages: list[int] = []
    for part in re.split(r"[,\s]+", text):
        if not part:
            continue
        m = re.fullmatch(r"(\d+)(?:-(\d*))?", part)
        if not m:
            raise ValueError(f"not a page or range: {part}")
        lo = int(m.group(1))
        hi = lo if m.group(2) is None else (int(m.group(2)) if m.group(2)
                                            else total)
        if hi < lo:
            lo, hi = hi, lo
        pages += [p for p in range(lo, hi + 1)
                  if 1 <= p <= total and p not in pages]
    if not pages:
        raise ValueError(f"no pages in {text} (the PDF has {total})")
    return sorted(pages)


# --- conversion --------------------------------------------------------------

def _clean(cell) -> str:
    return " ".join(str(cell).split()) if cell is not None else ""


def table_markdown(rows: list[list]) -> str | None:
    """A Markdown table from pdfplumber's rows, or None when the "table" is
    really a single row or column of text (then it reads better as text)."""
    rows = [[_clean(c) for c in r] for r in rows or []]
    rows = [r for r in rows if any(r)]
    if not rows:
        return None
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    keep = [i for i in range(width) if any(r[i] for r in rows)]
    rows = [[r[i].replace("|", "/") for i in keep] for r in rows]
    if len(keep) < 2 or len(rows) < 2:
        return None
    head, body = rows[0], rows[1:]
    out = ["| " + " | ".join(head) + " |",
           "| " + " | ".join("---" for _ in head) + " |"]
    out += ["| " + " | ".join(r) + " |" for r in body]
    return "\n".join(out)


def _key(line: str) -> str:
    """A header / footer line with its numbers blanked, so "Page 3 of 12"
    and "Page 4 of 12" count as the same line."""
    return re.sub(r"\d+", "#", " ".join(line.lower().split()))


def _page_items(page) -> list[tuple[float, str, object]]:
    """(top, 'text' | 'table', line or rows) for one page, top to bottom."""
    try:
        tables = page.find_tables()
    except Exception:
        tables = []
    boxes = [t.bbox for t in tables]

    def outside(obj):
        if obj.get("object_type") != "char" or not boxes:
            return True
        x = (obj["x0"] + obj["x1"]) / 2
        y = (obj["top"] + obj["bottom"]) / 2
        return not any(x0 <= x <= x1 and t <= y <= b
                       for x0, t, x1, b in boxes)

    src = page.filter(outside) if boxes else page
    items = [(float(ln["top"]), "text", ln["text"])
             for ln in src.extract_text_lines() if ln["text"].strip()]
    for t in tables:
        try:
            items.append((float(t.bbox[1]), "table", t.extract()))
        except Exception:
            continue
    return sorted(items, key=lambda it: it[0])


def _repeated(pages_items: list[list]) -> set[str]:
    """Keys of lines that sit at the top or bottom of most pages."""
    if len(pages_items) < 3:
        return set()
    seen = Counter()
    for items in pages_items:
        lines = [x for _, kind, x in items if kind == "text"]
        edge = set(_key(x) for x in lines[:EDGE_LINES] + lines[-EDGE_LINES:])
        seen.update(edge)
    need = max(3, (len(pages_items) + 1) // 2)
    return {k for k, n in seen.items() if n >= need and k.strip("# ")}


def convert(pdf_path: Path, pages: str | None = None, title: str | None = None,
            progress=None) -> dict:
    """Markdown for a PDF and what it holds:
    {text, pages (list), pages_total, tables, scanned}."""
    import pdfplumber

    with pdfplumber.open(str(pdf_path)) as pdf:
        total = len(pdf.pages)
        wanted = parse_pages(pages, total)
        collected = []
        for n in wanted:
            collected.append(_page_items(pdf.pages[n - 1]))
            if progress and (len(collected) % 10 == 0
                             or len(collected) == len(wanted)):
                progress(len(collected), len(wanted))

    drop = _repeated(collected)
    parts, tables, chars = [], 0, 0
    for n, items in zip(wanted, collected):
        lines = [x for _, kind, x in items if kind == "text"]
        edges = set(lines[:EDGE_LINES] + lines[-EDGE_LINES:])
        block, text_run = [], []
        for _, kind, x in items:
            if kind == "text":
                if x in edges and _key(x) in drop:
                    continue
                text_run.append(x)
                chars += len(x)
                continue
            md = table_markdown(x)
            if md is None:                 # a one-row / one-column "table"
                for r in x or []:
                    line = " ".join(_clean(c) for c in r if _clean(c))
                    if line:
                        text_run.append(line)
                        chars += len(line)
                continue
            if text_run:
                block.append("\n".join(text_run))
                text_run = []
            block.append(md)
            tables += 1
            chars += len(md)
        if text_run:
            block.append("\n".join(text_run))
        parts.append(f"--- page {n} ---\n\n" + "\n\n".join(block)
                     if block else f"--- page {n} ---\n\n_(no text)_")

    scanned = chars < SCANNED_CHARS_PER_PAGE * max(1, len(wanted))
    shown = _ranges(wanted)
    head = [f"# {title or Path(pdf_path).name}", "",
            f"Source: {title or Path(pdf_path).name} - "
            f"{'page' if len(wanted) == 1 else 'pages'} {shown} of {total}, "
            f"converted {datetime.now():%d %b %Y}."]
    if scanned:
        head.append("This PDF has little or no text layer (probably a scan); "
                    "text recognition is not done here.")
    return {"text": "\n".join(head) + "\n\n" + "\n\n".join(parts) + "\n",
            "pages": wanted, "pages_total": total, "tables": tables,
            "scanned": scanned}


def _ranges(pages: list[int]) -> str:
    """[1, 2, 3, 7] -> '1-3, 7'."""
    out, start = [], None
    for i, p in enumerate(pages):
        if start is None:
            start = p
        if i + 1 == len(pages) or pages[i + 1] != p + 1:
            out.append(str(start) if start == p else f"{start}-{p}")
            start = None
    return ", ".join(out)


def convert_and_save(pid: str, pages: str | None = None,
                     path: Path | None = None, progress=None) -> dict:
    """Convert a waiting upload, save the result, delete the PDF."""
    found = waiting(pid, path)
    if not found:
        raise FileNotFoundError(f"no upload waiting with id {pid}")
    pdf, name = found
    got = convert(pdf, pages, title=name, progress=progress)
    meta = STORE.save(pid, got["text"], {
        "title": name, "pages": _ranges(got["pages"]),
        "pages_total": got["pages_total"], "tables": got["tables"],
        "scanned": got["scanned"]}, path)
    discard(pid, path)
    return meta


def saved(path: Path | None = None) -> list[dict]:
    return STORE.saved(path)


def details(pid, path: Path | None = None) -> dict | None:
    return STORE.details(pid, path)


def load_text(pid, path: Path | None = None) -> str | None:
    return STORE.load_text(pid, path)


def exists(pid, path: Path | None = None) -> bool:
    return STORE.exists(pid, path)


def delete(pid, path: Path | None = None) -> bool:
    return STORE.delete(pid, path)
