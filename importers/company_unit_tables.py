"""
Companies: read business units from the tables of results documents, for
review: Freeport, Shell, AstraZeneca and TSMC.

Part of Check for new. For every quarter of the last three years that was not
read before, it finds the document with the tables:

- Freeport: the results release (8-K). Shell, AstraZeneca: the full results
  (6-K of the results day)
- TSMC: the quarterly financial report, filed some weeks after the results,
  and the release of the day for the revenue in US dollars

A document already saved on the MiniPC is read from there. Older ones are
downloaded, read and not kept. core/company_tables.py does the reading.
"""

from __future__ import annotations

from datetime import date, timedelta

from core import companies as co
from core import company_files as files
from core import company_tables as tables
from core import company_units as units
from core import edgar
from core.repo import companies as repo
from core.repo import company_units as urepo
from core.unit_history import Book

SMALLEST = 150_000             # bytes; a page with these tables is far larger
PAGE_TRIES = 4                 # largest pages looked at per quarter
LATE_FROM, LATE_TO = 2, 75     # days after the results, for TSMC's report
GIVE_UP = 120                  # days after the results: stop waiting for it
RECENT = 5                     # days in which attachments can still arrive


class Finder:
    """Looks for the page with a company's unit tables, for one quarter."""

    def __init__(self, sec: edgar.Sec, company: dict, cik: int,
                 found: list[dict]):
        self.sec, self.c, self.cik, self.found = sec, company, cik, found
        self.docs = repo.documents(company["id"])
        self.looked_at = None       # address of the first page last tried

    def _saved(self, period: str, types: tuple) -> list[tuple]:
        """(page, address, filed) of files already saved for the quarter."""
        out = []
        for d in self.docs:
            full = files.file_path(d)
            if d["period_end"] == period and d["doc_type"] in types and full \
                    and d["added_by"] == "sec" and full.suffix == ".html":
                out.append((full.stat().st_size, d, full))
        return [(files.decode(full.read_bytes()), d["source_url"],
                 d["published"])
                for _s, d, full in sorted(out, key=lambda x: -x[0])]

    def _remote(self, filings: list[dict], smallest: int):
        """The largest pages of the filings, downloaded one at a time."""
        tries = 0
        for f in sorted(filings, key=lambda f: f.get("size") or 0,
                        reverse=True):
            sizes = edgar.page_sizes(self.sec, self.cik, f["accessionNumber"])
            for name, size in sorted(sizes, key=lambda x: -x[1]):
                if size and size < smallest:
                    continue
                if tries >= PAGE_TRIES:
                    return
                tries += 1
                url = edgar.folder_url(self.cik, f["accessionNumber"]) + name
                yield (files.unwrap(files.decode(self.sec.get(url))), url,
                       f["filingDate"])

    def best(self, period: str, filings: list[dict], read) -> tuple | None:
        """(reading, address, filed) from the first page that ``read`` finds
        nothing wrong with; failing that, the best that was found; None if
        nothing."""
        best, self.looked_at = None, None
        kinds = ("Release",) if self.c["id"] == "freeport" else ("Report",)
        for source in (self._saved(period, kinds),
                       self._remote(filings, SMALLEST)):
            for page, url, filed in source:
                self.looked_at = self.looked_at or url
                got = read(page)
                if got["rows"] and not got["problems"]:
                    return got, url, filed
                if got["rows"] and best is None:
                    best = got, url, filed
        return best

    def late(self, day: str) -> list[dict]:
        """TSMC: the largest 6-Ks of the weeks after the results."""
        start = date.fromisoformat(day)
        window = [(start + timedelta(days=n)).isoformat()
                  for n in (LATE_FROM, LATE_TO)]
        near = [f for f in self.found if f["form"].startswith("6-K")
                and window[0] <= f["filingDate"] <= window[1]]
        return sorted(near, key=lambda f: f.get("size") or 0,
                      reverse=True)[:3]

    def dollars(self, period: str, filings: list[dict]) -> float | None:
        """TSMC: revenue in US dollars, from the release of the day."""
        for page, _u, _f in self._saved(period, ("Release",)):
            if value := tables.usd_revenue(page):
                return value
        for f in filings[:4]:
            for name, size in edgar.page_sizes(self.sec, self.cik,
                                               f["accessionNumber"])[:8]:
                if size > 400_000:
                    continue                     # slides, not the release
                page = files.decode(self.sec.get(edgar.folder_url(
                    self.cik, f["accessionNumber"]) + name))
                if value := tables.usd_revenue(page):
                    return value
        return None


def read_new(sec: edgar.Sec, company: dict, cik: int, found: list[dict],
             results: dict, say, today: date) -> tuple[int, list[str]]:
    """Returns (how many wait for review, problems). A quarter that cannot be
    read because of the connection is tried again next time."""
    cid, month = company["id"], company["year_end_month"]
    layout = units.LAYOUTS.get(cid)
    if layout is None or not layout.tables:
        return 0, []
    known = urepo.known_refs(cid) - urepo.to_read_again(cid, tables.CHANGED)
    todo = [(p, f) for p, f in sorted(results.items())
            if f and f"results {p}" not in known]
    if not todo:
        return 0, []
    say(f"  business units: {len(todo)} quarter(s) to read")
    finder, added, problems = Finder(sec, company, cik, found), 0, []
    late = cid == "tsmc"
    for period, filings in todo:
        label = co.period_label(period, month)
        day = filings[0]["filingDate"]
        age = (today - date.fromisoformat(day)).days
        try:
            got = finder.best(period, finder.late(day) if late
                              else filings, tables.READERS[cid])
            usd = finder.dollars(period, filings) if late and got else None
        except Exception as err:                      # noqa: BLE001
            problems.append(f"business units of {label}: "
                            f"{err or type(err).__name__}")
            continue
        saved = any(d["period_end"] == period and d["doc_type"] == "Report"
                    for d in finder.docs)
        if got is None and age <= (GIVE_UP if late else RECENT) and \
                not (late and saved):
            say(f"    {label}: " + ("the report with the units is not out yet"
                                    if late else "no unit table yet"))
            continue
        title = f"{'Financial report' if late else 'Results'} {label}"
        reading, url, filed = got or (
            {"structure": "", "rows": [], "notes": [],
             "problems": ["no unit table recognised"]},
            finder.looked_at, day)
        if late and got:
            if usd:
                reading["rows"].append(tables.usd_row(period, usd))
            else:
                reading["notes"].append("US dollar revenue not found")
        if urepo.unchanged(cid, f"results {period}", reading["rows"]):
            say(f"    {title}: as saved before")
            continue
        urepo.make_room(cid, f"results {period}")
        waiting = [r["id"] for r in urepo.readings(cid, "waiting")]
        book = Book(urepo.values(cid, waiting), month)
        urepo.add_reading(
            cid, "filing", title, period, filed, reading["rows"],
            ref=f"results {period}", url=url,
            structure=reading["structure"], problems=reading["problems"],
            notes=reading["notes"]
            + units.compare_with(book, reading["rows"], month))
        added += 1
        say(f"    {title}: " + ("adds up" if not reading["problems"] else
                                "; ".join(reading["problems"][:3])))
    return added, problems
