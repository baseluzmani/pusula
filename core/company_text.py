"""
Companies: a saved document as text to paste into Claude. No Dash here.

PDFs go through core.pdftext, as on Tools -> PDF to text. Web pages (what the
SEC keeps) and Excel files are read here: running text as it stands, tables
one row per line with " | " between the cells. The empty spacer cells SEC
tables are full of are dropped, and a "$" or ")" in a cell of its own is
joined to its number.

The text is saved next to the document, so a second look is instant.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

from bs4 import BeautifulSoup, NavigableString

from core import company_files as files

_BLOCKS = ["p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5",
           "h6", "hr", "section", "article", "tr"]
_HIDDEN = re.compile(r"display\s*:\s*none", re.I)
_BEFORE = {"$", "£", "€", "¥", "(", "NT$", "US$", "$(", "£(", "€("}
_AFTER = re.compile(r"^(?:\)|%|\)%|\) ?%|pp|pts|x)$")
SPREADSHEET_ROWS = 2000


def _squeeze(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u200b", "")).strip()


def join_cells(cells: list[str]) -> list[str]:
    """['Revenue', '', '$', '92,279', '', '5', '%'] ->
    ['Revenue', '$92,279', '5%']"""
    out, prefix = [], ""
    for cell in cells:
        if not cell:
            continue
        if cell in _BEFORE:
            prefix += cell
            continue
        if _AFTER.match(cell) and out and not prefix:
            out[-1] += cell
            continue
        out.append(prefix + cell)
        prefix = ""
    if prefix:
        out.append(prefix)
    return out


def html_text(page: str) -> str:
    soup = BeautifulSoup(page, "html.parser")
    for tag in soup.find_all(["script", "style", "head", "ix:header"]):
        tag.decompose()
    for tag in soup.find_all(style=_HIDDEN):
        if not tag.decomposed:
            tag.decompose()
    for table in soup.find_all("table"):
        if table.find("table"):
            continue               # a layout frame: only its inner tables count
        lines = []
        for row in table.find_all("tr"):
            cells = join_cells([_squeeze(c.get_text(" "))
                                for c in row.find_all(["td", "th"])])
            if cells:
                lines.append(" | ".join(cells))
        table.replace_with(NavigableString("\n\n" + "\n".join(lines) + "\n\n"))
    for tag in soup.find_all(_BLOCKS):
        tag.insert_after("\n")
    lines = [_squeeze(line) for line in soup.get_text().split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def excel_text(data: bytes) -> str:
    from openpyxl import load_workbook
    book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    parts = []
    for sheet in book.worksheets:
        if sheet.sheet_state != "visible":
            continue
        lines = []
        for i, row in enumerate(sheet.iter_rows(values_only=True)):
            if i >= SPREADSHEET_ROWS:
                lines.append(f"(first {SPREADSHEET_ROWS:,} rows only)")
                break
            cells = [_squeeze(_number(v)) for v in row if v is not None]
            if any(cells):
                lines.append(" | ".join(c for c in cells if c))
        if lines:
            parts.append(f"--- sheet {sheet.title} ---\n\n" + "\n".join(lines))
    return "\n\n".join(parts)


def _number(value) -> str:
    if isinstance(value, float):
        return f"{value:.6g}" if abs(value) < 1000 else f"{value:,.2f}"
    return str(value)


def readable(doc: dict | None) -> bool:
    return Path((doc or {}).get("path") or "").suffix in (
        ".html", ".pdf", ".xlsx", ".txt", ".csv")


def saved_text(doc: dict | None) -> str | None:
    full = files.file_path(doc)
    if full is None or not files.text_path(full).exists():
        return None
    return files.text_path(full).read_text(encoding="utf-8")


def build(doc: dict, heading: str, progress=None) -> str:
    """Convert, save and return the text."""
    full = files.file_path(doc)
    if full is None:
        raise FileNotFoundError("the file is no longer saved")
    kind = full.suffix
    if kind == ".pdf":
        from core import pdftext
        text = pdftext.convert(full, title=heading, progress=progress)["text"]
    else:
        if kind == ".html":
            body = html_text(files.decode(full.read_bytes()))
        elif kind == ".xlsx":
            body = excel_text(full.read_bytes())
        elif kind in (".txt", ".csv"):
            body = files.decode(full.read_bytes())
        else:
            raise ValueError(f"{kind.lstrip('.')} files cannot be turned into "
                             "text here")
        source = f"Source: {doc['source_url']}\n" if doc.get("source_url") else ""
        text = f"# {heading}\n\n{source}\n{body}\n"
    files.text_path(full).write_text(text, encoding="utf-8")
    return text
