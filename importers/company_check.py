"""
Companies: look for new filings and refresh earnings dates.

For each active company:

1. Reads its SEC record.
2. Reads Yahoo's earnings dates, past and next.
3. Saves the results dates of the last three years, and the next one as an
   estimate. A date confirmed by hand is left alone until the filing arrives.
4. Downloads what is not saved yet, from the quarter in COMPANY_DOCS_FROM
   (Data -> Config) onwards: annual and quarterly reports, results releases,
   and slides when they are attached to a filing.
5. Reads business unit figures from reports not read before; they wait on the
   Business units tab until saved (importers/company_units.py and
   company_unit_tables.py). Key figures likewise, for the Key figures tab
   (importers/company_figures.py), and stakes in other companies, for the
   Stakes tab (importers/company_stakes.py).
6. Fetches Yahoo's earnings forecasts for forward P/E and PEG, and TSMC's
   exchange rate and Taiwan price (core/estimates.py). These replace the last
   ones and need no confirmation. Likewise the prices of the listed shares
   the companies hold.

Started by "Check for new" on the Companies page; nothing runs on a schedule.
One company failing does not stop the others.

US companies: 10-K and 10-Q are the reports, the 8-K marked as results holds
the release. Foreign companies: 20-F once a year; the quarter's results are in
an unmarked 6-K, found through the results date. A quarterly financial report
filed some weeks later (TSMC) is looked for among the largest 6-Ks.
"""

from __future__ import annotations

from datetime import date, timedelta

from bs4 import BeautifulSoup

from core import companies as co
from core import company_stakes as stakes
from core import company_files as files
from core import config, earnings_dates, edgar, estimates
from core.repo import companies as repo
from core.repo import company_units as urepo
from importers import (company_figures, company_stakes, company_unit_tables,
                       company_units)

LATE_REPORT_DAYS = 60           # how long after the results to look for it
LATE_REPORT_TRIES = 3
LATE_REPORT_GIVE_UP = 120       # days after the results: stop looking
SETTLED_DAYS = 3                # attachments can still arrive for this long


def _heading(text: str) -> tuple[str, str]:
    """(plain text of the page, its first 400 characters)."""
    plain = " ".join(BeautifulSoup(text, "html.parser")
                     .get_text(" ", strip=True).split())
    return plain, plain[:400]


