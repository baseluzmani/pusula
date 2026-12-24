"""
Key figures of a company, read from its reports: income statement, cash flow
and balance sheet lines, the same list for every company. Pure logic - no
Dash, no SQL, no downloads. Ratios and valuation are in
core/company_ratios.py.

US companies: the tagged data of the 10-K / 10-Q (read_tagged). Shell,
AstraZeneca and TSMC: the statements in their results document (PAGES).

Amounts are in millions of the reporting currency, EPS in units of it. Money
going out (capex, dividends, buybacks, interest) is positive. Two figures are
worked out where a company does not give them:

- operating profit of Newmont and Shell: profit before tax plus interest
- shares of TSMC: net income divided by earnings per share

Rows have the shape of core.unit_history: the figure's name is the "unit".
"""

from __future__ import annotations

import re
from datetime import date

from core import companies as co
from core import company_tables as ct
from core.unit_history import REVENUE, quarter_of

GRP, STRUCTURE = "figure", "Key figures"
LEVEL = "level"                    # cannot be added up over quarters

# name: (label, kind). flow: adds up over quarters. shares: an average.
# balance: at the quarter's end.
FIGURES = {
    "revenue": ("Revenue", "flow"),
    "op_profit": ("Operating profit", "flow"),
    "pretax": ("Profit before tax", "flow"),
    "tax": ("Tax", "flow"),
    "net_income": ("Net income", "flow"),
    "eps": ("EPS, diluted", "flow"),
    "op_cash": ("Operating cash flow", "flow"),
    "capex": ("Capex", "flow"),
    "da": ("Depreciation and amortisation", "flow"),
    "interest": ("Interest cost", "flow"),
    "dividends": ("Dividends", "flow"),
    "buybacks": ("Buybacks", "flow"),
    "shares": ("Shares, diluted (m)", "shares"),
    "cash": ("Cash and short-term investments", "balance"),
    "debt": ("Debt", "balance"),
    "minority": ("Minority interests", "balance"),
    "equity": ("Shareholders' equity", "balance"),
}
NEEDED = ("revenue", "op_profit", "net_income", "op_cash", "shares", "equity")
# What the page says about a company's figures.
NOTES = {
    "newmont": "Newmont gives no operating profit line; it is profit before "
               "tax plus interest.",
    "shell": "Shell gives no operating profit line; it is profit before tax "
             "plus interest. Its debt includes leases.",
    "astrazeneca": "Capex is property and equipment only; what AstraZeneca "
                   "pays for rights to medicines is left out.",
    "sp-global": "Net income includes Mobility until it was separated in "
                 "2026; revenue and operating profit do not.",
    "microsoft": "Capex is cash paid; equipment on finance leases is left "
                 "out.",
    "freeport": "Interest is shown by Freeport net of what it capitalises.",
}


def row(name: str, period: str, months: int, value: float) -> dict:
    kind = FIGURES[name][1]
    return {"grp": GRP, "structure": STRUCTURE, "unit": name,
            "measure": REVENUE if kind == "flow" else LEVEL,
            "period_end": period, "months": 0 if kind == "balance" else months,
            "value": round(value, 4)}


def _reading(values: dict, notes: list[str] | None = None) -> dict:
    """``values``: {(name, period, months): value}. The newest quarter must
    have what the page cannot do without."""
    rows = [row(*key, v) for key, v in values.items() if v is not None]
    if not rows:
        return {"structure": "", "rows": [], "notes": [],
                "problems": ["no statements recognised in this document"]}
    newest = max(r["period_end"] for r in rows)
    have = {r["unit"] for r in rows if r["period_end"] == newest}
    missing = [FIGURES[n][0].lower() for n in NEEDED if n not in have]
    return {"structure": STRUCTURE, "rows": rows, "notes": notes or [],
            "problems": [f"not found: {', '.join(missing)}"] if missing
            else []}


# --- tagged reports ------------------------------------------------------------

