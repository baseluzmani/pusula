"""
Companies: read the stakes in other companies, for review. Part of Check for
new. What can be read, and how, is in core/company_stakes.py.

The first check reads the last four lists of shares and the last two reports;
later ones what is new. Nothing is used until it is saved on the Stakes tab.
"""

from __future__ import annotations

import re
from datetime import date

from core import companies as co
from core import company_stakes as stakes
from core import edgar
from core.repo import company_units as repo
from importers.company_unit_tables import GIVE_UP, Finder

LISTS, REPORTS = 4, 2


def _list_file(sec: edgar.Sec, cik: int, accession: str) -> str | None:
    """The holdings file; its name differs from one filer to the next."""
    listing = sec.json(edgar.folder_url(cik, accession) + "index.json")
    return next((i["name"] for i in listing["directory"]["item"]
                 if re.fullmatch(r"[\w.\-]+\.xml", i["name"])
                 and i["name"] != "primary_doc.xml"), None)


def _plain(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d.day} {d:%b %Y}"


def _sources(sec, company, cik, found, results, today):
    """(ref, title, period, day filed, address, function that reads it)"""
    cid, month = company["id"], company["year_end_month"]
    lists = [f for f in found if f["form"] == "13F-HR" and f["reportDate"]]
    for f in sorted(lists, key=lambda f: f["reportDate"])[-LISTS:]:
        def read(f=f):
            name = _list_file(sec, cik, f["accessionNumber"])
            if name is None:
                return stakes.reading(stakes.LIST, [])
            return stakes.read_list(sec.get(edgar.folder_url(
                cik, f["accessionNumber"]) + name), f["reportDate"])
        yield (f["accessionNumber"], f"Shares at {_plain(f['reportDate'])}",
               f["reportDate"], f["filingDate"],
               edgar.folder_url(cik, f["accessionNumber"]), read)
    if cid in stakes.TOTALS:
        reports = [f for f in found if f["form"] in ("10-K", "10-Q")
                   and f["reportDate"]]
        for f in sorted(reports, key=lambda f: f["reportDate"])[-REPORTS:]:
            def read(f=f):
                name = edgar.data_file(sec, cik, f["accessionNumber"])
                if name is None:
                    return stakes.reading(stakes.REPORT, [])
                return stakes.read_tagged(sec.get(edgar.folder_url(
                    cik, f["accessionNumber"]) + name), cid)
            period = co.snap_period(f["reportDate"], month)
            yield (f["accessionNumber"],
                   f"{f['form']} {co.period_label(period, month)}", period,
                   f["filingDate"], edgar.folder_url(
                       cik, f["accessionNumber"]) + f["primaryDocument"],
                   read)
    if cid == "tsmc":
        finder = Finder(sec, company, cik, found)
        for period in sorted(p for p in results if results[p])[-REPORTS:]:
            day = results[period][0]["filingDate"]

            def read(period=period, day=day):
                got = finder.best(period, finder.late(day), stakes.tsmc)
                if got:
                    return {**got[0], "url": got[1], "filed": got[2]}
                age = (today - date.fromisoformat(day)).days
                here = any(d["period_end"] == period
                           and d["doc_type"] == "Report" for d in finder.docs)
                return stakes.reading(stakes.REPORT, []) \
                    if here or age > GIVE_UP else None      # not out yet
            title = f"Financial report {co.period_label(period, month)}"
            yield period, title, period, day, None, read
    for p in stakes.PROSPECTUSES:
        if p["company"] == cid:
            yield (p["title"], p["title"], p["day"], p["day"], p["url"],
                   lambda p=p: stakes.reading(stakes.PROSPECTUS,
                                               stakes.from_prospectus(p)))


def read_new(sec: edgar.Sec, company: dict, cik: int, found: list[dict],
             results: dict, say, today: date) -> tuple[int, list[str]]:
    """Returns (how many wait for review, problems)."""
    known, added, problems = repo.known_refs(company["id"]), 0, []
    for key, title, period, filed, url, read in _sources(
            sec, company, cik, found, results, today):
        ref = f"stakes {key}"
        if ref in known:
            continue
        try:
            got = read()
        except Exception as err:                      # noqa: BLE001
            problems.append(f"stakes, {title}: {err or type(err).__name__}")
            continue
        if got is None:
            continue
        if not got["rows"]:
            say(f"    {title}: no stakes in it")
        repo.add_reading(company["id"], "stakes", title, period,
                         got.get("filed", filed), got["rows"], ref=ref,
                         url=got.get("url", url),
                         structure=got["structure"],
                         state="waiting" if got["rows"] else "discarded")
        added += bool(got["rows"])
    if added:
        say(f"  stakes: {added} source(s) read")
    return added, problems