class Check:
    """One company's check. ``say`` prints a line of the log."""

    def __init__(self, sec: edgar.Sec, company: dict, say, today: date):
        self.sec, self.c, self.say, self.today = sec, company, say, today
        self.month = company["year_end_month"]
        self.cik = company["sec_cik"]
        self.urls, self.accessions, self.have = \
            repo.known_documents(company["id"])
        self.first_run = not self.have
        self.docs_from = repo.docs_from()
        self.saved = self.units = self.figures = self.stakes = 0

    # --- one page ---------------------------------------------------------

    def _page(self, filing: dict, name: str) -> tuple[str, str, int]:
        """(page text, web address, size) of one page of a filing."""
        url = edgar.folder_url(self.cik, filing["accessionNumber"]) + name
        raw = self.sec.get(url)
        return files.unwrap(files.decode(raw)), url, len(raw)

    def _keep(self, filing: dict, period: str, doc_type: str, title: str,
              page: str, url: str) -> None:
        if url in self.urls:
            return
        page, missing = files.self_contained(
            page, url.rsplit("/", 1)[0] + "/", self.sec.get)
        data = page.encode("utf-8")
        files.save(self.c["id"], period, doc_type, title, data, "html", "sec",
                   published=filing["filingDate"], source_url=url,
                   accession=filing["accessionNumber"], seen=self.first_run)
        self.urls.add(url)
        self.have.add((period, doc_type))
        self.saved += 1
        note = f", {missing} picture(s) missing" if missing else ""
        self.say(f"  saved {co.period_label(period, self.month)} {title} "
                 f"({len(data) / 1024 / 1024:.1f} MB{note})")

    # --- the steps --------------------------------------------------------

    def record(self) -> list[dict]:
        if not self.cik:
            self.cik = edgar.find_cik(self.sec, self.c["yahoo_symbol"] or "")
            if not self.cik:
                raise edgar.SecError("no SEC number: type it under Add or "
                                     "change a company")
            repo.update_company(self.c["id"], sec_cik=self.cik)
        got = edgar.filings(self.sec, self.cik, co.history_start(self.today))
        self.say(f"  SEC record: {got['name']}")
        if got["year_end_month"] and got["year_end_month"] != self.month:
            self.month = got["year_end_month"]
            repo.update_company(self.c["id"], year_end_month=self.month)
        return got["filings"]

    def dates(self, found: list[dict], foreign: bool) -> tuple[dict, list[str]]:
        """Save the earnings dates. Returns ({period: results filings},
        problems)."""
        symbol = self.c["yahoo_symbol"]
        got = {"past": {}, "next": None, "problems": ["no Yahoo symbol set"]}
        if symbol:
            got = earnings_dates.fetch(symbol, self.today)
        problems = [f"Yahoo, {p}" for p in got["problems"]]
        past, since = dict(got["past"]), co.history_start(self.today)
        now = self.today.isoformat()
        # Today's results, and a date confirmed by hand, are worth looking
        # for too; they count as reported only if a filing is there.
        maybe = {e["event_date"]: e["timing"]
                 for e in repo.events(self.c["id"])
                 if e["status"] == "confirmed" and e["event_date"] <= now}
        if got["next"] and got["next"][0] == now:
            maybe[now] = got["next"][1]
        sure = set(past)
        past = {**maybe, **past}

        results: dict[str, list[dict]] = {}
        if foreign:
            matched = co.foreign_results(found, list(past), since, self.month)
            for period, (day, filings) in matched.items():
                if not filings and day not in sure:
                    continue
                timing = past.get(day) or next(
                    (past[d] for d in past
                     if co.period_of(d, self.month) == period), None)
                repo.save_reported(self.c["id"], period, day, timing,
                                   "sec" if filings else "yahoo")
                results[period] = filings
        else:
            matched, left_out = co.us_results(found, list(past), since,
                                              self.month)
            by_period = {co.period_of(d, self.month): t
                         for d, t in past.items()}
            for period, filing in matched.items():
                day = filing["filingDate"]
                repo.save_reported(self.c["id"], period, day,
                                   past.get(day) or by_period.get(period),
                                   "sec")
                results[period] = [filing]
            for f in left_out:
                self.say(f"  filing of {f['filingDate']} is an update, not "
                         "quarterly results: left out")
        self.say(f"  results dates: {len(results)}")

        if got["next"]:
            day, timing = got["next"]
            repo.save_estimate(self.c["id"], co.period_of(day, self.month),
                               day, timing)
            self.say(f"  next results (Yahoo): {day}")
        else:
            self.say("  next results: Yahoo gives no date yet")
        return results, problems

    def reports(self, found: list[dict]) -> None:
        """10-K, 10-Q, 20-F, 40-F."""
        for f in found:
            if f["form"] not in ("10-K", "10-Q", "20-F", "40-F") \
                    or not f["reportDate"]:
                continue
            period = co.snap_period(f["reportDate"], self.month)
            if period < self.docs_from \
                    or f["accessionNumber"] in self.accessions:
                continue
            page, url, _ = self._page(f, f["primaryDocument"])
            self._keep(f, period, "Report", f["form"], page, url)

    def _age(self, day: str) -> int:
        return (self.today - date.fromisoformat(day)).days

    def releases(self, period: str, filings: list[dict], foreign: bool) -> None:
        """What was filed with the results: release, slides, and for foreign
        companies the full results document."""
        if not filings:
            return
        if foreign and self._age(filings[0]["filingDate"]) > SETTLED_DAYS \
                and any(f["accessionNumber"] in self.accessions
                        for f in filings):
            return      # done before; the other 6-Ks of those days are not it
        for f in filings[:8]:
            if f["accessionNumber"] in self.accessions:
                continue
            names = edgar.pages(self.sec, self.cik, f["accessionNumber"])
            if not foreign:
                names = [n for n in names if n != f["primaryDocument"]]
            for name in names[:12]:
                page, url, size = self._page(f, name)
                plain, heading = _heading(page)
                kind = co.classify(name, heading, plain, size,
                                   len(files.picture_names(page)), foreign)
                if kind is None:
                    continue
                title = {"Report": "Full results", "Release":
                         "Results release", "Slides": "Slides"}[kind]
                self._keep(f, period, kind, title, page, url)

    def late_report(self, period: str, day: str, found: list[dict]) -> None:
        """A foreign company's quarterly financial report filed some weeks
        after its results."""
        if (period, "Report") in self.have or not (
                self.first_run or self._age(day) <= LATE_REPORT_GIVE_UP):
            return
        start = date.fromisoformat(day) + timedelta(days=2)
        end = (start + timedelta(days=LATE_REPORT_DAYS)).isoformat()
        nearby = [f for f in found if f["form"].startswith("6-K")
                  and start.isoformat() <= f["filingDate"] <= end
                  and f["accessionNumber"] not in self.accessions]
        nearby.sort(key=lambda f: f.get("size") or 0, reverse=True)
        for f in nearby[:LATE_REPORT_TRIES]:
            for name in edgar.pages(self.sec, self.cik,
                                    f["accessionNumber"])[:6]:
                page, url, size = self._page(f, name)
                plain, _ = _heading(page)
                if size >= co.FULL_REPORT_BYTES // 2 and \
                        "consolidated financial statements" \
                        in plain[:20_000].lower():
                    self._keep(f, period, "Report",
                               "Quarterly financial report", page, url)
                    return

    def run(self) -> list[str]:
        """Do it all. Returns problems worth showing on the page."""
        found = self.record()
        foreign = edgar.is_foreign(found)
        results, problems = self.dates(found, foreign)
        self.reports(found)
        for period, filings in sorted(results.items(), reverse=True):
            if period < self.docs_from:
                continue
            self.releases(period, filings, foreign)
            if foreign and filings:
                self.late_report(period, filings[0]["filingDate"], found)
        self.say(f"  new documents: {self.saved}")
        self.units, unread = company_units.read_new(
            self.sec, repo.company(self.c["id"]), self.cik, found, self.say,
            self.today)
        more, unread2 = company_unit_tables.read_new(
            self.sec, repo.company(self.c["id"]), self.cik, found, results,
            self.say, self.today)
        self.units += more
        self.figures, unread3 = company_figures.read_new(
            self.sec, repo.company(self.c["id"]), self.cik, found, results,
            self.say, self.today)
        self.stakes, unread4 = company_stakes.read_new(
            self.sec, repo.company(self.c["id"]), self.cik, found, results,
            self.say, self.today)
        return problems + unread + unread2 + unread3 + unread4


