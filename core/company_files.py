"""
Companies: saving documents on disk and opening them in the browser. No Dash.

Files live in config.COMPANY_DIR/<company>/<quarter>/, outside the repo. The
database row is what the pages use: a file is opened by its row's id
(/company-file/12), never by a path, so nothing outside the folder can be
reached.

SEC pages are kept as one self-contained file: their pictures are put inside
the page and their links point back to the SEC. Saved pages come from outside,
so they are shown with scripts switched off.
"""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path
from typing import Callable
from urllib.parse import unquote, urljoin, urlparse

import requests

from core import companies as co
from core import config
from core.repo import companies as repo

MAX_MB = 60
ROUTE = "/company-file/"

MIME = {"pdf": "application/pdf", "html": "text/html",
        "xlsx": "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet",
        "xls": "application/vnd.ms-excel",
        "pptx": "application/vnd.openxmlformats-officedocument."
                "presentationml.presentation",
        "ppt": "application/vnd.ms-powerpoint",
        "docx": "application/vnd.openxmlformats-officedocument."
                "wordprocessingml.document",
        "doc": "application/msword",
        "csv": "text/csv", "txt": "text/plain"}
SHOWN = {"pdf", "html", "txt"}           # opened in a tab; others download

# A saved page may show its own text, styles and pictures and open links in a
# new tab. Nothing else: no scripts, no requests to other sites.
PAGE_POLICY = ("default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
               "sandbox allow-popups allow-popups-to-escape-sandbox")


# --- kinds of file --------------------------------------------------------

