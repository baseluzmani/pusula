"""
SEC filings: what a company has filed, and downloading it. No Dash, no SQL.

Free and without an account. The SEC asks that automated requests name a
contact (SEC_CONTACT in .env) and stay under ten a second; this keeps to two.
If it refuses a request, nothing more is asked in that run.
"""

from __future__ import annotations

import json
import re
import time

import requests

TIMEOUT = 40
PAUSE = 0.5                          # seconds between requests
MAX_BYTES = 80 * 1024 * 1024
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
_FIELDS = ("form", "filingDate", "reportDate", "accessionNumber",
           "primaryDocument", "items", "size")


class SecError(Exception):
    """The SEC could not be read, in words that can go on the page."""


class Sec:
    def __init__(self, contact: str, pause: float = PAUSE):
        if not _EMAIL.match(contact or ""):
            raise SecError("SEC_CONTACT is missing from ~/pusula/.env. Add a "
                           "line SEC_CONTACT=your email, then restart Pusula.")
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": f"Pusula personal portfolio tool {contact}",
            "Accept-Encoding": "gzip, deflate"})
        self.pause, self._last, self._refused = pause, 0.0, False

    def get(self, url: str) -> bytes:
        if self._refused:
            raise SecError("the SEC refused an earlier request in this run")
        wait = self.pause - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        try:
            with self.session.get(url, timeout=TIMEOUT, stream=True) as r:
                if r.status_code in (403, 429):
                    self._refused = True
                    raise SecError(f"the SEC refused the request "
                                   f"(HTTP {r.status_code})")
                if r.status_code != 200:
                    raise SecError(f"HTTP {r.status_code} for "
                                   f"{url.rsplit('/', 1)[-1]}")
                body = bytearray()
                for chunk in r.iter_content(256 * 1024):
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise SecError("file larger than 80 MB")
                return bytes(body)
        except requests.RequestException as err:
            raise SecError(f"could not reach the SEC "
                           f"({type(err).__name__})") from err
        finally:
            self._last = time.monotonic()

    def json(self, url: str) -> dict:
        return json.loads(self.get(url))


def _rows(block: dict) -> list[dict]:
    """The SEC sends columns; one dict per filing is easier to use."""
    count = len(block.get("form", []))
    cols = {f: block.get(f) or [""] * count for f in _FIELDS}
    return [{f: cols[f][i] for f in _FIELDS} for i in range(count)]


def filings(sec: Sec, cik: int, since: str) -> dict:
    """{'name', 'year_end_month' (None if not given), 'filings' newest first}.
    Reads older pages of the record only when ``since`` needs them."""
    doc = sec.json(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json")
    found = _rows(doc["filings"]["recent"])
    if found and min(f["filingDate"] for f in found) > since:
        for older in doc["filings"].get("files", []):
            if older.get("filingTo", "") >= since:
                found += _rows(sec.json("https://data.sec.gov/submissions/"
                                        + older["name"]))
    found.sort(key=lambda f: f["filingDate"], reverse=True)
    end = str(doc.get("fiscalYearEnd") or "")
    month = int(end[:2]) if re.fullmatch(r"(0[1-9]|1[0-2])\d\d", end) else None
    return {"name": doc.get("name", ""), "filings": found,
            "year_end_month": month}


def is_foreign(found: list[dict]) -> bool:
    """Files 20-F / 6-K rather than 10-K / 10-Q."""
    for f in found:
        if f["form"] in ("10-Q", "10-K"):
            return False
        if f["form"] in ("20-F", "40-F"):
            return True
    return any(f["form"].startswith("6-K") for f in found)


def folder_url(cik: int, accession: str) -> str:
    return ("https://www.sec.gov/Archives/edgar/data/"
            f"{int(cik)}/{accession.replace('-', '')}/")


def pages(sec: Sec, cik: int, accession: str) -> list[str]:
    """The readable pages of a filing: its main document and attachments,
    without the index and the generated data pages (R1.htm ...)."""
    return [name for name, _size in page_sizes(sec, cik, accession)]


def page_sizes(sec: Sec, cik: int, accession: str) -> list[tuple[str, int]]:
    """The same pages with their size in bytes (0 if the SEC gives none)."""
    listing = sec.json(folder_url(cik, accession) + "index.json")
    out = []
    for item in listing["directory"]["item"]:
        name = item["name"]
        low = name.lower()
        if low.endswith((".htm", ".html")) and "index" not in low \
                and not re.fullmatch(r"r\d+\.htm", low) \
                and re.fullmatch(r"[\w.\-]+", name):
            size = str(item.get("size") or "")
            out.append((name, int(size) if size.isdigit() else 0))
    return out


def data_file(sec: Sec, cik: int, accession: str) -> str | None:
    """Name of the filing's tagged data: every figure of the report as XML."""
    listing = sec.json(folder_url(cik, accession) + "index.json")
    return next((item["name"] for item in listing["directory"]["item"]
                 if re.fullmatch(r"[\w.\-]+_htm\.xml", item["name"])), None)


def find_cik(sec: Sec, symbol: str) -> int | None:
    """The SEC's number for a US ticker, e.g. NVDA."""
    want = str(symbol).upper().split(".")[0]
    table = sec.json("https://www.sec.gov/files/company_tickers.json")
    return next((int(r["cik_str"]) for r in table.values()
                 if str(r.get("ticker", "")).upper() == want), None)