def forecasts(company: dict, say) -> list[str]:
    """Replace the company's forecasts. What Yahoo does not give today keeps
    its last value."""
    if not company.get("yahoo_symbol"):
        return []
    got, problems = estimates.fetch(company["id"], company["yahoo_symbol"])
    if any(v is not None for v in got.values()):
        urepo.save_estimate(company["id"], got)
    if got.get("eps_next") is not None:
        say(f"  forecasts: EPS {got['eps_now']} this year, "
            f"{got['eps_next']} next ({got.get('currency') or 'USD'})")
    return problems


def stake_prices(say) -> None:
    """Yahoo's prices of the listed shares held; the last ones stay where it
    gives none."""
    names = {r["unit"] for c in repo.companies() for r in urepo.values(
        c["id"], [w["id"] for w in urepo.readings(
            c["id"], "waiting", urepo.STAKES)], urepo.STAKES)}
    wanted = stakes.symbols(names)
    if not wanted:
        return
    got, problems = estimates.last_prices(wanted)
    urepo.save_stake_prices(got)
    say(f"Prices of shares held: {len(got)} of {len(wanted)}")
    for p in problems:
        say(f"  not refreshed: {p}")


def run(only: list[str] | None = None, say=print, today: date | None = None,
        sec: edgar.Sec | None = None) -> dict:
    """Check every active company, or just ``only``."""
    sec = sec or edgar.Sec(config.SEC_CONTACT)
    todo = [c for c in repo.companies() if not only or c["id"] in only]
    saved, waiting, figures, held, failed = 0, 0, 0, 0, []
    for c in todo:
        say(f"{c['name']}:")
        check = None
        try:
            check = Check(sec, c, say, today or date.today())
            problems = check.run()
        except Exception as err:                      # noqa: BLE001
            problems = [str(err) or type(err).__name__]
            failed.append(c["name"])
        for p in problems:
            say(f"  problem: {p}")
        # Yahoo failing does not make the company's own check a failure.
        for p in forecasts(c, say):
            say(f"  not refreshed: {p}")
        repo.mark_checked(c["id"], "; ".join(problems)[:300] or None)
        saved += check.saved if check else 0
        waiting += check.units if check else 0
        figures += check.figures if check else 0
        held += check.stakes if check else 0
    stake_prices(say)
    message = f"{len(todo)} companies checked, {saved} new documents"
    if waiting:
        message += f", unit figures from {waiting} reports to confirm"
    if figures:
        message += f", key figures from {figures} reports to confirm"
    if held:
        message += f", stakes from {held} sources to confirm"
    if failed:
        message += f"; failed: {', '.join(failed)}"
    say(message)
    return {"saved": saved, "companies": len(todo), "failed": failed,
            "message": message}
