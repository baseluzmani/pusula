"""
Business units from the tables of a results document, for the companies whose
filings carry no usable tagged data. Pure logic - no Dash, no SQL, no
downloads. Returns the same as core.company_units.read().

Freeport      results release: the segment table, twelve fixed columns
Shell         full results: revenue by segment (segments across since 2025,
              down the side before) and Adjusted Earnings from the table of
              each segment
AstraZeneca   full results: total revenue by therapy area, and by medicine
TSMC          quarterly financial report: revenue by platform, and wafer
              revenue by chip generation; US dollar revenue from the release

Every reader checks its units against the company's own total. A table that
is not found, or does not add up, becomes a problem to look at.
"""

from __future__ import annotations

import html as htmllib
import re
from calendar import monthrange

from core.unit_history import LINE, PROFIT, REVENUE, SEGMENT, TOTAL

# When these readers last learned a new layout. Reports read before this with
# something wrong are read once more by the next check.
CHANGED = "2026-12-24T13:00:00"

CER = "cer"                  # growth at constant exchange rates, a fraction
USD = "usd"                  # group revenue in US dollars, as published

MONTHS = {m: i + 1 for i, m in enumerate(
    "january february march april may june july august september october "
    "november december".split())}
SPANS = {"three months": 3, "quarters": 3, "six months": 6, "half year": 6,
         "nine months": 9, "full year": 12, "twelve months": 12,
         "years ended": 12, "year ended": 12}


# --- tables of a page ----------------------------------------------------------

def _tables(page: str) -> list[str]:
    """The HTML of every innermost table. Reports run to 20 MB, so tables are
    cut out as text first and only the wanted ones are parsed."""
    return [fragment for _start, fragment in _cut(page)]


def _cut(page: str) -> list[tuple[int, str]]:
    out, start = [], None
    for m in re.finditer(r"<(/?)table\b", page, re.I):
        if not m[1]:
            start = m.start()
        elif start is not None:
            out.append((start, page[start:m.start()]))
            start = None
    return out


def _plain(fragment: str) -> str:
    text = htmllib.unescape(re.sub(r"<[^>]*>", " ", fragment))
    return " ".join(text.split())


def titled(page: str, *patterns: str) -> list[tuple[str, list]]:
    """grids(), each with the last words printed above the table."""
    out = []
    for start, fragment in _cut(page):
        text = _plain(fragment)
        if all(re.search(p, text) for p in patterns):
            above = re.sub(r"^[^<>]*>", "", page[max(0, start - 9000):start])
            out.append((_plain(above)[-120:], _rows(fragment)))
    return out


def _rows(fragment: str) -> list[list[tuple]]:
    """Rows of (first column, last column, text); blank cells left out."""
    from bs4 import BeautifulSoup
    rows = []
    for tr in BeautifulSoup(fragment, "html.parser").find_all("tr"):
        cells, col = [], 0
        for td in tr.find_all(["td", "th"]):
            try:
                span = max(1, int(td.get("colspan") or 1))
            except ValueError:
                span = 1
            words = " ".join(td.get_text(" ").split())
            if words:
                cells.append((col, col + span - 1, words))
            col += span
        if cells:
            rows.append(cells)
    return rows


def grids(page: str, *patterns: str,
          strips: bool = False) -> list[list[list[tuple]]]:
    """Tables whose text matches every pattern, as _rows(). ``strips``: a
    table without a year gets the headings from the small tables above it."""
    out, fragments = [], _tables(page)
    for i, fragment in enumerate(fragments):
        text = _plain(fragment)
        if not all(re.search(p, text) for p in patterns):
            continue
        rows = _rows(fragment)
        if strips and not any(_YEAR.search(t) for cells in rows[:5]
                              for *_x, t in cells):
            rows = _headings(fragments[max(0, i - 3):i], rows) + rows
        out.append(rows)
    return out


_YEAR = re.compile(r"\b20\d\d\b")