# The first tag with a figure for the period counts.
_TAGS = {
    "revenue": ("Revenues",
                "RevenueFromContractWithCustomerExcludingAssessedTax",
                "RevenueFromContractWithCustomerIncludingAssessedTax"),
    "op_profit": ("OperatingIncomeLoss",),
    "pretax": ("IncomeLossFromContinuingOperationsBeforeIncomeTaxes"
               "ExtraordinaryItemsNoncontrollingInterest",
               "IncomeLossFromContinuingOperationsBeforeIncomeTaxes"
               "MinorityInterestAndIncomeLossFromEquityMethodInvestments"),
    "tax": ("IncomeTaxExpenseBenefit",),
    "net_income": ("NetIncomeLoss", "ProfitLoss"),
    "eps": ("EarningsPerShareDiluted",),
    "op_cash": ("NetCashProvidedByUsedInOperatingActivities",
                "NetCashProvidedByUsedInOperatingActivities"
                "ContinuingOperations"),
    "capex": ("PaymentsToAcquirePropertyPlantAndEquipment",
              "PaymentsToAcquireProductiveAssets"),
    "da": ("DepreciationDepletionAndAmortization",
           "DepreciationAmortizationAndOther", "DepreciationAndAmortization",
           "DepreciationAmortizationAndAccretionNet"),
    "interest": ("InterestExpense", "InterestExpenseNonoperating",
                 "InterestExpenseDebt", "InterestIncomeExpenseNonoperatingNet",
                 "InterestIncomeExpenseNet"),
    "dividends": ("PaymentsOfDividendsCommonStock",
                  "PaymentsOfOrdinaryDividends", "PaymentsOfDividends"),
    "buybacks": ("PaymentsForRepurchaseOfCommonStock",),
    "shares": ("WeightedAverageNumberOfDilutedSharesOutstanding",),
    "_depreciation": ("Depreciation",),
    "_amortisation": ("AmortizationOfIntangibleAssets",),
    "_cash": ("CashAndCashEquivalentsAtCarryingValue",),
    "_invested": ("ShortTermInvestments", "MarketableSecuritiesCurrent",
                  "AvailableForSaleSecuritiesDebtSecuritiesCurrent"),
    "_long": ("LongTermDebtNoncurrent",
              "LongTermDebtAndCapitalLeaseObligations"),
    "_long_all": ("LongTermDebt",),
    "_short_all": ("DebtCurrent",),
    "_short_long": ("LongTermDebtCurrent",
                    "LongTermDebtAndCapitalLeaseObligationsCurrent"),
    "_short": ("ShortTermBorrowings", "CommercialPaper"),
    "_minority": ("MinorityInterest",),
    "_redeemable": ("RedeemableNoncontrollingInterestEquityCarryingAmount",),
    "equity": ("StockholdersEquity",),
}
_OUTGOING = {"capex", "interest", "dividends", "buybacks"}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _facts(xml: bytes, month: int) -> tuple[dict, dict]:
    """({(tag, period, months): value}, the same for figures given only by
    segment, added up). months is 0 at a date."""
    from defusedxml import ElementTree
    root = ElementTree.fromstring(xml)
    wanted = {t for tags in _TAGS.values() for t in tags}
    contexts = {}
    for ctx in root:
        if _local(ctx.tag) != "context":
            continue
        dims, dates = 0, {}
        for el in ctx.iter():
            kind = _local(el.tag)
            if kind in ("explicitMember", "typedMember"):
                dims += 1
            elif kind in ("startDate", "endDate", "instant"):
                dates[kind] = date.fromisoformat(el.text.strip()[:10])
        if "instant" in dates:
            when = (co.snap_period(dates["instant"], month), 0)
            # A balance in the middle of a quarter is not a quarter's end.
            if abs((date.fromisoformat(when[0])
                    - dates["instant"]).days) > 10:
                continue
        elif len(dates) == 2:
            days = (dates["endDate"] - dates["startDate"]).days
            months = next((n for low, high, n in
                           ((80, 100, 3), (170, 190, 6), (260, 285, 9),
                            (350, 380, 12)) if low <= days <= high), None)
            period = co.snap_period(dates["endDate"], month)
            if months is None or (months > 3 and
                                  quarter_of(period, month) * 3 != months):
                continue
            when = (period, months)
        else:
            continue
        contexts[ctx.get("id")] = (dims, when)
    plain, parts = {}, {}
    for el in root:
        tag, ctx = _local(el.tag), contexts.get(el.get("contextRef"))
        if tag not in wanted or not ctx:
            continue
        try:
            value = float(el.text)
        except (TypeError, ValueError):
            continue
        dims, when = ctx
        if not dims:
            plain[(tag, *when)] = value
        else:
            parts.setdefault((tag, *when), {})[el.get("contextRef")] = value
    return plain, {k: sum(v.values()) for k, v in parts.items()}


