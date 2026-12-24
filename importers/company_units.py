"""
Companies: read business units from new filings, for review.

Part of Check for new (importers/company_check.py). For each company with a
layout in core/company_units.py it reads the tagged data of every annual and
quarterly report of the last three years that was not read before. Nothing
read here is used until it is saved on the Business units tab.

Freeport, Shell, AstraZeneca and TSMC are read from the tables of one results
document per quarter instead (importers/company_unit_tables.py).

company_history.json holds quarters a company published again in its new
structure, in documents without tagged data: Microsoft (Sep 2026) and
S&P Global (Jul 2026). They wait for review like any filing.
"""

from __future__ import annotations

import json
from datetime import date
from functools import lru_cache
from pathlib import Path

from core import companies as co
from core import company_units as units
from core import edgar
from core.repo import company_units as repo
from core.unit_history import (LINE, PROFIT, REVENUE, SEGMENT, TOTAL, Book)

HISTORY = Path(__file__).with_name("company_history.json")


@lru_cache(maxsize=1)
def histories() -> list[dict]:
    return json.loads(HISTORY.read_text(encoding="utf-8"))


def history_rows(h: dict) -> tuple[str, list[dict]]:
    """(structure, rows) of one entry of company_history.json."""
    structure = " + ".join(sorted(u for u in h["revenue"] if u != TOTAL))
    tables = [(SEGMENT, structure, REVENUE, h["revenue"]),
              (SEGMENT, structure, PROFIT, h["profit"])]
    if h["lines"]:
        name = f"{structure} | " + " + ".join(sorted(h["lines"]))
        tables.append((LINE, name, REVENUE,
                       {**h["lines"], TOTAL: h["revenue"][TOTAL]}))
    return structure, [
        {"grp": grp, "structure": name, "unit": unit, "measure": measure,
         "period_end": period, "months": 3, "value": float(value)}
        for grp, name, measure, table in tables
        for unit, figures in table.items()
        for period, value in zip(h["quarters"], figures)]


def _read(sec: edgar.Sec, cik: int, filing: dict, layout: units.Layout,
          month: int) -> dict:
    accession = filing["accessionNumber"]
    name = edgar.data_file(sec, cik, accession)
    if name is None:
        return {"structure": "", "rows": [], "notes": [],
                "problems": ["no tagged figures in this filing"]}
    return units.read(sec.get(edgar.folder_url(cik, accession) + name),
                      layout, month)


def read_new(sec: edgar.Sec, company: dict, cik: int, found: list[dict],
             say, today: date) -> tuple[int, list[str]]:
    """Read what is new for one company. Returns (how many wait for review,
    problems). A report that cannot be read is tried again next time."""
    layout = units.LAYOUTS.get(company["id"])
    if layout is None or layout.tables:
        return 0, []
    month, known = company["year_end_month"], repo.known_refs(company["id"])
    since, added = co.history_start(today), 0
    problems: list[str] = []
    # Oldest first, so that notes compare each with the ones before it.
    todo = [f for f in found if f["form"] in ("10-K", "10-Q")
            and f["filingDate"] >= since and f["reportDate"]
            and f["accessionNumber"] not in known]
    if todo:
        say(f"  business units: {len(todo)} report(s) to read")
    for f in sorted(todo, key=lambda f: f["filingDate"]):
        period = co.snap_period(f["reportDate"], month)
        title = f"{f['form']} {co.period_label(period, month)}"
        try:
            got = _read(sec, cik, f, layout, month)
        except Exception as err:                      # noqa: BLE001
            problems.append(f"business units of {title}: "
                            f"{err or type(err).__name__}")
            continue
        waiting = [r["id"] for r in repo.readings(company["id"], "waiting")]
        book = Book(repo.values(company["id"], waiting), month)
        repo.add_reading(
            company["id"], "filing", title, period, f["filingDate"],
            got["rows"], ref=f["accessionNumber"],
            url=edgar.folder_url(cik, f["accessionNumber"])
            + f["primaryDocument"], structure=got["structure"],
            problems=got["problems"],
            notes=got["notes"] + units.compare_with(book, got["rows"], month))
        added += 1
        say(f"    {title}: " + ("adds up" if not got["problems"] else
                                "; ".join(got["problems"][:3])))
    for h in histories():
        if h["company"] == company["id"] and h["filed"] not in known:
            structure, rows = history_rows(h)
            repo.add_reading(company["id"], "history", h["title"],
                             max(h["quarters"]), h["filed"], rows,
                             ref=h["filed"], url=h["url"],
                             structure=structure)
            added += 1
            say(f"    {h['title']}")
    return added, problems