def _headings(above: list[str], rows: list) -> list:
    """AstraZeneca puts the periods of some tables in a table of their own
    just above ('Q1 2024', then '% Change'). Looks back over tables without
    figures to the one with a year; [] if there is none."""
    found = []
    for fragment in reversed(above):
        strip = _rows(fragment) if len(_plain(fragment)) < 300 else []
        if any(n < 2000 or n > 2099 or n % 1 for c in strip
               for n in _numbers(c)) or not strip:
            return []
        found = strip + found
        if any(_YEAR.search(t) for c in strip for *_x, t in c):
            break
    else:
        return []
    # years stand over the figures in order, whatever the cell widths
    under = next((at for cells in rows if (at := [
        (a, b) for a, b, t in cells if number(t) is not None])), [])
    out = []
    for cells in found:
        years = [c for c in cells if re.match(r"20\d\d\b", c[2])]
        if years and len(years) == len(under):
            place = dict(zip(years, under))
            cells = [(*place[c], c[2]) if c in place else c for c in cells]
        out.append(cells)
    return out


def number(text: str) -> float | None:
    """'(1,234)' -> -1234; a dash -> 0; anything else, a percentage or a
    footnote letter included, -> None."""
    t = re.sub(r"[\s$]|NT", "", text).replace("\u2212", "-")
    if t in ("-", "—", "–"):
        return 0.0
    if not re.fullmatch(r"\(?-?\d[\d,]*(\.\d+)?\)?", t):
        return None
    value = float(re.sub(r"[(),]", "", t))
    return -value if t.startswith("(") else value


def _label(cells: list[tuple]) -> str:
    """The row's name: its first cell with two letters in it ("R&I" too; a
    single one is a footnote)."""
    return next((t for _a, _b, t in cells
                 if re.search(r"[A-Za-z].*[A-Za-z]", t)), "")


def _numbers(cells: list[tuple]) -> list[float]:
    return [v for _a, _b, t in cells if (v := number(t)) is not None]


def _at(cells: list[tuple], head: tuple) -> float | None:
    """The number under a header cell."""
    for a, b, t in cells:
        if a <= head[1] and b >= head[0] and (v := number(t)) is not None:
            return v
    return None


def _end(year: int, month: int) -> str:
    return f"{year}-{month:02d}-{monthrange(year, month)[1]}"


def _period(text: str) -> tuple[str, int] | None:
    """'Q3 2026', 'Nine months 2026', '9M 2026', 'Three Months Ended
    September 30, 2026' -> (period end, months)."""
    t = " ".join(text.lower().replace(",", " ").split())
    if m := re.search(r"\bq([1-4]) (20\d\d)\b", t):
        return _end(int(m[2]), int(m[1]) * 3), 3
    if m := re.search(r"\b(9m|h1|fy) (20\d\d)\b", t):
        months = {"9m": 9, "h1": 6, "fy": 12}[m[1]]
        return _end(int(m[2]), months), months
    months = next((n for s, n in SPANS.items() if s in t), None)
    if months and (m := re.search(r"\b([a-z]+) \d{1,2} (20\d\d)\b", t)) \
            and m[1] in MONTHS:
        return _end(int(m[2]), MONTHS[m[1]]), months
    if months and months > 3 and (m := re.search(r"\b(20\d\d)\b", t)):
        return _end(int(m[1]), months), months
    return None


# --- putting a reading together ------------------------------------------------

class _Reading:
    """Collects figures and checks each table against its total."""

    def __init__(self):
        self.rows, self.problems, self.notes = [], [], []
        self._seen: set = set()

    def add(self, grp, structure, measure, when, units: dict,
            total: float | None, slack: float) -> bool:
        """Units and total of one period. False if they do not add up; lines
        are then left out, segments kept with a problem. The first table to
        give a period wins."""
        key = (structure, measure, when)
        if key in self._seen or not units:
            return True
        period, months = when
        good = total is not None and abs(sum(units.values()) - total) <= slack
        if not good and grp == LINE:
            return False
        self._seen.add(key)
        if not good:
            shown = "no total found" if total is None else \
                f"units add up to {sum(units.values()):,.0f} against " \
                f"{total:,.0f}"
            self.problems.append(f"{period} ({months} months) {measure}: "
                                 + shown)
        everything = dict(units)
        everything.pop(None, None)       # known, but kept outside the units
        if total is not None:
            everything[TOTAL] = total
        self.plain(grp, structure, measure, when, everything)
        return good

    def plain(self, grp, structure, measure, when, values: dict) -> None:
        self.rows += [{"grp": grp, "structure": structure, "unit": unit,
                       "measure": measure, "period_end": when[0],
                       "months": when[1], "value": round(value, 4)}
                      for unit, value in values.items() if value is not None]

    def result(self, structure: str, needs: tuple = (REVENUE,)) -> dict:
        have = {r["measure"] for r in self.rows if r["grp"] == SEGMENT}
        for measure in needs:
            if measure not in have:
                self.problems.insert(0, f"no {measure} by unit found in this "
                                        "document")
        return {"structure": structure if self.rows else "",
                "rows": self.rows, "problems": self.problems,
                "notes": self.notes}


