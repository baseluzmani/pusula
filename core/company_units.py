"""
Business units: reading them from a filing and checking them. Pure logic - no
Dash, no SQL, no downloads. What the pages show is core/unit_history.py.

Reading
-------
US filings carry their figures as tagged data (an XML file next to the
report). Every figure points to a "context": the period, plus any breakdowns,
each an axis (segment, product, region) and a member (which one). LAYOUTS says
for each company which axis holds its units and which other breakdowns come
with it. Figures are kept in millions.

Structures
----------
Companies regroup their units. The set of unit names is the "structure"; when
it changes, a new one starts and the two are never joined in one series. A
company whose units come and go one at a time (Newmont's mines) is marked
flexible and keeps one structure.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from core import companies as co
from core.unit_history import (EXPLAINED, LINE, PROFIT, REVENUE, SEGMENT, TOTAL,
                               Book, growth, quarter_of)

BIG_MOVE = 0.5
OUTSIDE = 0.25                      # of the total: head office costs and such

CONSOL = "ConsolidationItems"
OPERATING = {CONSOL: "OperatingSegments"}
_REVENUE_TAGS = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                 "RevenueFromContractWithCustomerIncludingAssessedTax")


@dataclass(frozen=True)
class Group:
    """One table of units. ``others``: the breakdowns that come with each
    unit, tried in order until one gives at least two units. ``also``: further
    breakdowns whose units are added to those (mines since sold)."""
    title: str
    axis: str
    others: tuple = ({},)
    also: tuple = ()
    skip: tuple = ()
    within: str | None = None       # adds up to this unit, not to the group
    total: str | None = None        # what the last row is called


@dataclass(frozen=True)
class Layout:
    segment: Group
    line: Group | None = None
    revenue: tuple = _REVENUE_TAGS
    profit: tuple = ("OperatingIncomeLoss",)
    profit_label: str = "Operating profit"
    names: dict = field(default_factory=dict)
    flexible: bool = False
    note: str = ""
    currency: str = "$"
    tables: bool = False            # read from tables (core/company_tables.py)


_SEGMENTS = "StatementBusinessSegments"
_PRODUCTS = "ProductOrService"

LAYOUTS = {
    "microsoft": Layout(
        Group("Segments", _SEGMENTS, ({}, OPERATING)),
        Group("Product lines", _PRODUCTS, ({},),
              skip=("Product", "ServiceOther")),
        names={"MicrosoftThreeSixFiveCloud": "Microsoft 365 cloud",
               "WindowsOEMAndDevices": "Windows OEM and devices",
               "ProductivityAndServerLicensing":
                   "Productivity and server licensing",
               "SearchAndAdvertising": "Search and advertising",
               "IndustrySolutions": "Industry solutions",
               "FrontierAndSupportServices": "Frontier and support services",
               "XBOX": "XBOX", "LinkedInCorporation": "LinkedIn"},
    ),
    "alphabet": Layout(
        Group("Segments", _SEGMENTS, ({}, OPERATING)),
        Group("Inside Google Services", _PRODUCTS,
              ({_SEGMENTS: "GoogleServices"},),
              skip=("GoogleAdvertisingRevenue",), within="Google Services"),
        names={"AllOtherSegments": "Other Bets",
               "GoogleSearchOther": "Search and other",
               "YouTubeAdvertisingRevenue": "YouTube ads",
               "SubscriptionsPlatformsAndDevicesRevenue":
                   "Subscriptions, platforms and devices",
               "GoogleOther": "Subscriptions, platforms and devices",
               "GoogleNetworkMembersProperties": "Google Network"},
    ),
    "sp-global": Layout(
        Group("Segments", _SEGMENTS,
              ({CONSOL: "ReportableLegalEntities"}, OPERATING, {})),
        Group("Revenue by type", _PRODUCTS, ({},)),
        names={"CommodityInsights": "Energy", "PlattsSegment": "Energy",
               "AssetLinkedFees": "Asset-linked fees",
               "RecurringVariableRevenue": "Recurring variable",
               "SalesUsageBasedRoyalties": "Usage-based royalties",
               "NonSubscriptionTransaction": "Transaction",
               "NonTransaction": "Non-transaction"},
        note="Segment revenue includes sales between segments, which come off "
             "under Not allocated.",
    ),
    "netflix": Layout(
        Group("Regions", "StatementGeographical",
              ({_PRODUCTS: "Streaming"}, {}), skip=("US",)),
        profit=(),
        names={"UnitedStatesAndCanada": "US and Canada",
               "LatinAmerica": "Latin America", "AsiaPacific": "Asia Pacific"},
        note="Netflix does not publish profit by region.",
    ),
    "newmont": Layout(
        Group("Mines", _SEGMENTS,
              ({**OPERATING, "StatementOperatingActivitiesSegment":
                "SegmentContinuingOperations"}, OPERATING, {}),
              also=({**OPERATING, "StatementOperatingActivitiesSegment":
                     "SegmentDiscontinuedOperations"},)),
        profit=("IncomeLossFromContinuingOperationsBeforeIncomeTaxes"
                "MinorityInterestAndIncomeLossFromEquityMethodInvestments",),
        profit_label="Profit before tax",
        names={"Penasquito": "Peñasquito", "MerianGoldProject": "Merian",
               "Eleonore": "Éléonore", "CCV": "CC&V",
               "CrippleCreekAndVictorMine": "CC&V"},
        flexible=True,
    ),
    # Read from the tables of a results document; no tags needed.
    "freeport": Layout(
        Group("Operations", ""), tables=True,
        note="Revenue includes sales between units, which come off under Not "
             "allocated: the US mines sell almost everything to Freeport's "
             "own rod mills and smelter.",
    ),
    "shell": Layout(
        Group("Segments", ""), tables=True, profit_label="Adjusted earnings",
        note="Revenue includes sales between segments, which come off under "
             "Not allocated. Adjusted earnings are Shell's own measure, after "
             "tax and without one-off items; the Corporate segment and "
             "minority shareholders are under Not allocated.",
    ),
    "astrazeneca": Layout(
        Group("Therapy areas", ""),
        Group("Medicines", "", total="All medicines"), tables=True,
        note="AstraZeneca does not publish profit by therapy area. The "
             "medicines leave out some collaboration payments, so they add "
             "up to slightly less than the therapy areas.",
    ),
    "tsmc": Layout(
        Group("Platforms", ""),
        Group("Chip generations", "", total="Wafer revenue"), tables=True,
        currency="NT$",
        note="TSMC does not publish profit by platform. US dollar figures use "
             "the average rate implied by TSMC's own dollar revenue for the "
             "quarter.",
    ),
}


def unit_name(member: str, names: dict) -> str:
    """'AgentsAndInfra' -> 'Agents and Infra', unless the layout names it."""
    member = re.sub(r"Member$", "", member.split(":")[-1])
    if member in names:
        return names[member]
    short = re.sub(r"Segment$", "", member)
    if short in names:
        return names[short]
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", short)
    return re.sub(r"\b(And|Of|The)\b", lambda m: m[0].lower(), words)


# --- reading one filing ------------------------------------------------------

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _months(days: int) -> int | None:
    for low, high, months in ((80, 100, 3), (170, 190, 6), (260, 285, 9),
                              (350, 380, 12)):
        if low <= days <= high:
            return months
    return None


def facts(xml: bytes, tags: set) -> list[tuple]:
    """[(tag, {axis: member}, start, end, value)] for the wanted tags."""
    from defusedxml import ElementTree
    root = ElementTree.fromstring(xml)
    contexts = {}
    for ctx in root:
        if _local(ctx.tag) != "context":
            continue
        dims, start, end = {}, None, None
        for el in ctx.iter():
            kind, text = _local(el.tag), (el.text or "").strip()
            if kind == "explicitMember":
                axis = re.sub(r"Axis$", "", el.get("dimension", "").split(":")[-1])
                dims[axis] = re.sub(r"Member$", "", text.split(":")[-1])
            elif kind == "startDate":
                start = date.fromisoformat(text[:10])
            elif kind == "endDate":
                end = date.fromisoformat(text[:10])
        if start and end:
            contexts[ctx.get("id")] = (dims, start, end)
    out = []
    for el in root:
        tag, ctx = _local(el.tag), contexts.get(el.get("contextRef"))
        if tag in tags and ctx:
            try:
                out.append((tag, *ctx, float(el.text) / 1e6))
            except (TypeError, ValueError):
                pass                             # an empty (nil) figure
    return out


def _pick(found: list[tuple], tags, group: Group, names: dict) -> dict:
    """{(period, months): {unit: value}} for one table and measure."""
    def take(tag, other) -> dict:
        out: dict = {}
        for t, dims, when, value in found:
            member = dims.get(group.axis)
            rest = {a: m for a, m in dims.items() if a != group.axis}
            if t == tag and member and member not in group.skip \
                    and rest == other:
                out.setdefault(when, {})[unit_name(member, names)] = value
        return out

    for tag in tags:
        for other in group.others:
            out = take(tag, other)
            if out and max(len(u) for u in out.values()) >= 2:
                for more in group.also:
                    for when, units in take(tag, more).items():
                        if when in out:
                            out[when] = {**units, **out[when]}
                return out
    return {}


def _complete(table: dict, expected: set, found: list[tuple], tags,
              group: Group, names: dict) -> None:
    """Add units a filing tags differently from the others (Alphabet's 2024
    annual report does so for Other Bets), when there is only one candidate."""
    for when, units in table.items():
        for unit in expected - set(units):
            values = {value for t, dims, w, value in found
                      if t in tags and w == when and dims.get(group.axis)
                      and unit_name(dims[group.axis], names) == unit
                      and set(dims) <= {group.axis, CONSOL}}
            if len(values) == 1:
                units[unit] = values.pop()


def read(xml: bytes, layout: Layout, year_end_month: int) -> dict:
    """
    One filing's units: {'structure', 'rows', 'problems', 'notes'}.

    rows: dicts with grp, structure, unit, measure, period_end, months, value.
    problems stop the filing from being saved without a look.
    """
    raw = facts(xml, set(layout.revenue) | set(layout.profit))
    found = []
    for tag, dims, start, end, value in raw:
        months = _months((end - start).days)
        if not months:
            continue
        period = co.snap_period(end, year_end_month)
        # Year-to-date figures only: six months to a second quarter, and so on.
        if months > 3 and quarter_of(period, year_end_month) * 3 != months:
            continue
        found.append((tag, dims, (period, months), value))

    totals, items = {}, {}
    for measure, tags in ((REVENUE, layout.revenue), (PROFIT, layout.profit)):
        for tag in reversed(tags):               # the first tag wins
            for t, dims, when, value in found:
                if t != tag:
                    continue
                if not dims:
                    totals.setdefault(measure, {})[when] = value
                elif set(dims) == {CONSOL}:
                    items.setdefault((measure, when), {})[dims[CONSOL]] = value

    problems: list[str] = []
    notes: list[str] = []
    segments = {m: _pick(found, tags, layout.segment, layout.names)
                for m, tags in ((REVENUE, layout.revenue),
                                (PROFIT, layout.profit))}
    if not segments[REVENUE]:
        return {"structure": "", "rows": [], "notes": [],
                "problems": ["no units recognised in this filing"]}
    newest = max(segments[REVENUE])
    names = sorted(segments[REVENUE][newest])
    # Units that come and go one at a time cannot be missed by name.
    expected = set() if layout.flexible else set(names)
    for measure, tags in ((REVENUE, layout.revenue), (PROFIT, layout.profit)):
        _complete(segments[measure], expected, found, tags, layout.segment,
                  layout.names)
    structure = "All units" if layout.flexible else " + ".join(names)
    lines = _pick(found, layout.revenue, layout.line, layout.names) \
        if layout.line else {}

    rows = []

    def add(grp, struct, measure, by_when):
        for (period, months), units in by_when.items():
            for unit, value in units.items():
                rows.append({"grp": grp, "structure": struct, "unit": unit,
                             "measure": measure, "period_end": period,
                             "months": months, "value": value})

    for measure in (REVENUE, PROFIT):
        table = segments[measure]
        add(SEGMENT, structure, measure, table)
        group_total = {w: {TOTAL: v} for w, v in totals.get(measure, {}).items()
                       if w in table}
        add(SEGMENT, structure, measure, group_total)
        for when, units in table.items():
            total = totals.get(measure, {}).get(when)
            if total is None:
                problems.append(_where(measure, when, year_end_month)
                                + "no group total found")
                continue
            if not _unexplained(total, sum(units.values()),
                                items.get((measure, when), {})):
                continue
            gap, where = total - sum(units.values()), \
                _where(measure, when, year_end_month)
            missing = sorted(expected - set(units))
            if missing:
                problems.append(f"{where}no figure for {', '.join(missing)}")
            elif expected and abs(gap) <= abs(total) * OUTSIDE:
                # Every unit is there: the rest is what the company keeps
                # outside them.
                notes.append(f"{where}{gap:+,.0f} not allocated to a unit")
            else:
                problems.append(f"{where}units add up to "
                                f"{sum(units.values()):,.0f} against "
                                f"{total:,.0f}")
    if lines:
        within = layout.line.within
        whole = {w: segments[REVENUE].get(w, {}).get(within) if within
                 else totals.get(REVENUE, {}).get(w) for w in lines}
        struct = f"{structure} | " + " + ".join(sorted(lines[max(lines)]))
        good = {w: u for w, u in lines.items() if whole[w] is not None
                and not _unexplained(whole[w], sum(u.values()),
                                     items.get((REVENUE, w), {}))}
        # Lines are an extra: when they do not add up they are left out, and
        # the segments are still good.
        add(LINE, struct, REVENUE, good)
        add(LINE, struct, REVENUE, {w: {TOTAL: whole[w]} for w in good})
    if layout.line and not any(r["grp"] == LINE for r in rows):
        notes.append(f"{layout.line.title.lower()}: not found or do not add "
                     "up, left out")
    return {"structure": structure, "rows": rows, "problems": problems,
            "notes": notes}


def _where(measure, when, year_end_month) -> str:
    period, months = when
    span = "" if months == 3 else f" ({months} months)"
    return f"{co.period_label(period, year_end_month)}{span} {measure}: "


def _unexplained(total: float, units: float, items: dict) -> bool:
    """True when units and total differ by more than rounding, the units are
    not the filing's own total for all segments either, and none of its
    reconciling items accounts for the gap (sizes are compared, because their
    signs vary)."""
    items = dict(items)
    together = items.pop("OperatingSegments", None)
    if together is not None and abs(together - units) <= 2:
        return False
    gap = abs(total - units)
    if gap <= max(2.0, abs(total) * EXPLAINED):
        return False
    values = [abs(v) for v in items.values()]
    return not any(abs(gap - v) <= 2 for v in [*values, sum(values),
                                               abs(sum(items.values()))])


def compare_with(book: Book, rows: list[dict], year_end_month: int) -> list[str]:
    """Notes on a new reading against what is already saved."""
    notes: list[str] = []
    mine = [r for r in rows if r["grp"] == SEGMENT and r["months"] == 3
            and r["unit"] != TOTAL and r["measure"] in (REVENUE, PROFIT)]
    if not mine:
        return notes
    newest = max(r["period_end"] for r in mine)
    structure = mine[0]["structure"]
    current = (book.structures() or [None])[0]
    if current and structure != current:
        notes.append("the units have changed: a new structure starts, and the "
                     "earlier one is kept apart")
    for r in mine:
        label = co.period_label(r["period_end"], year_end_month)
        if r["period_end"] != newest:
            old = book.value(structure, r["unit"], r["measure"], r["period_end"])
            if old is not None and abs(old - r["value"]) > \
                    max(2, abs(old) * EXPLAINED):
                notes.append(f"{label} {r['unit']} {r['measure']} restated "
                             f"from {old:,.0f} to {r['value']:,.0f}")
            continue
        before = next((x["value"] for x in mine if x["unit"] == r["unit"]
                       and x["measure"] == r["measure"]
                       and x["period_end"] == book.year_before(newest)), None)
        g = growth(r["value"], before)
        if g is not None and abs(g) > BIG_MOVE:
            notes.append(f"{label} {r['unit']} {r['measure']} moved {g:+.0%} "
                         "on last year")
    return notes
