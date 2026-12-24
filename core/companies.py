"""
Companies: quarters, earnings dates and what each filing is. Pure logic - no
Dash, no SQL, no downloads.

Quarters
--------
A quarter is stored by its end date ("2026-09-30"), which is the same for
every company, and shown with the company's own label: "Q3 2026", or
"FY27 Q1" for Microsoft, whose year ends in June.

Earnings dates
--------------
A results date belongs to the last quarter that had ended by then. A filing
made in the first MIN_GAP days after a quarter ends is not that quarter's
results (Freeport announces updates then) and is left out.

Price move
----------
From the last close before the results to the first close after them, in the
share's own currency. Results after the market closes are first traded the
next day, so the move is measured there.
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta

YEARS = 3                    # earnings dates kept back this far
MIN_GAP = 10                 # days after quarter end before results can appear
MAX_PRICE_GAP = 7            # a longer hole in the prices: no move shown

DOC_TYPES = ("Report", "Release", "Slides", "Data pack", "Transcript")
TIMINGS = {"before": "Before market", "after": "After market",
           "during": "During market"}


@dataclass(frozen=True)
class Seed:
    id: str
    name: str
    cik: int                 # the SEC's company number
    symbol: str              # Yahoo symbol, for earnings dates
    funds: tuple             # likely fund_ids, first match in instruments wins
    year_end_month: int = 12


# The starting list (23 Dec 2026). Used once, when the table is created;
# after that companies are added, changed and archived on the page.
SEEDS = (
    Seed("microsoft", "Microsoft", 789019, "MSFT", ("YF:MSFT",), 6),
    Seed("alphabet", "Alphabet", 1652044, "GOOGL", ("YF:GOOGL", "YF:GOOG")),
    Seed("sp-global", "S&P Global", 64040, "SPGI", ("YF:SPGI",)),
    Seed("netflix", "Netflix", 1065280, "NFLX", ("YF:NFLX",)),
    Seed("newmont", "Newmont", 1164727, "NEM", ("YF:NEM",)),
    Seed("freeport", "Freeport-McMoRan", 831259, "FCX", ("YF:FCX",)),
    Seed("shell", "Shell", 1306965, "SHEL.L", ("YF:SHEL.L", "YF:SHEL")),
    Seed("astrazeneca", "AstraZeneca", 901832, "AZN.L", ("YF:AZN.L", "YF:AZN")),
    Seed("tsmc", "TSMC", 1046179, "TSM", ("YF:TSM", "YF:2330.TW")),
)


def slug(name: str) -> str:
    """An id from a company name: 'Nestlé S.A.' -> 'nestl-s-a'."""
    return re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:40]


# --- quarters -------------------------------------------------------------

def _as_date(value) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def quarter_end_at(months: int) -> str:
    """Quarter end for a month counted from year 0 (year * 12 + month - 1)."""
    return _quarter_end(months // 12, months % 12 + 1).isoformat()


def _quarter_end(year: int, month: int) -> date:
    return date(year, month, monthrange(year, month)[1])


def _ends_around(day: date, year_end_month: int) -> list[date]:
    """Quarter ends from a year before to half a year after ``day``."""
    out = []
    for back in range(-13, 8):
        months = day.year * 12 + day.month - 1 + back
        year, month = divmod(months, 12)
        if (month + 1 - year_end_month) % 3 == 0:
            out.append(_quarter_end(year, month + 1))
    return out


def period_of(day, year_end_month: int = 12) -> str:
    """The quarter reported on ``day``: the last one to end before it."""
    day = _as_date(day)
    return max(e for e in _ends_around(day, year_end_month)
               if e < day).isoformat()


def snap_period(report_date, year_end_month: int = 12) -> str:
    """The quarter a filing's own period date means. Some companies end a
    quarter on the nearest Friday, so take the closest month end."""
    day = _as_date(report_date)
    return min(_ends_around(day, year_end_month),
               key=lambda e: abs((e - day).days)).isoformat()


def period_label(period, year_end_month: int = 12) -> str:
    end = _as_date(period)
    quarter = (end.month - year_end_month) % 12 // 3 or 4
    if year_end_month == 12:
        return f"Q{quarter} {end.year}"
    year = end.year + (1 if end.month > year_end_month else 0)
    return f"FY{year % 100:02d} Q{quarter}"


def recent_periods(day, year_end_month: int = 12, since: str = "") -> list[str]:
    """Finished quarters, newest first, back to ``since`` (or eight)."""
    out, cursor = [], _as_date(day)
    while len(out) < 40:
        period = period_of(cursor, year_end_month)
        if (since and period < since) or (not since and len(out) == 8):
            break
        out.append(period)
        cursor = _as_date(period)
    return out


def history_start(today: date | None = None) -> str:
    return ((today or date.today())
            - timedelta(days=365 * YEARS + 45)).isoformat()


# --- matching filings to results dates ------------------------------------

def us_results(filings: list[dict], yahoo_days: list[str], since: str,
               year_end_month: int = 12) -> tuple[dict, list[dict]]:
    """
    ({period: results filing}, filings left out).

    US companies mark a results filing with item 2.02, but use the same mark
    for updates between quarters. Of several for one quarter, the one nearest
    to a Yahoo results date wins; without Yahoo, the first.
    """
    found: dict[str, list[dict]] = {}
    left_out = []
    for f in sorted(filings, key=lambda f: f["filingDate"]):
        if f["form"] != "8-K" or "2.02" not in (f.get("items") or "") \
                or f["filingDate"] < since:
            continue
        day = _as_date(f["filingDate"])
        period = period_of(day, year_end_month)
        if (day - _as_date(period)).days < MIN_GAP:
            left_out.append(f)
        else:
            found.setdefault(period, []).append(f)

    def distance(f):
        day = _as_date(f["filingDate"])
        return min((abs((day - _as_date(y)).days) for y in yahoo_days),
                   default=0)
    out = {}
    for period, group in found.items():
        best = min(group, key=distance)       # min keeps the first on a tie
        out[period] = best
        left_out += [f for f in group if f is not best]
    return out, left_out


def foreign_results(filings: list[dict], yahoo_days: list[str], since: str,
                    year_end_month: int = 12) -> dict:
    """
    {period: (results date, [6-K filings made then or the day after])}.

    Foreign companies' filings carry no results mark, so Yahoo's dates say
    where to look. The filing date is the company's own, so it wins.
    """
    by_day: dict[str, list[dict]] = {}
    for f in filings:
        if f["form"].startswith("6-K"):
            by_day.setdefault(f["filingDate"], []).append(f)
    out = {}
    for day in sorted(d for d in yahoo_days if d >= since):
        after = (_as_date(day) + timedelta(days=1)).isoformat()
        same = by_day.get(day, []) + by_day.get(after, [])
        when = day if by_day.get(day) or not by_day.get(after) else after
        out[period_of(when, year_end_month)] = (when, same)
    return out


# --- what a document is ---------------------------------------------------

_QUARTER = (r"(?:(?:first|second|third|fourth|[1-4](?:st|nd|rd|th)?)[\s-]*"
            r"(?:quarter|q\b)|q[1-4]\b|[1-4]q\d*|half[\s-]year|full[\s-]year|"
            r"year[\s-]end(?:ed)?|interim|[69]m\b|h1\b)")
_RESULTS = (r"(?:results|earnings|eps\b|press release|shareholder|"
            r"financial statements)")
_TITLE = re.compile(f"{_QUARTER}.{{0,90}}{_RESULTS}|{_RESULTS}.{{0,90}}{_QUARTER}",
                    re.I | re.S)
_SLIDES = re.compile(r"presentation|slide|\bdeck\b|conference call", re.I)
FULL_REPORT_BYTES = 400_000


def looks_like_results(text: str) -> bool:
    low = text.lower()
    return ("revenue" in low or "sales" in low) and "quarter" in low \
        and "income" in low


def classify(name: str, heading: str, text: str, size: int, images: int,
             foreign: bool) -> str | None:
    """
    'Report', 'Release', 'Slides', or None for something else.

    ``heading``: the first words of the document. ``size``: bytes of the page
    itself, without pictures. Slides sent to the SEC are pages of pictures
    with little text of their own.
    """
    # A deck is mostly pictures: many of them, or a slide-like name with some.
    if images >= 5 and (len(text) < images * 1500
                        or _SLIDES.search(name + " " + heading[:200])):
        if not (size >= FULL_REPORT_BYTES and looks_like_results(text)):
            return "Slides"
    if images and "presentation" in name.lower():
        return "Slides"
    if foreign and size >= FULL_REPORT_BYTES and looks_like_results(text):
        return "Report"           # the full quarterly results document
    if _TITLE.search(heading[:260]):
        return "Release"
    if not foreign and looks_like_results(text):
        return "Release"          # an exhibit of a filing marked "results"
    return None


# --- price move -----------------------------------------------------------

def price_move(prices: list[tuple[str, float]], day: str,
               timing: str | None) -> tuple[float | None, float | None]:
    """
    (first-day move, move over five trading days), as fractions.

    ``prices``: (date, close), oldest first. None where the prices do not
    reach, or have a hole around the date.
    """
    if timing not in TIMINGS or not prices:
        return None, None
    days = [p[0] for p in prices]
    first = bisect_right(days, day) if timing == "after" \
        else bisect_left(days, day)
    if first == 0 or first >= len(days):
        return None, None
    base_day, base = prices[first - 1]
    if (_as_date(days[first]) - _as_date(base_day)).days > MAX_PRICE_GAP \
            or not base:
        return None, None
    one = prices[first][1] / base - 1
    five = prices[first + 4][1] / base - 1 if first + 4 < len(days) else None
    return one, five