# --- Freeport ------------------------------------------------------------------

# Columns: Morenci, other, total US | Cerro Verde, other, total South America |
# Indonesia | molybdenum | rod | Atlantic | corporate | group
_FCX = {"US copper mines": 2, "South America": 5, "Indonesia": 6,
        "Molybdenum mines": 7, "US rod and refining": 8, "Atlantic Copper": 9}
_FCX_OUTSIDE, _FCX_TOTAL = 10, 11
FCX_STRUCTURE = "Mines and processing"


def freeport(page: str) -> dict:
    """Sales include those to other parts of the group: the US mines sell
    almost everything to Freeport's own rod mills and smelter."""
    out = _Reading()
    for rows in grids(page, "Morenci", "Unaffiliated customers",
                      "Operating income", "Rod"):
        when, outside = None, None
        for cells in rows:
            label, values = _label(cells), _numbers(cells)
            if (got := _period(" ".join(t for *_x, t in cells))) \
                    and len(values) < 12:
                when, outside = got, None
                continue
            if when is None or len(values) != 12:
                continue
            if label.startswith("Unaffiliated customers"):
                outside = values
                continue
            if label.startswith("Intersegment") and outside:
                values = [a + b for a, b in zip(outside, values)]
                measure = REVENUE
            elif label.startswith("Operating income"):
                measure = PROFIT
            else:
                continue
            # the subtotals show that the columns are the expected ones
            if abs(values[0] + values[1] - values[2]) > 2 or \
                    abs(values[3] + values[4] - values[5]) > 2:
                out.problems.append(f"{when[0]} {measure}: the columns are "
                                    "not the expected ones")
                continue
            units = {u: values[i] for u, i in _FCX.items()}
            out.add(SEGMENT, FCX_STRUCTURE, measure, when,
                    {**units, None: values[_FCX_OUTSIDE]},
                    values[_FCX_TOTAL], 3)
    return out.result(FCX_STRUCTURE, (REVENUE, PROFIT))


# --- Shell ---------------------------------------------------------------------

SHELL_STRUCTURE = "Segments"
_SHELL = ("Integrated Gas", "Upstream", "Marketing", "Chemicals and Products",
          "Renewables and Energy Solutions", "Corporate")


def _shell_unit(text: str) -> str | None:
    t = re.sub(r"[\d*¹²³]+$", "", " ".join(text.split())).strip().lower()
    return next((s for s in _SHELL if t == s.lower()), None)


def _columns(rows: list) -> tuple[list[tuple], int]:
    """Period columns of a table that has quarters on the left, names in the
    middle and the year to date on the right: ([(header cell, period)],
    number of header rows)."""
    months, found = None, []
    for i, cells in enumerate(rows[:8]):
        text = " ".join(t for *_x, t in cells).lower()
        months = next((n for s, n in SPANS.items()
                       if s in text and n > 3), months)
        found = []
        for cell in cells:
            got = _period(cell[2])
            if got is None and months and re.fullmatch(r"20\d\d", cell[2]):
                got = (_end(int(cell[2]), months), months)
            if got:
                found.append((cell, got))
        if len(found) >= 2:
            return found, i + 1
    return [], 0


