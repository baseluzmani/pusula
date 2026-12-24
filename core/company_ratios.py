"""
Companies: ratios and valuation from the saved key figures. Pure logic.

A company's figures are in its reporting currency. Prices come in as US
dollars per unit held; per_unit says how many ordinary shares one unit stands
for (five for TSMC's US receipt), and fx how much of the reporting currency a
dollar buys.

Definitions, all over the last twelve months unless said
- free cash flow: operating cash flow less capex
- EBITDA: operating profit plus depreciation and amortisation
- net debt: debt less cash and short-term investments
- enterprise value (EV): market value plus net debt plus minority interests
- ROIC: operating profit after tax over average capital, which is equity,
  minority interests and net debt. Not given when capital is not positive.
- P/E: price over earnings per share as reported. Marked when profit before
  tax is more than 25% away from operating profit: gains or losses outside
  operations are then a large part of earnings.
- forward P/E: price over the forecast for the next twelve months, blended
  from this financial year and the next. PEG: that over the growth forecast
  from this year to the next, in per cent.
"""

from __future__ import annotations

from datetime import date

from core import companies as co
from core.company_figures import FIGURES, LEVEL, STRUCTURE
from core.unit_history import REVENUE, Book, growth, quarter_of

ODD = 0.25                        # P/E is marked beyond this
PER_UNIT = {"YF:TSM": 5, "YF:SHEL": 2}       # ordinary shares in one unit
MAX_TAX = 0.40


def adjust_splits(rows: list[dict]) -> list[dict]:
    """
    Put shares and EPS of older reports on today's share count.

    When a later report gives the same period with 2, 3 ... 50 times as many
    shares, the shares were split in between: everything filed up to then is
    multiplied (EPS divided) by that number.
    """
    seen: dict = {}
    splits: list[tuple] = []                     # (last filing before, times)
    for r in sorted((r for r in rows if r["unit"] == "shares"),
                    key=lambda r: r["filed"]):
        key = (r["period_end"], r["months"])
        if key in seen and seen[key][1] > 0 and not r.get("typed"):
            filed, before = seen[key]
            times = round(r["value"] / before)
            if 2 <= times <= 50 and \
                    abs(r["value"] / before / times - 1) < 0.03:
                splits.append((filed, r["filed"], times))
        seen[key] = (r["filed"], r["value"])
    if not splits:
        return rows
    # One split shows up in several pairs of reports. It happened after the
    # last "before" and ahead of the first "after" of an overlapping group.
    events: list[list] = []
    for before, after, times in sorted(splits):
        for e in events:
            if e[2] == times and before < e[1]:
                e[0], e[1] = max(e[0], before), min(e[1], after)
                break
        else:
            events.append([before, after, times])
    out = []
    for r in rows:
        factor = 1
        for before, _after, times in events:
            if r["filed"] <= before and not r.get("typed"):
                factor *= times
        if factor > 1 and r["unit"] in ("shares", "eps"):
            r = {**r, "value": r["value"] * factor if r["unit"] == "shares"
                 else r["value"] / factor}
        out.append(r)
    return out