def file_kind(data: bytes, filename: str) -> str:
    """The extension to save under, from the content first and the name
    second. ValueError in plain words if it is not a document we keep."""
    ext = Path(filename or "").suffix.lower().lstrip(".")
    head = data[:512].lstrip().lower()
    if data.startswith(b"%PDF"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        if ext in ("xlsx", "xlsm"):
            return "xlsx"
        if ext in ("pptx", "docx"):
            return ext
        raise ValueError(f"{filename} is a zip file - unpack it and add the "
                         "document inside.")
    if data.startswith(b"\xd0\xcf\x11\xe0") and ext in ("xls", "ppt", "doc"):
        return ext
    if head.startswith((b"<!doctype html", b"<html", b"<?xml", b"<document")) \
            or ext in ("htm", "html"):
        return "html"
    if ext in ("csv", "txt") and b"\x00" not in data[:4096]:
        return ext
    raise ValueError(f"{filename or 'That file'} is not a PDF, Excel, "
                     "PowerPoint, Word, web page or text file.")


# --- SEC pages ------------------------------------------------------------

_IMG = re.compile(r"(<img\b[^>]*?\bsrc\s*=\s*)([\"'])([\w.\-]+\."
                  r"(?:jpe?g|gif|png))\2", re.I)
_HREF = re.compile(r"(<a\b[^>]*?\bhref\s*=\s*)([\"'])(?!#|[a-z][a-z0-9+.\-]*:)"
                   r"([^\"']+)\2", re.I)
_PICTURE = {"jpg": "jpeg", "jpeg": "jpeg", "gif": "gif", "png": "png"}


def decode(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def unwrap(text: str) -> str:
    """The SEC serves attachments inside a plain-text envelope
    (<DOCUMENT><TYPE>EX-99.1 ...); keep the page."""
    start = re.search(r"<html\b", text[:20_000], re.I)
    if "<DOCUMENT>" in text[:200] and start:
        text = text[start.start():]
        end = text.lower().rfind("</html>")
        if end > 0:
            text = text[:end + 7]
    return text


_SCRIPT = re.compile(rb"<script\b[^>]*>.*?</script\s*>", re.I | re.S)


def without_scripts(data: bytes) -> bytes:
    """The SEC puts a script of its own in every page it serves. It never
    ran here, but a browser saving the page would fetch it."""
    return _SCRIPT.sub(b"", data)


def picture_names(text: str) -> list[str]:
    return list(dict.fromkeys(m.group(3) for m in _IMG.finditer(text)))


def self_contained(text: str, folder: str,
                   fetch: Callable[[str], bytes]) -> tuple[str, int]:
    """(page, pictures that could not be fetched). ``folder`` is the web
    address the page came from."""
    pictures, missing = {}, 0
    for name in picture_names(text):
        try:
            kind = _PICTURE[name.rsplit(".", 1)[1].lower()]
            pictures[name] = (f"data:image/{kind};base64,"
                              + base64.b64encode(fetch(folder + name)).decode())
        except Exception:                             # noqa: BLE001
            missing += 1            # a page without one picture is still a page
    text = _IMG.sub(lambda m: f"{m[1]}{m[2]}{pictures.get(m[3], m[3])}{m[2]}",
                    text)
    text = _HREF.sub(lambda m: f"{m[1]}{m[2]}{urljoin(folder, m[3])}{m[2]}",
                     text)
    return text, missing


# --- saving ---------------------------------------------------------------

def _root() -> Path:
    return Path(config.COMPANY_DIR)


def save(company_id: str, period_end: str, doc_type: str, title: str,
         data: bytes, ext: str, added_by: str, **details) -> int:
    """Write the file, then its row. Returns the document id."""
    if co.slug(company_id) != company_id or \
            not re.fullmatch(r"\d{4}-\d\d-\d\d", period_end or ""):
        raise ValueError("unknown company or quarter")
    name = f"{co.slug(doc_type)}_{hashlib.sha1(data).hexdigest()[:12]}.{ext}"
    rel = Path(company_id) / period_end / name
    full = _root() / rel
    existed = full.exists()
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_bytes(data)
    try:
        return repo.add_document(company_id, period_end, doc_type, title,
                                 str(rel), len(data), added_by, **details)
    except Exception:
        if not existed:
            full.unlink(missing_ok=True)
        raise


def add_upload(company_id: str, period_end: str, doc_type: str,
               filename: str, data: bytes) -> int:
    if len(data) > MAX_MB * 1024 * 1024:
        raise ValueError(f"{filename} is over {MAX_MB} MB.")
    ext = file_kind(data, filename)
    return save(company_id, period_end, doc_type, Path(filename).name[:120],
                data, ext, "upload", seen=True)


def add_link(company_id: str, period_end: str, doc_type: str, url: str) -> int:
    """Download one file from a pasted link. ValueError in plain words."""
    url = (url or "").strip()
    parts = urlparse(url)
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or "." not in host \
            or re.fullmatch(r"[\d.]+", host) or host.endswith((".local",
                                                               ".internal")):
        raise ValueError("Paste a full web link, starting with https://")
    if repo.has_url(company_id, url):
        raise ValueError("That link is already saved.")
    by_hand = "Download it in your browser and use Upload instead."
    try:
        with requests.get(url, timeout=40, stream=True, headers={
                "User-Agent": "Pusula personal portfolio tool"}) as r:
            if r.status_code != 200:
                raise ValueError(f"{host} refused the download (HTTP "
                                 f"{r.status_code}). {by_hand}")
            body = bytearray()
            for chunk in r.iter_content(256 * 1024):
                body += chunk
                if len(body) > MAX_MB * 1024 * 1024:
                    raise ValueError(f"That file is over {MAX_MB} MB.")
    except requests.RequestException as err:
        raise ValueError(f"Could not reach {host} ({type(err).__name__}). "
                         f"{by_hand}") from err
    name = Path(unquote(parts.path)).name or host
    ext = file_kind(bytes(body), name)
    if ext == "html":
        raise ValueError("That link is a web page, not a file. Paste the link "
                         "of the PDF or Excel file itself, or save the page as "
                         "a PDF and upload it.")
    return save(company_id, period_end, doc_type, name[:120], bytes(body), ext,
                "link", source_url=url, seen=True)


# --- opening and deleting -------------------------------------------------

def file_path(doc: dict | None) -> Path | None:
    """The document's file, only if it is really inside COMPANY_DIR."""
    if not doc or not doc.get("path"):
        return None
    root = _root().resolve()
    full = (root / doc["path"]).resolve()
    return full if full.is_relative_to(root) and full.is_file() else None


def text_path(full: Path) -> Path:
    return full.with_name(full.name + ".md")


def delete(doc_id: int) -> bool:
    doc = repo.document(doc_id)
    if not doc:
        return False
    full = file_path(doc)
    repo.remove_document(doc["id"])
    # The same file can be uploaded twice: keep it while another row uses it.
    if full and not any(d.get("path") == doc["path"]
                        for d in repo.documents(doc["company"])):
        full.unlink(missing_ok=True)
        text_path(full).unlink(missing_ok=True)
    return True


def link(doc_id: int) -> str:
    return f"{ROUTE}{doc_id}"


def register(server) -> None:
    """Add the address that opens a saved file to the web server (app.py)."""
    from io import BytesIO

    from flask import Response, send_file

    def open_file(doc_id: int, save: bool = False):
        doc = repo.document(doc_id)
        full = file_path(doc)
        if full is None:
            return Response("This file is no longer saved in Pusula.",
                            status=404, mimetype="text/plain")
        ext = full.suffix.lstrip(".")
        name = doc["title"] if doc["title"].lower().endswith("." + ext) \
            else f"{doc['company']} {doc['period_end']} {doc['title']}.{ext}"
        body = BytesIO(without_scripts(full.read_bytes())) \
            if ext == "html" else full
        response = send_file(body, mimetype=MIME.get(ext,
                                                     "application/octet-stream"),
                             as_attachment=save or ext not in SHOWN,
                             download_name=name)
        response.headers["X-Content-Type-Options"] = "nosniff"
        if ext == "html":
            response.headers["Content-Security-Policy"] = PAGE_POLICY
        repo.mark_seen(doc_id)
        return response

    def save_file(doc_id: int):
        return open_file(doc_id, save=True)

    def save_pdf(doc_id: int):
        from core import company_pdf
        doc, made = repo.document(doc_id), company_pdf.path(doc_id)
        if not doc or not made.is_file():
            return Response("The PDF is no longer there - press PDF again.",
                            status=404, mimetype="text/plain")
        return send_file(made, mimetype=MIME["pdf"], as_attachment=True,
                         download_name=f"{doc['company']}_{doc['period_end']}_"
                                       f"{co.slug(doc['title'])}.pdf")

    server.add_url_rule(f"{ROUTE}<int:doc_id>", "company_file", open_file)
    server.add_url_rule(f"{ROUTE}<int:doc_id>/save", "company_file_save",
                        save_file)
    server.add_url_rule(f"{ROUTE}<int:doc_id>/pdf", "company_file_pdf",
                        save_pdf)