def shell(page: str) -> dict:
    out = _Reading()
    # Revenue, segments across: one table per period.
    for rows in grids(page, r"Integrated Gas", r"Third-party", r"Inter-segment"):
        heads = next((c for c in rows if sum(
            1 for *_x, t in c if _shell_unit(t)) >= 6), None)
        if heads is None:
            continue
        when = next((p for c in rows[:rows.index(heads)]
                     for *_x, t in c if (p := _period(t))), None)
        third = next((c for c in rows if _label(c).startswith("Third-party")
                      and _numbers(c)), None)
        inner = next((c for c in rows if _label(c).startswith("Inter-segment")
                      and _numbers(c)), None)
        if not (when and third and inner):
            continue
        outside, inside, total = {}, {}, None
        for head in heads:
            unit = _shell_unit(head[2])
            if unit:
                outside[unit] = _at(third, head) or 0
                inside[unit] = _at(inner, head) or 0
            elif head[2] == "Total":
                total = _at(third, head)
        _shell_revenue(out, when, outside, inside, total)

    # Revenue, segments down the side (to 2024): one table, all periods.
    for rows in grids(page, r"Integrated Gas", r"Third-party revenue",
                      r"Quarters", r"Inter-segment"):
        columns, first = _columns(rows)
        if not columns:
            continue
        block, outside, inside, totals = None, {}, {}, {}
        for cells in rows[first:]:
            label = _label(cells)
            low = label.lower()
            if low.startswith("total third-party"):
                totals = {p: _at(cells, h) for h, p in columns}
                block = None
            elif low.startswith("third-party"):
                block = outside
            elif low.startswith("inter-segment"):
                block = inside
            elif (unit := _shell_unit(label)) and block is not None \
                    and unit not in block:
                block[unit] = {p: _at(cells, h) or 0 for h, p in columns}
            elif block is inside and inside:
                break                            # the next part of the table
        for _h, p in columns:
            if len(outside) == 6 and len(inside) == 6:
                _shell_revenue(out, p, {u: v[p] for u, v in outside.items()},
                               {u: v[p] for u, v in inside.items()},
                               totals.get(p))

    # Adjusted Earnings: the table of each segment, and the summary.
    earned: dict = {}
    for above, rows in titled(page, r"Quarters", r"Adjusted Earnings"):
        columns, first = _columns(rows)
        if not columns:
            continue
        title = " ".join(t for c in rows[:first] for *_x, t in c)
        title = re.sub(r"^.*PERFORMANCE BY SEGMENT\s*", "", title)
        name = next((s for s in _SHELL
                     if title.lower().startswith(s.lower())), None)
        if name is None:                # to 2025 the name is above the table
            name = next((s for s in _SHELL
                         if above.lower().endswith(s.lower())), None)
        if name is None and re.search(r"SUMMARY OF UNAUDITED RESULTS|"
                                      r"^Quarters", title, re.I):
            name = TOTAL
        if name is None or name in earned:
            continue
        for cells in rows[first:]:
            if re.match(r"Adjusted Earnings\d*$", _label(cells)):
                earned[name] = {p: v for h, p in columns
                                if (v := _at(cells, h)) is not None}
                break
    for p in earned.get(TOTAL, {}):
        units = {s: earned[s][p] for s in _SHELL if p in earned.get(s, {})}
        total = earned[TOTAL][p]
        # The parts include minority shareholders' profit, the headline
        # figure does not: up to about $150m a quarter.
        slack = max(150 * p[1] / 3, abs(total) * 0.03)
        if len(units) == 6:
            units[None] = units.pop("Corporate")
            out.add(SEGMENT, SHELL_STRUCTURE, PROFIT, p, units, total, slack)
    return out.result(SHELL_STRUCTURE, (REVENUE, PROFIT))


def _shell_revenue(out: _Reading, when, outside: dict, inside: dict,
                   total) -> None:
    """Sales include those to other segments, which come off in ``None``."""
    units = {u: outside[u] + inside[u] for u in outside if u != "Corporate"}
    units[None] = outside.get("Corporate", 0) - sum(
        v for u, v in inside.items() if u != "Corporate")
    out.add(SEGMENT, SHELL_STRUCTURE, REVENUE, when, units, total, 5)


# --- AstraZeneca ---------------------------------------------------------------

AZN_STRUCTURE = "Therapy areas"
_AZN = {"Oncology": r"oncology",
        "Cardiovascular, Renal & Metabolism":
            r"cvrm|cardiovascular, renal (&|and) metabolism",
        "Respiratory & Immunology": r"r&i|respiratory (&|and) immunology",
        "Infectious Disease":
            r"v&i|id|infectious disease|vaccines (&|and) immune therapies",
        "Rare Disease": r"rare disease",
        "Other Medicines": r"other medicines"}
