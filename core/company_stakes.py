"""
Stakes a company holds in other companies, beside its own business. Pure
logic - no Dash, no SQL, no downloads.

Only what can be read without guessing:
    LIST        the quarterly list of US-listed shares (form 13F). Of the
                companies covered, only Alphabet files one
    REPORT      stakes named or totalled in the quarterly report: tagged data
                (Alphabet, Microsoft, Newmont, S&P Global) or tables (TSMC)
    PROSPECTUS  a stake the other company's prospectus names, until the
                holder's own list has it

Mines and projects run with a partner are the business itself: left out.
Rows are stored like other figures: "unit" is the stake, "structure" the
source, "measure" one of OWNED (a fraction), SHARES, BOOK, MARKET (millions).
"""

from __future__ import annotations

import re

from defusedxml import ElementTree

from core import company_tables as tables

LIST, REPORT, PROSPECTUS = "13F", "Report", "Prospectus"
OWNED, SHARES, BOOK, MARKET = "owned", "shares", "book", "market"
PRIVATE = "Private companies"

# words in the name -> (name shown, Yahoo symbol). Listed shares without an
# entry keep the value of the last list.
LISTED = {
    r"space exploration|spacex": ("SpaceX", "SPCX"),
    r"anthropic": ("Anthropic", "ANT"), r"cme group": ("CME Group", "CME"),
    r"planet labs": ("Planet Labs", "PL"), r"arm holdings": ("Arm", "ARM"),
    r"revolution medicines": ("Revolution Medicines", "RVMD"),
    r"qualcomm": ("Qualcomm", "QCOM"),
    r"ast spacemobile": ("AST SpaceMobile", "ASTS"),
    r"freshworks": ("Freshworks", "FRSH"), r"tempus ai": ("Tempus AI", "TEM"),
    r"uipath": ("UiPath", "PATH"), r"parabilis": ("Parabilis", "PBLS"),
}
SYMBOLS = {name: symbol for name, symbol in LISTED.values()}

# Totals the reports give without naming the companies.
TOTALS = {
    "alphabet": {
        PRIVATE: "EquitySecuritiesWithoutReadilyDeterminableFairValueAmount",
        "Equity method and other": "EquityMethodInvestmentsAndOther"},
    "microsoft": {
        "Equity method stakes, with OpenAI": "EquityMethodInvestments",
        PRIVATE: "EquitySecuritiesWithoutReadilyDeterminableFairValueAmount"},
    "newmont": {},
    "sp-global": {"Affiliates, not named": "InvestmentsInAffiliates"
                  "SubsidiariesAssociatesAndJointVentures"},
}
_NAMED = {"EquityMethodInvestmentOwnershipPercentage": OWNED,
          "EquityMethodInvestments": BOOK,
          "EquityMethodInvestmentsFairValueDisclosure": MARKET}

# Alphabet's report says that its private companies are mostly one, and does
# not name it. The prospectus gives the stake, so the two are never added.
PROSPECTUSES = [{
    "company": "alphabet", "name": "Anthropic", "day": "2026-11-19",
    "shares": 1774.959745, "owned": 0.134,
    "title": "Anthropic's prospectus of 18 Nov 2026",
    "url": "https://www.sec.gov/Archives/edgar/data/2130357/"
           "000162828026074944/anthropicpbc-424b4.htm"}]


def row(source: str, name: str, measure: str, period: str,
        value: float) -> dict:
    return {"grp": "stake", "structure": source, "unit": name,
            "measure": measure, "period_end": period, "months": 0,
            "value": round(value, 6)}


def reading(source: str, rows: list[dict]) -> dict:
    return {"structure": source if rows else "", "rows": rows, "notes": [],
            "problems": [] if rows else ["no stakes found in this report"]}


def shown(name: str) -> str:
    """'SPACE EXPLORATION TECHN CORP' -> 'SpaceX'; others in plain case."""
    low = name.lower()
    known = next((n for p, (n, _s) in LISTED.items() if re.search(p, low)),
                 None)
    if known:
        return known
    plain = re.sub(r"\b(inc|corp|plc|pbc|co|ltd|llc|limited)\b\.?", "", low)
    return " ".join(plain.split()).title()


def _local(tag: str) -> str:
    return tag.split("}")[-1]


