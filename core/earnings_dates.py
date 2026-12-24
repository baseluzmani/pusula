"""
Earnings dates from Yahoo: the next one, and past ones back to about 2021.
No Dash, no SQL.

Yahoo is used for dates only. Past dates say where to look in the SEC record,
whose own dates are then kept; the next date is an estimate until confirmed.

yfinance has a get_earnings_dates(), but it needs lxml, which Pusula does not
have. The same page is fetched through yfinance here and its table read with
BeautifulSoup.

Times are US Eastern. A time from 8 pm on is a company in Asia reporting in
its own next morning (TSMC), so the date moves on a day.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from bs4 import BeautifulSoup

URL = "https://finance.yahoo.com/calendar/earnings?symbol={}&offset=0&size=25"
_CELL = re.compile(r"([A-Z][a-z]+ \d{1,2}, \d{4})"
                   r"(?: at (\d{1,2})(?::(\d{2}))? ?([AP]M))?")


def parse_stamp(text: str) -> tuple[str, str | None] | None:
    """'October 28, 2026 at 4 PM EDT' -> ('2026-10-28', 'after')."""
    found = _CELL.match(text.strip())
    if not found:
        return None
    try:
        day = datetime.strptime(found.group(1), "%B %d, %Y").date()
    except ValueError:
        return None
    if not found.group(2):
        return day.isoformat(), None
    hour = int(found.group(2)) % 12 + (12 if found.group(4) == "PM" else 0)
    if hour >= 20:
        return (day + timedelta(days=1)).isoformat(), "before"
    timing = "after" if hour >= 16 else "before" if hour < 10 else "during"
    return day.isoformat(), timing


def parse_table(html: str) -> dict[str, str | None]:
    """{date: timing} from Yahoo's earnings calendar page."""
    table = BeautifulSoup(html, "html.parser").find("table")
    if table is None:
        raise ValueError("no table on Yahoo's earnings page")
    out = {}
    for cell in table.find_all("td"):
        got = parse_stamp(cell.get_text(" ", strip=True))
        if got:
            out[got[0]] = got[1]
    return out


def fetch(symbol: str, today: date | None = None) -> dict:
    """
    {'past': {date: timing}, 'next': (date, timing) or None, 'problems': [..]}

    The two halves come from different Yahoo pages, so one can fail alone.
    """
    import yfinance as yf
    now = (today or date.today()).isoformat()
    ticker = yf.Ticker(symbol)
    listed, upcoming, problems = {}, [], []
    try:
        listed = parse_table(ticker._data.cache_get(URL.format(symbol)).text)
    except Exception as err:                          # noqa: BLE001
        problems.append(f"past dates: {err}")
    try:
        dates = (ticker.calendar or {}).get("Earnings Date") or []
        upcoming = sorted(str(d)[:10] for d in dates if str(d)[:10] >= now)
    except Exception as err:                          # noqa: BLE001
        problems.append(f"next date: {err}")
    if not upcoming:
        upcoming = sorted(d for d in listed if d >= now)
    nearest = (upcoming[0], listed.get(upcoming[0])) if upcoming else None
    return {"past": {d: t for d, t in listed.items() if d < now or (
                         d == now and nearest and nearest[0] != now)},
            "next": nearest, "problems": problems}