class Figures:
    """One company's key figures over time."""

    def __init__(self, rows: list[dict], year_end_month: int = 12):
        self.book = Book(adjust_splits(rows), year_end_month)

    def periods(self) -> list[str]:
        """Quarters with revenue, newest first."""
        return self.book.periods(STRUCTURE)

    def cell(self, name: str, period: str):
        """The quarter's figure, or the balance at its end."""
        kind = FIGURES[name][1]
        if kind == "flow":
            return self.book.cell(STRUCTURE, name, REVENUE, period)
        cell = self.book._cum.get(
            (STRUCTURE, name, LEVEL, period, 0 if kind == "balance" else 3))
        if cell is None and kind == "shares":        # fourth quarter
            cell = self.book._cum.get((STRUCTURE, name, LEVEL, period, 12))
        return cell

    def value(self, name: str, period: str) -> float | None:
        cell = self.cell(name, period)
        return cell.value if cell else None

    def year(self, name: str, period: str) -> float | None:
        """Twelve months to the quarter; a balance or share count as is."""
        if FIGURES[name][1] != "flow":
            return self.value(name, period)
        # This year to date as last published, plus the end of last year. It
        # holds when earlier quarters were restated only as a sum.
        quarter = quarter_of(period, self.book.month)
        to_date = self.book._cum.get(
            (STRUCTURE, name, REVENUE, period, quarter * 3))
        if to_date is None:
            return self.book.year(STRUCTURE, name, REVENUE, period)
        back = self.book._back(period, 4)
        if any((c := self.cell(name, p)) and c.status == "typed"
               for p in back[:quarter]):
            return self.book.year(STRUCTURE, name, REVENUE, period)
        rest = [self.value(name, p) for p in back[quarter:]]
        return None if None in rest else to_date.value + sum(rest)

    def before(self, period: str) -> str:
        return self.book.year_before(period)

    # -- one column of the table --

    def column(self, period: str, twelve: bool) -> dict:
        get = self.year if twelve else self.value
        v = {name: get(name, period) for name in FIGURES}
        was = {name: get(name, self.before(period)) for name in FIGURES}
        v["free_cash"] = _minus(v["op_cash"], v["capex"])
        v["margin"] = _over(v["op_profit"], v["revenue"])
        v["net_debt"] = _minus(v["debt"], v["cash"])
        v["revenue_growth"] = growth(v["revenue"], was["revenue"])
        v["eps_growth"] = growth(v["eps"], was["eps"])
        v["cover"] = _over(v["op_profit"], v["interest"])
        v["roic"] = self.roic(period)
        v["leverage"] = self.leverage(period)
        return v

    def _capital(self, period: str) -> float | None:
        parts = [self.value(n, period) for n in ("equity", "debt", "cash")]
        if None in parts:
            return None
        return parts[0] + (self.value("minority", period) or 0) \
            + parts[1] - parts[2]

    def roic(self, period: str) -> float | None:
        profit = self.year("op_profit", period)
        pretax, tax = self.year("pretax", period), self.year("tax", period)
        now, then = self._capital(period), self._capital(self.before(period))
        if None in (profit, now) or now <= 0:
            return None
        rate = min(max(tax / pretax, 0), MAX_TAX) \
            if pretax and tax is not None and pretax > 0 else 0.25
        average = (now + then) / 2 if then and then > 0 else now
        return profit * (1 - rate) / average

    def ebitda(self, period: str) -> float | None:
        profit, da = self.year("op_profit", period), self.year("da", period)
        return None if None in (profit, da) else profit + da

    def leverage(self, period: str) -> float | None:
        debt, cash = self.value("debt", period), self.value("cash", period)
        ebitda = self.ebitda(period)
        if None in (debt, cash) or not ebitda or ebitda <= 0:
            return None
        return (debt - cash) / ebitda

    def odd_earnings(self, period: str) -> bool:
        """Much of the year's profit came from outside operations."""
        profit = self.year("op_profit", period)
        pretax = self.year("pretax", period)
        return bool(profit and pretax and profit > 0
                    and abs(pretax / profit - 1) > ODD)

    # -- at a price --

    def valuation(self, period: str, price: float | None, per_unit: int = 1,
                  fx: float = 1.0) -> dict:
        """``price``: US dollars for one unit held."""
        out = dict.fromkeys(("market", "pe", "ev_profit", "fcf_yield",
                             "payout_yield", "dividend_yield"))
        out["odd"] = self.odd_earnings(period)
        shares = self.value("shares", period)
        if not price or not shares or not fx:
            return out
        share = price * fx / per_unit
        market = share * shares
        eps = self.year("eps", period)
        profit = self.year("op_profit", period)
        debt, cash = self.value("debt", period), self.value("cash", period)
        free = _minus(self.year("op_cash", period), self.year("capex", period))
        out["market"] = market
        out["pe"] = share / eps if eps and eps > 0 else None
        if profit and profit > 0 and None not in (debt, cash):
            out["ev_profit"] = (market + debt - cash + (
                self.value("minority", period) or 0)) / profit
        out["fcf_yield"] = _over(free, market)
        dividends = self.year("dividends", period) or 0
        out["dividend_yield"] = dividends / market
        out["payout_yield"] = (
            dividends + (self.year("buybacks", period) or 0)) / market
        return out

    def forward(self, period: str, price: float | None, estimate: dict | None,
                per_unit: int = 1, fx: float = 1.0, gbpusd: float = 1.0,
                today: date | None = None) -> dict:
        """{'pe', 'peg', 'growth', 'problem'} from Yahoo's forecasts."""
        out = {"pe": None, "peg": None, "growth": None, "problem": None}
        e = estimate or {}
        now, following = e.get("eps_now"), e.get("eps_next")
        if not price or now is None or following is None:
            out["problem"] = "no forecast from Yahoo yet"
            return out
        end = date.fromisoformat(self._year_end_after(period))
        left = min(1.0, max(0.0, (end - (today or date.today())).days / 365))
        blended = left * now + (1 - left) * following
        factor = self._factor(period, blended, e.get("currency"), per_unit,
                              fx, gbpusd)
        if factor is None:
            out["problem"] = "Yahoo's forecast does not fit the company's " \
                             "own earnings, so it is left out"
            return out
        if blended > 0:
            out["pe"] = price / (blended * factor)
        out["growth"] = growth(following, now)
        if out["pe"] and out["growth"] and out["growth"] > 0:
            out["peg"] = out["pe"] / (out["growth"] * 100)
        return out

    def _year_end_after(self, period: str) -> str:
        """End of the financial year of the first quarter not reported."""
        d = date.fromisoformat(period)
        months = d.year * 12 + d.month - 1 + 3
        while months % 12 + 1 != self.book.month:
            months += 3
        return co.quarter_end_at(months)

    def _factor(self, period, eps, currency, per_unit, fx, gbpusd):
        """What turns Yahoo's EPS into US dollars per unit held.

        Yahoo is not consistent about receipts: the forecast can be per
        receipt or per ordinary share, in dollars or not. The reading that
        fits the company's own operating profit per share is taken; None if
        none does.
        """
        shares = self.value("shares", period)
        profit = self.year("op_profit", period)
        if not shares or not profit or profit <= 0 or eps <= 0:
            return 1.0 if per_unit == 1 and fx == 1.0 and \
                currency in (None, "USD") else None
        expected = profit * 0.78 / shares / fx * per_unit
        rate = {"USD": 1.0, None: 1.0, "GBP": gbpusd,
                "GBp": gbpusd / 100}.get(currency, 1 / fx)
        best = min((rate, rate * per_unit),
                   key=lambda f: abs(_ratio(eps * f, expected)))
        return best if abs(_ratio(eps * best, expected)) < 1.1 else None


def _ratio(a: float, b: float) -> float:
    from math import log
    return log(a / b)


def _minus(a, b):
    return None if a is None or b is None else a - b


def _over(a, b):
    return None if a is None or not b or b < 0 else a / b


def premium(price: float | None, local: float | None, fx: float | None,
            per_unit: int) -> float | None:
    """How much more the receipt costs than the shares behind it."""
    if not price or not local or not fx:
        return None
    return price * fx / (local * per_unit) - 1