def read_list(xml: bytes, period: str) -> dict:
    """The holdings file of a form 13F. A company can be on several lines."""
    sums: dict = {}
    for entry in ElementTree.fromstring(xml).iter():
        if _local(entry.tag) != "infoTable":
            continue
        got = {_local(e.tag): (e.text or "").strip() for e in entry.iter()}
        if got.get("sshPrnamtType") != "SH" or got.get("putCall"):
            continue                              # bonds and options
        have = sums.setdefault(shown(got["nameOfIssuer"]), [0.0, 0.0])
        have[0] += float(got["sshPrnamt"]) / 1e6
        have[1] += float(got["value"]) / 1e6
    return reading(LIST, [
        row(LIST, name, m, period, v) for name, both in sums.items()
        for m, v in zip((SHARES, MARKET), both)])


def _member(text: str) -> str:
    """'nem:LundinGoldIncMember' -> 'Lundin Gold'."""
    word = re.sub(r"Member$", "", text.split(":")[-1])
    if word.startswith("OpenAI"):
        return "OpenAI"
    if word == "SpaceX":
        return word
    return shown(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", word))


def read_tagged(xml: bytes, company_id: str) -> dict:
    """Stakes in a quarterly report's tagged data, at its end date."""
    root = ElementTree.fromstring(xml)
    where: dict = {}
    for c in root:
        if _local(c.tag) == "context":
            day = next((e.text for e in c.iter()
                        if _local(e.tag) == "instant"), None)
            where[c.get("id")] = (day, [
                e.text or "" for e in c.iter()
                if _local(e.tag) == "explicitMember"])
    period = max((d for d, _m in where.values() if d), default="")
    totals = {tag: name for name, tag in TOTALS.get(company_id, {}).items()}
    found: dict = {}
    for e in root:
        tag = _local(e.tag)
        day, members = where.get(e.get("contextRef"), (None, []))
        # the cover carries a later date for the number of shares
        if day is None or not e.text or tag not in _NAMED \
                and tag not in totals and tag != "EquitySecuritiesFvNi":
            continue
        try:
            value = float(e.text)
        except ValueError:
            continue
        listed = [m for m in members if _member(m) in SYMBOLS]
        if tag == "EquitySecuritiesFvNi":
            if listed:
                found.setdefault((day, _member(listed[0]), BOOK), value / 1e6)
        elif not members and tag in totals:
            found.setdefault((day, totals[tag], BOOK), value / 1e6)
        elif len(members) == 1 and tag in _NAMED and not re.search(
                r"(Mines?|Project|Level\d)Member$", members[0]):
            measure = _NAMED[tag]
            found.setdefault((day, _member(members[0]), measure),
                             value if measure == OWNED else value / 1e6)
    period = max((d for d, _n, _m in found), default=period)
    return reading(REPORT, [
        row(REPORT, name, m, d, v) for (d, name, m), v in found.items()
        if d == period and v])


def tsmc(page: str) -> dict:
    """Associates: carrying amount and % held, and the market value of the
    listed ones. The first of the columns is the newest."""
    rows, period = [], None
    for got in tables.grids(page, r"Name of Associate", r"SSMC",
                            r"Ownership"):
        for cells in got:
            days = [p for *_x, t in cells if (p := _day(t))]
            if days:
                period = days[0]
            short = re.search(r"\((\w+)\)$", tables._label(cells))
            amounts = tables._numbers(cells)
            held = [int(m[1]) / 100 for *_x, t in cells
                    if (m := re.fullmatch(r"(\d+) ?%", t))]
            if period and short and amounts and amounts[0] and held:
                rows += [row(REPORT, short[1], BOOK, period,
                             amounts[0] / 1000),
                         row(REPORT, short[1], OWNED, period, held[0])]
        break
    names = {r["unit"] for r in rows}
    for got in tables.grids(page, r"Name of Associate", r"GUC"):
        if any("Ownership" in t for cells in got for *_x, t in cells):
            continue
        for cells in got:
            label, amounts = tables._label(cells), tables._numbers(cells)
            if label in names and amounts and amounts[0]:
                rows.append(row(REPORT, label, MARKET, period,
                                amounts[0] / 1000))
        break
    return reading(REPORT, rows)


def _day(text: str) -> str | None:
    """The end of the month named; a year alone is the end of that year."""
    if re.fullmatch(r"20\d\d", text):
        return f"{text}-12-31"
    m = re.fullmatch(r"([A-Za-z]+) \d{1,2}, (20\d\d)", text)
    return tables._end(int(m[2]), tables.MONTHS[m[1].lower()]) \
        if m and m[1].lower() in tables.MONTHS else None


def from_prospectus(p: dict) -> list[dict]:
    return [row(PROSPECTUS, p["name"], m, p["day"], p[m])
            for m in (SHARES, OWNED)]


# --- what is held now --------------------------------------------------------

def _sources(rows: list[dict]) -> dict:
    """{source: {period: {name: {measure: value}}}}, the last filed wins."""
    out: dict = {}
    for r in sorted(rows, key=lambda r: (r["filed"], r["reading"])):
        out.setdefault(r["structure"], {}).setdefault(
            r["period_end"], {}).setdefault(r["unit"], {})[r["measure"]] = \
            r["value"]
    return out


def holdings(rows: list[dict], prices: dict) -> list[dict]:
    """The stakes of one company as last reported, largest first.
    ``prices``: {symbol: {'price': US dollars, 'taken_on'}}. Each has

        value     listed shares at the last price; otherwise the market
                  value, or else the book value, of the last report
        basis     'price' | 'report' | 'book', and the ``day`` of it
        counted   False for a figure that another line already contains
    """
    got = _sources(rows)
    lists, reports = got.get(LIST, {}), got.get(REPORT, {})
    newest, at = max(lists, default=""), max(reports, default="")
    before = lists.get(max((p for p in lists if p < newest), default=""))
    report, out = reports.get(at, {}), []
    own = {d: names for d, names in got.get(PROSPECTUS, {}).items()
           if d > newest}
    lines = [(name, v, newest, True) for name, v in
             lists.get(newest, {}).items()]
    lines += [(name, v, day, False) for day, names in own.items()
              for name, v in names.items()]
    for name, v, day, listed in lines:
        shares, market = v.get(SHARES), v.get(MARKET)
        quote = prices.get(SYMBOLS.get(name)) or {}
        price = quote.get("price")
        value, basis = market, "report"
        # a price far off the last value means a split or a wrong symbol
        if price and shares and (not market or
                                 0.1 < shares * price / market < 10):
            value, basis, day = shares * price, "price", quote["taken_on"]
        book = report.get(name, {}).get(BOOK)
        was = (before or {}).get(name, {}).get(SHARES)
        out.append({
            "name": name, "owned": v.get(OWNED) or report.get(name, {}).get(
                OWNED), "shares": shares,
            "change": shares / was - 1 if listed and was else None,
            "new": bool(listed and before is not None and not was),
            "book": book, "value": value, "basis": basis, "day": day,
            "counted": value is not None})
    have = {h["name"] for h in out}
    later = any(d > at and h["counted"] for d, names in own.items()
                for h in out if h["name"] in names)
    for name, v in report.items():
        if name in have:
            continue
        value = v.get(MARKET, v.get(BOOK))
        out.append({
            "name": name, "owned": v.get(OWNED), "shares": None,
            "change": None, "new": False, "book": v.get(BOOK),
            "value": value, "basis": "report" if MARKET in v else "book",
            "day": at,
            "counted": value is not None and not (name == PRIVATE and later)})
    return sorted(out, key=lambda h: (h["counted"], h["value"] or 0),
                  reverse=True)


def total(held: list[dict]) -> float:
    return sum(h["value"] for h in held if h["counted"])


def in_cash(rows: list[dict], period: str) -> float:
    """The listed shares that the company itself counted as cash at the end
    of that quarter. The value of the business (EV) has them taken off
    already, so they must not be taken off again."""
    got = _sources(rows)
    lists = got.get(LIST, {})
    at = max((p for p in lists if p <= period), default=None)
    books = got.get(REPORT, {}).get(at, {})
    return sum(books.get(name, {}).get(BOOK) or v.get(MARKET, 0.0)
               for name, v in lists.get(at, {}).items())


def symbols(names) -> list[str]:
    return sorted({SYMBOLS[n] for n in names if n in SYMBOLS})