def read_tagged(xml: bytes, month: int) -> dict:
    plain, parts = _facts(xml, month)
    whens = {(p, m) for _t, p, m in plain}

    def get(name, when, source=plain):
        return next((source[(t, *when)] for t in _TAGS[name]
                     if (t, *when) in source), None)

    values, notes = {}, []
    for when in whens:
        period, months = when
        if months:
            for name, (_label, kind) in FIGURES.items():
                if kind == "balance":
                    continue
                v = get(name, when)
                if name == "capex" and v is None:
                    v = get(name, when, parts)       # Freeport: by region
                if name == "da" and v is None:
                    v = get("_depreciation", when)
                    extra = get("_amortisation", when)
                    v = v + (extra or 0) if v is not None else None
                if v is None:
                    continue
                v = v if name == "eps" else v / 1e6
                values[(name, period, months)] = \
                    abs(v) if name in _OUTGOING else v
            pretax = values.get(("pretax", *when))
            if ("op_profit", *when) not in values and pretax is not None:
                values[("op_profit", *when)] = \
                    pretax + values.get(("interest", *when), 0)
        else:
            cash = get("_cash", when)
            if cash is not None:
                values[("cash", period, 0)] = \
                    (cash + (get("_invested", when) or 0)) / 1e6
            debt = _debt(lambda n: get(n, when))
            if debt is not None:
                values[("debt", period, 0)] = debt / 1e6
            equity = get("equity", when)
            if equity is not None:
                values[("equity", period, 0)] = equity / 1e6
                values[("minority", period, 0)] = (
                    (get("_minority", when) or 0)
                    + (get("_redeemable", when) or 0)) / 1e6
    # A comparison date that has equity only (from the equity statement) has
    # no cash or debt; it is still useful for returns, so it stays.
    return _reading(values, notes)


def _debt(get) -> float | None:
    """Long-term, its current part, and short-term borrowing."""
    current = get("_short_long") or 0
    short = get("_short_all")
    if short is None:
        short = current + (get("_short") or 0)
    long = get("_long")
    if long is None:
        whole = get("_long_all")
        long = whole - current if whole is not None else None
    if long is None:
        return short or None
    return long + short


# --- statements in a page ---------------------------------------------------------

def _find(rows, columns, pattern) -> dict:
    """{period: value} of the first row whose name matches."""
    for cells in rows:
        if re.match(pattern, ct._label(cells), re.I) and ct._numbers(cells):
            return {p: v for head, p in columns
                    if (v := ct._at(cells, head)) is not None}
    return {}


def _put(values: dict, name: str, found: dict, scale: float = 1) -> None:
    for (period, months), v in found.items():
        v = abs(v) if name in _OUTGOING or name == "debt" else v
        values.setdefault((name, period, months), v / scale)


def _dates(rows) -> tuple[list, int]:
    """Balance sheet columns: [(cell, (period, 0))]."""
    for i, cells in enumerate(rows[:6]):
        found = []
        for cell in cells:
            text = cell[2].replace(",", "")
            m = re.search(r"([A-Za-z]{3,9}) (\d{1,2}) (20\d\d)|"
                          r"(\d{1,2}) ([A-Za-z]{3,9}) (20\d\d)", text)
            if not m:
                continue
            word = (m[1] or m[5]).lower()
            month = next((n for full, n in ct.MONTHS.items()
                          if full.startswith(word[:3])), None)
            if month:
                found.append((cell, (ct._end(int(m[3] or m[6]), month), 0)))
        if len(found) >= 2:
            return found, i + 1
    return [], 0


def shell(page: str) -> dict:
    values: dict = {}
    income = {"revenue": r"Revenue\s*\d*$", "interest": r"Interest expense",
              "pretax": r"Income/?\(?(loss)?\)? before taxation",
              "tax": r"Taxation charge",
              "net_income": r"Income/?\(?(loss)?\)? attributable to Shell",
              "eps": r"Diluted earnings per share \(\$\)",
              "da": r"Depreciation, depletion"}
    flows = {"op_cash": r"Cash flow from operating activities",
             "capex": r"Capital expenditure",
             "dividends": r"[–-]? ?Shell plc shareholders",
             "buybacks": r"Repurchases of shares"}
    for wanted, lines in (
            ((r"Quarters", r"before taxation", r"Taxation",
              r"Diluted earnings per share"), income),
            ((r"Quarters", r"Cash flow from operating activities",
              r"Repurchases of shares"), flows),
            ((r"Quarters", r"Diluted earnings per share \(million\)"),
             {"shares": r"Diluted earnings per share \(million\)"})):
        for rows in ct.grids(page, *wanted):
            columns, first = ct._columns(rows)
            if not columns:
                continue
            for name, pattern in lines.items():
                _put(values, name, _find(rows[first:], columns, pattern))
            break
    for (name, p, m), v in list(values.items()):
        if name == "pretax" and ("interest", p, m) in values:
            values[("op_profit", p, m)] = v + values[("interest", p, m)]
    for rows in ct.grids(page, r"Total assets", r"Debt",
                         r"Non-controlling interest"):
        columns, first = _dates(rows)
        if not columns:
            continue
        debt: dict = {}
        for cells in rows[first:]:
            if re.match(r"Debt\s*\d*$", ct._label(cells)):
                for head, p in columns:
                    debt[p] = debt.get(p, 0) + (ct._at(cells, head) or 0)
        _put(values, "debt", debt)
        for name, pattern in (
                ("cash", r"Cash and cash equivalents"),
                ("equity", r"Equity attributable to Shell"),
                ("minority", r"Non-controlling interest")):
            _put(values, name, _find(rows[first:], columns, pattern))
        break
    return _reading(values)


