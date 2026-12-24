"""
Business units: the figures the pages show, from everything saved. Pure logic.

Which figure counts
-------------------
Every filing also gives last year's figures, sometimes restated. All are
stored; the one filed last is shown. Fourth quarters are rarely published:
they are the year less the first nine months, marked "calculated", and so is
any other quarter that can be worked out from year-to-date figures. Both are
taken as they stood when the later of them was published, so that a business
sold afterwards does not end up in the difference.

A structure is one set of units (see core/company_units.py). Product lines
have a structure of their own, named "<segments> | <lines>".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from core import companies as co

TOTAL = "Group"                     # the group's own figure, as a "unit"
REVENUE, PROFIT = "revenue", "profit"
SEGMENT, LINE = "segment", "line"
EXPLAINED = 0.005                   # a gap this small needs no explanation


def quarter_of(period: str, year_end_month: int) -> int:
    """1 to 4, in the company's own year."""
    end = date.fromisoformat(period)
    return (end.month - year_end_month) % 12 // 3 or 4


@dataclass
class Cell:
    value: float
    status: str = "reported"          # reported | typed | calculated
    restated_from: float | None = None
    source: str | None = None         # the reading it came from


class Book:
    """
    One company's saved figures.

    ``rows``: dicts as read() makes them, plus filed, reading (id) and typed.
    """

    def __init__(self, rows: list[dict], year_end_month: int = 12):
        self.month = year_end_month
        self._cum: dict = {}             # (structure, unit, measure, end, months)
        self._past: dict = {}            # the same: [(filed, value)], in order
        for r in sorted(rows, key=lambda r: (r["filed"], r["reading"])):
            key = (r["structure"], r["unit"], r["measure"], r["period_end"],
                   r["months"])
            old = self._cum.get(key)
            first = None
            if old:
                first = old.restated_from if old.restated_from is not None \
                    else old.value
                if abs(first - r["value"]) <= max(1, abs(first) * EXPLAINED):
                    first = None
            self._cum[key] = Cell(r["value"], "typed" if r.get("typed")
                                  else "reported", first, r["reading"])
            self._past.setdefault(key, []).append((r["filed"], r["value"]))
        self._fill()

    def _as_of(self, key: tuple, filed: str) -> float | None:
        """A figure as it stood when ``filed`` came out: a year and its first
        nine months must be on the same basis to give the fourth quarter. If
        it was only published later, that one."""
        past = self._past.get(key)
        if not past:
            return None
        then = [v for f, v in past if f <= filed]
        return then[-1] if then else past[0][1]

    # -- quarters worked out from year-to-date figures --

    def _fill(self) -> None:
        series: dict = {}
        for (s, u, m, end, months), cell in self._cum.items():
            if m not in (REVENUE, PROFIT):
                continue                     # a rate cannot be subtracted
            series.setdefault((s, u, m, self._fiscal_year(end)), {})[
                (quarter_of(end, self.month), months)] = cell
        for (s, u, m, fiscal), known in series.items():
            def key(q, months):
                return s, u, m, self._quarter_end(fiscal, q), months
            quarters = {q: c.value for (q, n), c in known.items() if n == 3}
            to_date = {q: self._past[key(q, n)][-1] for (q, n) in known
                       if n == q * 3 and q > 1}
            for _ in range(4):
                for q, (filed, whole) in to_date.items():
                    missing = [i for i in range(1, q + 1) if i not in quarters]
                    # year to date less an earlier year to date, or less the
                    # quarters already known
                    if q not in quarters and q - 1 in to_date:
                        quarters[q] = whole - self._as_of(
                            key(q - 1, (q - 1) * 3), filed)
                    elif len(missing) == 1:
                        rest = 0.0
                        for i in range(1, q + 1):
                            if i != missing[0]:
                                then = self._as_of(key(i, 3), filed)
                                rest += quarters[i] if then is None else then
                        quarters[missing[0]] = whole - rest
                    else:
                        continue
                if len(quarters) == 4:
                    break
            for q, value in quarters.items():
                if key(q, 3) not in self._cum:
                    self._cum[key(q, 3)] = Cell(value, "calculated")

    def _fiscal_year(self, end: str) -> int:
        d = date.fromisoformat(end)
        return d.year + (1 if d.month > self.month else 0)

    def _quarter_end(self, fiscal: int, quarter: int) -> str:
        months = fiscal * 12 + self.month - 1 - (4 - quarter) * 3
        return co.quarter_end_at(months)

    # -- asking --

    def structures(self, grp_mark: str | None = None) -> list[str]:
        """Segment structures, or the line structures under one of them; the
        one with the newest figures first."""
        last: dict = {}
        for (s, _u, _m, end, months) in self._cum:
            if months != 3:
                continue
            if (grp_mark is None) == (" | " in s):
                continue
            if grp_mark is not None and not s.startswith(grp_mark + " | "):
                continue
            last[s] = max(last.get(s, ""), end)
        # Two structures can share a newest quarter when it was restated; the
        # one from the later filing is the current one.
        filed = {s: max((c.source or 0) for k, c in self._cum.items()
                        if k[0] == s) for s in last}
        return sorted(last, key=lambda s: (last[s], filed[s]), reverse=True)

    def periods(self, structure: str) -> list[str]:
        """Quarters with a revenue figure, newest first."""
        return sorted({end for (s, _u, m, end, n) in self._cum
                       if s == structure and n == 3 and m == REVENUE},
                      reverse=True)

    def units(self, structure: str) -> list[str]:
        """Unit names, by size over the last four quarters they have."""
        size: dict = {}
        for (s, u, m, end, n), cell in sorted(self._cum.items(),
                                              key=lambda kv: kv[0][3],
                                              reverse=True):
            if s == structure and u != TOTAL and m == REVENUE and n == 3:
                size.setdefault(u, []).append(cell.value)
        newest = self.periods(structure)[:1]
        live = {u for u in size if newest
                and self.cell(structure, u, REVENUE, newest[0])}
        return sorted(size, key=lambda u: (u not in live, -sum(size[u][:4]), u))

    def cell(self, structure, unit, measure, period) -> Cell | None:
        return self._cum.get((structure, unit, measure, period, 3))

    def value(self, structure, unit, measure, period) -> float | None:
        cell = self.cell(structure, unit, measure, period)
        return cell.value if cell else None

    def year(self, structure, unit, measure, period) -> float | None:
        """The four quarters to ``period``; None unless all are there."""
        got = [self.value(structure, unit, measure, p)
               for p in self._back(period, 4)]
        return None if None in got else sum(got)

    def _back(self, period: str, count: int) -> list[str]:
        out, d = [], date.fromisoformat(period)
        for i in range(count):
            months = d.year * 12 + d.month - 1 - 3 * i
            out.append(co.quarter_end_at(months))
        return out

    def year_before(self, period: str) -> str:
        return self._back(period, 5)[4]

    def in_dollars(self, structure: str, usd: str) -> "Book":
        """The same figures in US dollars: each quarter at the rate implied
        by the group's own dollar revenue (measure ``usd`` of ``structure``).
        Quarters without one are left out."""
        rate = {}
        for (s, u, m, end, n), cell in self._cum.items():
            local = self.value(structure, TOTAL, REVENUE, end)
            if (s, u, m, n) == (structure, TOTAL, usd, 3) and local:
                rate[end] = cell.value / local
        out = Book([], self.month)
        out._cum = {
            key: Cell(c.value * rate[key[3]], c.status, None, c.source)
            for key, c in self._cum.items()
            if key[4] == 3 and key[3] in rate and key[2] in (REVENUE, PROFIT)}
        return out

    def has(self, structure: str, measure: str) -> bool:
        return any(s == structure and m == measure and u != TOTAL
                   for (s, u, m, _e, _n) in self._cum)

    def table(self, structure: str, period: str, twelve: bool = False) -> list[dict]:
        """
        One row per unit, then what is not allocated to a unit, then the
        group. Growth is on the same quarter last year, and over the last
        twelve months. Shares are of the units' sum, before eliminations.
        """
        get = self.year if twelve else self.value
        before = self.year_before(period)

        def row(unit):
            now, was = get(structure, unit, REVENUE, period), \
                get(structure, unit, REVENUE, before)
            profit = get(structure, unit, PROFIT, period)
            cells = [self.cell(structure, unit, m, period)
                     for m in (REVENUE, PROFIT)]
            return {"unit": unit, "revenue": now, "growth": growth(now, was),
                    "growth12": growth(
                        self.year(structure, unit, REVENUE, period),
                        self.year(structure, unit, REVENUE, before)),
                    "profit": profit,
                    "profit_growth": growth(
                        profit, get(structure, unit, PROFIT, before)),
                    "margin": profit / now if profit is not None and now
                    else None,
                    "status": {m: c.status for m, c in
                               zip((REVENUE, PROFIT), cells) if c},
                    "restated": any(c and c.status == "reported"
                                    and c.restated_from is not None
                                    for c in cells)}
        rows = [r for r in map(row, self.units(structure))
                if r["revenue"] is not None]
        rows.sort(key=lambda r: -r["revenue"])
        whole = sum(r["revenue"] for r in rows)
        for r in rows:
            r["share"] = r["revenue"] / whole if whole else None
        group = {**row(TOTAL), "share": None}
        rest = {"unit": "Not allocated", "share": None, "growth": None,
                "growth12": None, "margin": None, "profit_growth": None,
                "status": {}, "restated": False}
        for m in ("revenue", "profit"):
            known = [r[m] for r in rows if r[m] is not None]
            gap = group[m] - sum(known) if group[m] is not None and known \
                else None
            rest[m] = gap if gap is not None and abs(gap) >= 2 else None
        out = rows
        if rest["revenue"] is not None or rest["profit"] is not None:
            out = out + [rest]
        return out + [group] if group["revenue"] is not None else out


def growth(now: float | None, was: float | None) -> float | None:
    """None when there is nothing to compare, or last year was not above
    zero (a percentage would mislead)."""
    if now is None or was is None or was <= 0:
        return None
    return now / was - 1