_AZN_TOTAL = r"(total|product) revenue|total( medicines)?"


def _azn_name(label: str) -> str:
    """'- BioPharmaceuticals: V&I*' -> 'V&I'."""
    t = re.sub(r"^[\s\-–—‒]+", "", label)
    t = re.sub(r"^biopharmaceuticals:\s*", "", t, flags=re.I)
    return re.sub(r"\s*(\[\d+\]|\*|(?<=[a-z])\d)+$", "", t).strip()


def _azn_area(name: str) -> str | None:
    t = re.sub(r"\s+(pr|product revenue|total revenue)$", "", name.lower())
    return next((unit for unit, p in _AZN.items() if re.fullmatch(p, t)), None)


def _azn_columns(rows: list) -> list[tuple]:
    """[(period, amount header, constant-currency header)]"""
    for i, cells in enumerate(rows[:6]):
        amounts = [c for c in cells if c[2].replace(" ", "") in ("$m", "$M")]
        rates = [c for c in cells if c[2].upper().startswith("CER")]
        periods = [p for r in rows[:i + 1] for *_x, t in r
                   if (p := _period(t))]
        if amounts and len(amounts) == len(periods) == len(rates):
            return list(zip(periods, amounts, rates))
    return []


def _percent(cells: list[tuple], head: tuple) -> float | None:
    value = _at(cells, head)
    return None if value is None else value / 100


def astrazeneca(page: str) -> dict:
    out = _Reading()
    wanted = (r"Oncology", r"Rare Disease", r"CER", r"% ?Total")
    for rows in grids(page, *wanted, strips=True):
        columns = _azn_columns(rows)
        if not columns or any("Tagrisso" in t for c in rows for *_x, t in c):
            continue
        areas, total = {}, None
        for cells in rows:
            name = _azn_name(_label(cells))
            if (area := _azn_area(name)) and area not in areas \
                    and _numbers(cells):
                areas[area] = cells
            elif re.fullmatch(_AZN_TOTAL, name.lower()) and _numbers(cells):
                total = cells
                break
        if len(areas) < 6 or total is None:
            continue
        for when, amount, rate in columns:
            out.add(SEGMENT, AZN_STRUCTURE, REVENUE, when,
                    {u: _at(c, amount) or 0 for u, c in areas.items()},
                    _at(total, amount), 5)
            if when[1] == 3:
                out.plain(SEGMENT, AZN_STRUCTURE, CER, when, {
                    **{u: _percent(c, rate) for u, c in areas.items()},
                    TOTAL: _percent(total, rate)})
        break
    for rows in grids(page, *wanted, r"Tagrisso", r"Farxiga", strips=True):
        columns = _azn_columns(rows)
        if not columns:
            continue
        medicines, total, basis = {}, None, ""
        for cells in rows:
            name = _azn_name(_label(cells))
            if not name or not _numbers(cells):
                continue
            if re.fullmatch(_AZN_TOTAL, name.lower()):
                total = cells
                basis = "product revenue" if "product" in name.lower() \
                    else "total revenue"
                break
            if _azn_area(name) or name.lower() == "biopharmaceuticals":
                if _azn_area(name) == "Other Medicines":
                    medicines["Other medicines"] = cells
                continue
            name = {"Other V&I": "Other infectious disease",
                    "Other ID": "Other infectious disease"}.get(name, name)
            medicines.setdefault(name[:1].upper() + name[1:], cells)
        if total is None or len(medicines) < 15:
            continue
        # "Other Medicines" is a subtotal in the years that name what is in it.
        when, amount, _rate = columns[0]
        gap = sum(_at(c, amount) or 0 for c in medicines.values()) \
            - (_at(total, amount) or 0)
        rest = medicines.get("Other medicines")
        if rest and gap > 25 and abs(gap - (_at(rest, amount) or 0)) <= 25:
            del medicines["Other medicines"]
        structure = f"{AZN_STRUCTURE} | Medicines, {basis}"
        ok = True
        for when, amount, rate in columns:
            good = out.add(LINE, structure, REVENUE, when,
                           {m: _at(c, amount) or 0
                            for m, c in medicines.items()},
                           _at(total, amount), 25)
            ok = ok and good
            if good and when[1] == 3:
                out.plain(LINE, structure, CER, when, {
                    **{m: _percent(c, rate) for m, c in medicines.items()},
                    TOTAL: _percent(total, rate)})
        if not ok:
            out.notes.append("medicines: do not add up, left out")
        break
    return out.result(AZN_STRUCTURE)