def _spoken(page_rows) -> tuple[list, int]:
    """AstraZeneca's columns: 'For the nine months ended 30 September' over
    '2026 $m' and '2025 $m', or 'Q1 2025 $m' and 'Q1 2024 $m'."""
    span, years, text = None, [], ""
    for i, cells in enumerate(page_rows[:5]):
        named = [(c, p) for c in cells
                 if len(c[2]) < 14 and (p := ct._period(c[2]))]
        if len(named) >= 2:
            return named, i + 1
        text += " " + " ".join(t for *_x, t in cells).lower()
        if span is None and (m := re.search(
                r"(quarter|three months|half year|six months|nine months|"
                r"twelve months|year)\s+ended\s+\d{1,2}\s+([a-z]+)", text)):
            months = {"quarter": 3, "three months": 3, "half year": 6,
                      "six months": 6, "nine months": 9,
                      "twelve months": 12, "year": 12}[m[1]]
            span = months, ct.MONTHS.get(m[2])
        years = [(c, int(y[0])) for c in cells
                 if (y := re.search(r"20\d\d", c[2]))
                 and len(c[2]) < 12] or years
        if span and span[1] and len(years) >= 2:
            return [(c, (ct._end(y, span[1]), span[0]))
                    for c, y in years], i + 1
    return [], 0


def astrazeneca(page: str) -> dict:
    values: dict = {}
    income = {"revenue": r"Total Revenue", "op_profit": r"Operating profit",
              "interest": r"Finance expense", "pretax": r"Profit before tax",
              "tax": r"Taxation",
              "eps": r"Diluted earnings per", "shares":
              r"Diluted weighted average"}
    flows = {"da": r"Depreciation, amortisation",
             "op_cash": r"Net cash inflow from operating",
             "capex": r"Purchase of property, plant",
             "dividends": r"Dividends paid",
             "buybacks": r"(Repurchase of|Payments to acquire own) shares"}
    for rows in ct.grids(page, r"Finance expense", r"Diluted earnings per",
                         r"Profit before tax", strips=True):
        columns, first = _spoken(rows)
        if not columns:
            continue
        body = rows[first:]
        for name, pattern in income.items():
            _put(values, name, _find(body, columns, pattern))
        # "Owners of the Parent" comes twice; the first is the profit.
        for i, cells in enumerate(body):
            if re.match(r"Profit attributable to", ct._label(cells)):
                _put(values, "net_income", _find(body[i:], columns,
                                                 r"Owners of the Parent"))
                break
    for (name, p, m), v in list(values.items()):
        if name == "tax":
            values[(name, p, m)] = -v        # shown as a deduction
    for rows in ct.grids(page, r"Net cash inflow from operating",
                         r"Purchase of property", r"Dividends paid",
                         strips=True):
        columns, first = _spoken(rows)
        if columns:
            for name, pattern in flows.items():
                _put(values, name, _find(rows[first:], columns, pattern))
    for rows in ct.grids(page, r"Total assets", r"Interest-bearing loans",
                         r"Non-controlling interests"):
        columns, first = _dates(rows)
        if not columns:
            continue
        body, debt = rows[first:], {}
        for cells in body:
            if re.match(r"Interest-bearing loans", ct._label(cells)):
                for head, p in columns:
                    debt[p] = debt.get(p, 0) + abs(ct._at(cells, head) or 0)
        _put(values, "debt", debt)
        at = next((i for i, c in enumerate(body)
                   if re.match(r"Current assets", ct._label(c))), 0)
        cash = _find(body[at:], columns, r"Cash and cash equivalents")
        other = _find(body[at:], columns, r"Other investments")
        _put(values, "cash", {p: v + other.get(p, 0)
                              for p, v in cash.items()})
        minority = _find(body, columns, r"Non-controlling interests")
        _put(values, "minority", minority)
        _put(values, "equity", _find(body, columns,
                                     r"Capital and reserves attributable"))
        # Its line has no name in the reports to 2024: the total less the
        # part of others.
        _put(values, "equity", {
            p: v - minority[p] for p, v in
            _find(body, columns, r"Total equity").items() if p in minority})
        break
    return _reading(values)


