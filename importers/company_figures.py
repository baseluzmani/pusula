"""
Companies: read key figures from new reports, for review.

Part of Check for new. US companies: the tagged data of every 10-K and 10-Q
of the last three years. Shell, AstraZeneca and TSMC: the statements in the
document that also gives their business units, one per quarter. Nothing is
used until it is saved on the Key figures tab.
"""

from __future__ import annotations

from datetime import date

from core import companies as co
from core import company_figures as cf
from core import company_tables as tables
from core import edgar
from core.repo import company_units as repo
from core.unit_history import EXPLAINED, REVENUE, TOTAL, Book
from importers.company_unit_tables import GIVE_UP, RECENT, Finder


def _agrees(company: dict, period: str, reading: dict) -> list[str]:
    """Revenue against the group revenue of the confirmed business units, in
    any set of units (they can differ when a business was separated)."""
    book = Book(repo.values(company["id"]), company["year_end_month"])
    got = next((r["value"] for r in reading["rows"] if r["unit"] == "revenue"
                and (r["period_end"], r["months"]) == (period, 3)), None)
    known = [v for s in book.structures()
             if (v := book.value(s, TOTAL, REVENUE, period)) is not None]
    if got is None or not known or any(
            abs(v - got) <= max(2, abs(v) * EXPLAINED) for v in known):
        return []
    return [f"revenue is {got:,.0f} here and {known[0]:,.0f} in the business "
            "units"]


def _keep(company: dict, reading: dict, title: str, period: str, filed: str,
          ref: str, url: str | None) -> None:
    repo.make_room(company["id"], ref)
    repo.add_reading(company["id"], "figures", title, period, filed,
                     reading["rows"], ref=ref, url=url,
                     structure=reading["structure"],
                     problems=reading["problems"]
                     + _agrees(company, period, reading),
                     notes=reading["notes"])


def read_new(sec: edgar.Sec, company: dict, cik: int, found: list[dict],
             results: dict, say, today: date) -> tuple[int, list[str]]:
    """Returns (how many wait for review, problems)."""
    known = repo.known_refs(company["id"])
    if company["id"] in cf.PAGES:
        known -= repo.to_read_again(company["id"], tables.CHANGED)
        return _pages(sec, company, cik, found, results, known, say, today)
    month, since = company["year_end_month"], co.history_start(today)
    todo = [f for f in found if f["form"] in ("10-K", "10-Q")
            and f["filingDate"] >= since and f["reportDate"]
            and f"figures {f['accessionNumber']}" not in known]
    if todo:
        say(f"  key figures: {len(todo)} report(s) to read")
    added, problems = 0, []
    for f in sorted(todo, key=lambda f: f["filingDate"]):
        period, acc = co.snap_period(f["reportDate"], month), \
            f["accessionNumber"]
        title = f"{f['form']} {co.period_label(period, month)}"
        folder = edgar.folder_url(cik, acc)
        try:
            name = edgar.data_file(sec, cik, acc)
            reading = cf.read_tagged(sec.get(folder + name), month) if name \
                else {"structure": "", "rows": [], "notes": [],
                      "problems": ["no tagged figures in this filing"]}
        except Exception as err:                      # noqa: BLE001
            problems.append(f"key figures of {title}: "
                            f"{err or type(err).__name__}")
            continue
        _keep(company, reading, title, period, f["filingDate"],
              f"figures {acc}", folder + f["primaryDocument"])
        added += 1
        say(f"    {title}: " + ("read" if not reading["problems"]
                                else "; ".join(reading["problems"])))
    return added, problems


def _pages(sec, company, cik, found, results, known, say, today):
    month, late = company["year_end_month"], company["id"] == "tsmc"
    todo = [(p, f) for p, f in sorted(results.items())
            if f and f"figures {p}" not in known]
    if not todo:
        return 0, []
    say(f"  key figures: {len(todo)} quarter(s) to read")
    finder = Finder(sec, company, cik, found)
    added, problems = 0, []
    for period, filings in todo:
        label, day = co.period_label(period, month), filings[0]["filingDate"]
        age = (today - date.fromisoformat(day)).days
        try:
            got = finder.best(period, finder.late(day) if late else filings,
                              cf.PAGES[company["id"]])
        except Exception as err:                      # noqa: BLE001
            problems.append(f"key figures of {label}: "
                            f"{err or type(err).__name__}")
            continue
        saved = any(d["period_end"] == period and d["doc_type"] == "Report"
                    for d in finder.docs)
        if got is None and age <= (GIVE_UP if late else RECENT) and \
                not (late and saved):
            say(f"    {label}: the report is not out yet")
            continue
        title = f"{'Financial report' if late else 'Results'} {label}"
        reading, url, filed = got or (
            {"structure": "", "rows": [], "notes": [],
             "problems": ["no statements recognised"]},
            finder.looked_at, day)
        if repo.unchanged(company["id"], f"figures {period}",
                          reading["rows"]):
            say(f"    {title}: as saved before")
            continue
        _keep(company, reading, title, period, filed, f"figures {period}",
              url)
        added += 1
        say(f"    {title}: " + ("read" if not reading["problems"]
                                else "; ".join(reading["problems"])))
    return added, problems