# --- TSMC ----------------------------------------------------------------------

TSM_STRUCTURE = "Platforms"
TSM_LINES = f"{TSM_STRUCTURE} | Chip generations"
_TSM = ("High Performance Computing", "Smartphone", "Internet of Things",
        "Automotive", "Digital Consumer Electronics", "Others")


def _generation(label: str) -> str | None:
    if "micron" in label.lower():
        return "90 nm and older"
    m = re.match(r"(\d+)(/\d+)?-nanometer", label)
    if not m:
        return None
    return "90 nm and older" if int(m[1]) >= 90 else f"{m[1]}{m[2] or ''} nm"


def _tsm_periods(rows: list, annual: bool = False) -> list[tuple]:
    """Periods in column order: one or two spans, each with its years.
    ``annual``: a table that gives only years is for full years."""
    spans, years = [], []
    for cells in rows[:8]:
        for *_x, t in cells:
            low = re.sub(r"^for the ", "", " ".join(t.lower().split()))
            m = re.fullmatch(r"(three|six|nine) months ended ([a-z]+) \d+,?|"
                             r"(years?) ended ([a-z]+) \d+,?", low)
            if m:
                months = {"three": 3, "six": 6, "nine": 9}.get(m[1], 12)
                spans.append((months, MONTHS[m[2] or m[4]]))
            elif re.fullmatch(r"20\d\d", t):
                years.append(int(t))
    if annual and not spans:
        spans = [(12, 12)]
    if not spans or not years or len(years) % len(spans):
        return []
    each = len(years) // len(spans)
    return [(_end(y, spans[i // each][1]), spans[i // each][0])
            for i, y in enumerate(years)]


def tsmc(page: str) -> dict:
    out = _Reading()
    for structure, grp, name_of, marker in (
            (TSM_STRUCTURE, SEGMENT,
             lambda s: next((p for p in _TSM if s == p), None),
             (r"High Performance Computing", r"Internet of Things")),
            (TSM_LINES, LINE, _generation, (r"\d-nanometer", r"micron"))):
        for rows in grids(page, *marker):
            periods = _tsm_periods(rows)
            units, total = {}, None
            for cells in rows:
                label, values = _label(cells), _numbers(cells)
                if not periods or len(values) != len(periods):
                    continue
                if unit := name_of(label):
                    known = units.get(unit, [0] * len(values))
                    units[unit] = [a + b for a, b in zip(known, values)]
                elif units and (not label or
                                re.match(r"(NT|total|wafer revenue)", label,
                                         re.I)):
                    total = values
                    break
            if not units or total is None:
                continue
            # reported in thousands in the quarter, in millions in a 20-F
            scale = 1000 if max(total) > 5e7 else 1
            for i, when in enumerate(periods):
                if not out.add(grp, structure, REVENUE, when,
                               {u: v[i] / scale for u, v in units.items()},
                               total[i] / scale, 3):
                    out.notes.append("chip generations: do not add up, "
                                     "left out")
    return out.result(TSM_STRUCTURE)


def usd_revenue(page: str) -> float | None:
    """TSMC's quarterly revenue in US dollar millions, from its release: 'In
    US dollars, third quarter revenue was $46.72 billion'."""
    m = re.search(r"In US dollars, \w+ quarter revenue was \$([\d.]+) billion",
                  _plain(page))
    return float(m[1]) * 1000 if m else None


def usd_row(period: str, value: float) -> dict:
    return {"grp": SEGMENT, "structure": TSM_STRUCTURE, "unit": TOTAL,
            "measure": USD, "period_end": period, "months": 3, "value": value}


READERS = {"freeport": freeport, "shell": shell, "astrazeneca": astrazeneca,
           "tsmc": tsmc}