def tsmc(page: str) -> dict:
    values: dict = {}

    def table(periods, rows, lines, scale=1000.0):
        """Rows have an amount per period, and a percentage after each in
        the statements."""
        for name, pattern in lines.items():
            if any(k[0] == name and k[1:] == periods[0] for k in values):
                continue
            for cells in rows:
                nums = ct._numbers(cells)
                if not re.match(pattern, ct._label(cells), re.I) or \
                        len(nums) not in (len(periods), 2 * len(periods)):
                    continue
                step = len(nums) // len(periods)
                _put(values, name, dict(zip(periods, nums[::step])),
                     1 if name == "eps" else scale)
                break

    # The year-end report says so on its cover only, not over each statement.
    annual = bool(re.search(r"for the years ended december 31",
                            ct._plain(page[:400_000])[:2000], re.I))
    whole = max([v for rows in ct.grids(page, r"NET REVENUE",
                                        r"INCOME FROM OPERATIONS")
                 for c in rows for v in ct._numbers(c)], default=0)
    scale = 1000.0 if whole > 5e7 else 1.0        # thousands, or millions
    for wanted, lines in (
            ((r"NET REVENUE", r"INCOME FROM OPERATIONS", r"INCOME TAX"),
             {"revenue": r"NET REVENUE", "op_profit": r"INCOME FROM OPER",
              "interest": r"Finance costs", "pretax": r"INCOME BEFORE INCOME",
              "tax": r"INCOME TAX EXPENSE"}),
            ((r"NET INCOME ATTRIBUTABLE TO", r"Diluted earnings per share"),
             {"net_income": r"Shareholders of the parent",
              "eps": r"Diluted earnings per share"}),
            ((r"CASH FLOWS FROM OPERATING",),
             {"da": r"Depreciation expense",
              "op_cash": r"Net cash generated by operating"}),
            ((r"Acquisitions of", r"Cash dividends",
              r"FINANCING ACTIVITIES"),
             {"capex": r"Property, plant and equipment",
              "dividends": r"Cash dividends"})):
        for rows in ct.grids(page, *wanted):
            periods = ct._tsm_periods(rows, annual)
            if periods:
                table(periods, rows, lines, scale)
                if "da" in lines:
                    extra: dict = {}
                    for cells in rows:
                        nums = ct._numbers(cells)
                        if ct._label(cells).startswith("Amortization") and \
                                len(nums) == len(periods):
                            extra = dict(zip(periods, nums))
                            break
                    for (p, m), v in extra.items():
                        if ("da", p, m) in values:
                            values[("da", p, m)] += v / scale
                break
    for (name, p, m), v in list(values.items()):
        eps = values.get(("eps", p, m))
        if name == "net_income" and eps:
            values[("shares", p, m)] = v / eps
    for rows in ct.grids(page, r"TOTAL", r"Bonds payable",
                         r"Cash and cash equivalents"):
        columns, first = _dates(rows)
        if not columns:
            continue
        periods, body = [p for _h, p in columns], rows[first:]

        def add(name, patterns, end=None):
            total: dict = {}
            for pattern in patterns:
                for cells in body:
                    if end and re.match(end, ct._label(cells), re.I):
                        break
                    nums = ct._numbers(cells)
                    if re.match(pattern, ct._label(cells), re.I) and \
                            len(nums) >= 2 * len(periods):
                        for p, v in zip(periods, nums[::2]):
                            total[p] = total.get(p, 0) + v
                        break
            _put(values, name, total, scale)
        add("cash", (r"Cash and cash equivalents",
                     r"Financial assets at fair value through profit",
                     r"Financial assets at fair value through other",
                     r"Financial assets at amortized cost"),
            end="NONCURRENT ASSETS")
        add("debt", (r"Short-term loans", r"Long-term liabilities - current",
                     r"Bonds payable", r"Long-term bank loans"))
        add("equity", (r"Equity attributable to shareholders of the parent",))
        add("minority", (r"NON\s*-?\s*CONTROLLING INTERESTS",))
        break
    return _reading(values)


PAGES = {"shell": shell, "astrazeneca": astrazeneca, "tsmc": tsmc}
