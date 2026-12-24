"""
Companies -> Business units and Key figures: confirming figures, and typing
them. The two tabs share this code; a Kind says what differs.

Figures read from filings wait here. The ticked ones are shown together with
what is already saved, as one grid of quarters; nothing reaches the charts
until Save. The same grid, over the saved figures, is used to type a quarter
or correct one. A changed cell is stored as "typed" beside the filing's own
figure, which is never overwritten.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable

from dash import (html, dcc, callback, dash_table, Input, Output, State, ctx,
                  no_update)

from core import companies as co
from core import theme
from core.repo import companies as repo
from core.repo import company_units as urepo
from core.unit_history import (LINE, PROFIT, REVENUE, SEGMENT, TOTAL, Book)
from ui import companies as cui
from ui import tools as tui
from ui.layout import card

HIDE = {"display": "none"}
DIFFERENCE = "Difference (not allocated)"
NAMES = {REVENUE: "Revenue", PROFIT: "Profit"}


@dataclass(frozen=True)
class Kind:
    """What differs between business units and key figures."""
    name: str                       # urepo.UNITS or urepo.FIGURES
    prefix: str                     # of the ids on the page
    company: str                    # id of the tab's company picker
    refresh: str                    # id of its refresh counter
    help: str                       # start of its help keys
    good: str                       # what a complete source is called
    bad: str
    foot: str
    tables: Callable                # (book, company) -> dropdown options
    grid: Callable                  # (book, structure, company, extra)
    changes: Callable               # (before, after, structure) -> figures
    slip: Callable                  # (before, typed, company) -> text
    after: Callable                 # (book, typed, company) -> text
    follow: Callable | None = None  # rows with worked-out lines redone
    book: Callable = Book           # (rows, year end month) -> Book


def panel(k: Kind | None = None):
    """The messages of both cards, and the review card, hidden while nothing
    waits."""
    k = k or UNITS
    p = k.prefix
    review = html.Div([
        html.Div(id=f"{p}-rev-intro", className="co-text"),
        dcc.Checklist(id=f"{p}-rev-pick", options=[], value=[],
                      className="co-picks"),
        _table_picker(f"{p}-rev-table"),
        _grid(f"{p}-rev-grid"),
        html.Div(k.foot, className="yt-meta", style={"marginTop": "8px"}),
        html.Div([tui.button("Save ticked", f"{p}-rev-save", primary=True),
                  tui.button("Discard ticked", f"{p}-rev-drop")],
                 className="tools-row", style={"marginTop": "14px"}),
    ])
    return html.Div([
        html.Div(id=f"{p}-rev-msg"),
        html.Div(card("Figures to confirm", review,
                      help_key=f"{k.help}.review"),
                 id=f"{p}-rev-card", style=HIDE)])


def typing(k: Kind | None = None):
    """Type or correct saved figures."""
    k = k or UNITS
    p = k.prefix
    body = html.Div([
        _table_picker(f"{p}-typ-table"),
        _grid(f"{p}-typ-grid"),
        html.Div("A changed cell is kept as typed by hand; clearing one "
                 "changes nothing.",
                 className="yt-meta", style={"marginTop": "8px"}),
        html.Div([tui.button("Save changes", f"{p}-typ-save", primary=True),
                  tui.button("Read discarded reports again",
                             f"{p}-typ-again")],
                 className="tools-row", style={"marginTop": "14px"}),
    ], style={"marginTop": "14px"})
    return html.Div(card("Type or correct figures", html.Details([
        html.Summary("Open the grid", className="co-summary"), body]),
        help_key=f"{k.help}.typing"), id=f"{p}-typ-card", style=HIDE)


def _table_picker(id_):
    return html.Div(tui.field("Table", dcc.Dropdown(
        id=id_, clearable=False), grow=0, min_width="300px"),
        className="tools-row", style={"margin": "12px 0"})


def _grid(id_):
    return dash_table.DataTable(
        id=id_, columns=[], data=[], editable=True,
        style_table={"overflowX": "auto"},
        style_cell={"fontFamily": theme.FONT_NUM, "fontSize": "12px",
                    "padding": "6px 9px", "border": "none",
                    "borderBottom": f"1px solid {theme.LINE_SOFT}",
                    "minWidth": "84px", "textAlign": "right"},
        style_header={"fontFamily": theme.FONT_UI, "fontWeight": 600,
                      "color": theme.SLATE, "backgroundColor": theme.SURFACE,
                      "borderBottom": f"1px solid {theme.LINE}"},
        style_cell_conditional=[
            {"if": {"column_id": "unit"}, "textAlign": "left",
             "fontFamily": theme.FONT_UI, "minWidth": "210px"},
            {"if": {"column_id": "measure"}, "textAlign": "left",
             "fontFamily": theme.FONT_UI, "color": theme.SLATE}],
        style_data_conditional=[
            {"if": {"filter_query": f'{{unit}} = "{TOTAL}"'},
             "fontWeight": 600},
            {"if": {"filter_query": f'{{unit}} = "{DIFFERENCE}"'},
             "color": theme.SLATE, "fontStyle": "italic",
             "backgroundColor": theme.CANVAS},
            # the default is pink, which reads as an error
            {"if": {"state": "active"}, "backgroundColor": theme.TINT_NEAR,
             "border": f"1px solid {theme.NEEDLE}"},
            {"if": {"state": "selected"}, "backgroundColor": theme.TINT_NEAR,
             "border": f"1px solid {theme.NEEDLE}"}])


# --- grids -------------------------------------------------------------------

def tables(book: Book, c: dict) -> list[dict]:
    """Every table of the book as dropdown options, the current one first."""
    out = []
    for i, s in enumerate(book.structures()):
        for t in [s, *book.structures(s)]:
            names = t.split(" | ")[-1]
            kind = "Lines" if " | " in t else "Units"
            periods = book.periods(t)
            span = f"{cui.label(periods[-1], c)} to " \
                   f"{cui.label(periods[0], c)}" if periods else ""
            out.append({"label": f"{kind}{'' if i == 0 else ' (earlier)'}"
                                 f", {span}", "value": t, "title": names})
    return out


def grid(book: Book, structure: str, c: dict,
         extra: str | None = None) -> tuple[list, list]:
    """(columns, rows): quarters newest first; ``extra`` adds an empty one."""
    periods = book.periods(structure)
    if extra and extra not in periods:
        periods = sorted([extra, *periods], reverse=True)
    columns = [{"name": "", "id": "measure", "editable": False},
               {"name": "Unit", "id": "unit", "editable": False}]
    columns += [{"name": cui.label(p, c), "id": p, "type": "numeric",
                 "format": {"specifier": ",.0f"}} for p in periods]
    rows = []
    for measure in (REVENUE, PROFIT):
        if not book.has(structure, measure):
            continue
        for unit in [*book.units(structure), TOTAL]:
            row = {"measure": NAMES[measure], "unit": unit}
            for p in periods:
                v = book.value(structure, unit, measure, p)
                row[p] = None if v is None else round(v, 1)
            rows.append(row)
        rows.append({"measure": NAMES[measure], "unit": DIFFERENCE})
    return columns, with_difference(rows)


def with_difference(rows: list[dict]) -> list[dict]:
    """The rows with the difference lines worked out again: the group less
    its units. Blank where a unit or the group has no figure at all."""
    rows = [dict(r) for r in rows or []]
    for line in rows:
        if line.get("unit") != DIFFERENCE:
            continue
        same = [r for r in rows if r["measure"] == line["measure"]
                and r["unit"] != DIFFERENCE]
        for p in {k for r in same for k in r} - {"measure", "unit"}:
            total = next((_float(r.get(p)) for r in same
                          if r["unit"] == TOTAL), None)
            known = [v for r in same if r["unit"] != TOTAL
                     and (v := _float(r.get(p))) is not None]
            line[p] = None if total is None or not known \
                else round(total - sum(known), 1)
    return rows


def _float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def changes(before: list[dict], after: list[dict],
            structure: str) -> list[dict]:
    """Cells that differ, as figures to store. Blank cells are ignored."""
    kinds = {v: k for k, v in NAMES.items()}
    old = {(r["measure"], r["unit"]): r for r in before}
    out = []
    for r in after or []:
        if r.get("unit") == DIFFERENCE:
            continue                         # worked out, never stored
        was = old.get((r.get("measure"), r.get("unit")))
        for period in (was or {}):
            if period in ("measure", "unit"):
                continue
            value = _float(r.get(period))
            if value is None:
                continue
            if was[period] is None or abs(value - was[period]) > 0.04:
                out.append({"grp": LINE if " | " in structure else SEGMENT,
                            "structure": structure, "unit": r["unit"],
                            "measure": kinds[r["measure"]],
                            "period_end": period, "months": 3,
                            "value": value})
    return out


def slip(before: list[dict], typed: list[dict], c: dict) -> str | None:
    """A typed figure far outside anything in the table is a typing slip
    (76795 with 76000 added to its end), so it is not saved."""
    known = [abs(v) for r in before if r["unit"] != DIFFERENCE
             for k, v in r.items() if k not in ("measure", "unit") and v is not None]
    if not known:
        return None
    for t in typed:
        if abs(t["value"]) > 3 * max(known):
            return (f"{t['unit']} {cui.label(t['period_end'], c)} is "
                    f"{t['value']:,.0f} million, far above anything in this "
                    "table. Nothing was saved - correct that cell first.")
    return None


def _latest(c: dict) -> str:
    return co.period_of(date.today(), c["year_end_month"])


def _book(c: dict, k: Kind, waiting: list[int] | None = None) -> Book:
    return k.book(urepo.values(c["id"], waiting, k.name), c["year_end_month"])


# --- what waits --------------------------------------------------------------

def _option(r: dict, k: Kind) -> dict:
    link = html.A(r["title"], href=r["url"], target="_blank", rel="noopener",
                  className="co-doc") if r["url"] else \
        html.Span(r["title"], style={"marginRight": "12px"})
    if not r["structure"]:
        ok = cui.chip("Not read", theme.SLATE,
                      "No figures were recognised in it; type them below, or "
                      "discard it")
    elif r["problems"]:
        ok = cui.chip(k.bad, theme.NEGATIVE)
    else:
        ok = cui.chip(k.good, theme.POSITIVE)
    more = [html.Div(t, className="co-pick-note")
            for t in [*r["problems"][:4], *r["notes"][:4]]]
    hidden = len(r["problems"][4:]) + len(r["notes"][4:])
    if hidden:
        more.append(html.Div(f"and {hidden} more", className="co-pick-note"))
    return {"label": html.Span([link, ok, *more]), "value": r["id"]}


def _said(text, ok=True):
    return html.Div(tui.message(text, ok), style={"marginBottom": "16px"})


def _gaps(book: Book, typed: list[dict], c: dict) -> str:
    """What the changed quarters leave unallocated, so a slip shows."""
    out = []
    for p, m, s in sorted({(t["period_end"], t["measure"], t["structure"])
                           for t in typed}, reverse=True)[:4]:
        total = book.value(s, TOTAL, m, p)
        known = [v for u in book.units(s)
                 if (v := book.value(s, u, m, p)) is not None]
        if total is None or not known:
            continue
        gap = total - sum(known)
        out.append(f"{cui.label(p, c)} {m}: units add up to {sum(known):,.0f}"
                   f" of {total:,.0f}" + ("." if abs(gap) < 2 else
                                          f", {gap:+,.0f} not allocated."))
    return " ".join(out)


# --- the callbacks of one tab ------------------------------------------------

def register(k: Kind) -> None:
    p = k.prefix

    @callback(Output(f"{p}-rev-card", "style"),
              Output(f"{p}-rev-intro", "children"),
              Output(f"{p}-rev-pick", "options"),
              Output(f"{p}-rev-pick", "value"),
              Output(f"{p}-typ-card", "style"),
              Input(k.company, "value"), Input(k.refresh, "data"))
    def _waiting(company_id, _refresh):
        c = repo.company(company_id)
        if not c:
            return HIDE, None, [], [], HIDE
        got = urepo.readings(c["id"], "waiting", k.name)
        typed = {} if urepo.values(c["id"], kind=k.name) or \
            urepo.readings(c["id"], "discarded", k.name) else HIDE
        if not got:
            return HIDE, None, [], [], typed
        bad = sum(1 for r in got if r["problems"])
        intro = f"{len(got)} source{'s' if len(got) > 1 else ''} read. " + (
            "Nothing stands out. " if not bad else
            f"{bad} left unticked: the notes say what is missing or does not "
            "add up. ") + "Look over the grid, then save."
        return ({}, intro, [_option(r, k) for r in got],
                [r["id"] for r in got if not r["problems"]], typed)

    @callback(Output(f"{p}-rev-table", "options"),
              Output(f"{p}-rev-table", "value"),
              Input(f"{p}-rev-pick", "value"), State(k.company, "value"),
              State(f"{p}-rev-table", "value"))
    def _review_tables(ticked, company_id, now):
        c = repo.company(company_id)
        if not c or not ticked:
            return [], None
        options = k.tables(_book(c, k, ticked), c)
        values = [o["value"] for o in options]
        return options, now if now in values else (values or [None])[0]

    @callback(Output(f"{p}-rev-grid", "columns"),
              Output(f"{p}-rev-grid", "data"),
              Input(f"{p}-rev-table", "value"),
              Input(f"{p}-rev-pick", "value"),
              State(k.company, "value"))
    def _review_grid(structure, ticked, company_id):
        c = repo.company(company_id)
        if not (c and structure and ticked):
            return [], []
        return k.grid(_book(c, k, ticked), structure, c)

    @callback(Output(f"{p}-rev-msg", "children"),
              Output(k.refresh, "data", allow_duplicate=True),
              Input(f"{p}-rev-save", "n_clicks"),
              Input(f"{p}-rev-drop", "n_clicks"),
              State(f"{p}-rev-pick", "value"),
              State(f"{p}-rev-table", "value"),
              State(f"{p}-rev-grid", "data"), State(k.company, "value"),
              State(k.refresh, "data"), prevent_initial_call=True)
    def _decide(save, drop, ticked, structure, edited, company_id, refresh):
        if not (save or drop):
            return no_update, no_update
        c = repo.company(company_id)
        if not c or not ticked:
            return _said("Tick at least one first.", ok=False), no_update
        if ctx.triggered_id == f"{p}-rev-drop":
            n = urepo.decide(c["id"], ticked, "discarded")
            return _said(f"{n} discarded. They can be read again from the "
                               "grid below."), (refresh or 0) + 1
        before = k.grid(_book(c, k, ticked), structure, c)[1] \
            if structure else []
        typed = k.changes(before, edited, structure) if structure else []
        if wrong := k.slip(before, typed, c):
            return _said(wrong, ok=False), no_update
        n = urepo.decide(c["id"], ticked, "saved")
        if typed:
            urepo.save_typed(c["id"], typed, k.name)
        more = f", with {len(typed)} figure(s) typed by you" if typed else ""
        return _said(f"{n} saved{more}."), (refresh or 0) + 1

    @callback(Output(f"{p}-rev-msg", "children", allow_duplicate=True),
              Input(k.company, "value"), prevent_initial_call=True)
    def _clear(_company):
        return None

    @callback(Output(f"{p}-typ-table", "options"),
              Output(f"{p}-typ-table", "value"),
              Input(k.company, "value"), Input(k.refresh, "data"),
              State(f"{p}-typ-table", "value"))
    def _typing_tables(company_id, _refresh, now):
        c = repo.company(company_id)
        options = k.tables(_book(c, k), c) if c else []
        values = [o["value"] for o in options]
        return options, now if now in values else (values or [None])[0]

    @callback(Output(f"{p}-typ-grid", "columns"),
              Output(f"{p}-typ-grid", "data"),
              Input(f"{p}-typ-table", "value"), Input(k.refresh, "data"),
              State(k.company, "value"))
    def _typing_grid(structure, _refresh, company_id):
        c = repo.company(company_id)
        if not (c and structure):
            return [], []
        return k.grid(_book(c, k), structure, c, _latest(c))

    @callback(Output(f"{p}-rev-msg", "children", allow_duplicate=True),
              Output(k.refresh, "data", allow_duplicate=True),
              Input(f"{p}-typ-save", "n_clicks"),
              Input(f"{p}-typ-again", "n_clicks"),
              State(f"{p}-typ-table", "value"), State(f"{p}-typ-grid", "data"),
              State(k.company, "value"), State(k.refresh, "data"),
              prevent_initial_call=True)
    def _type(save, again, structure, edited, company_id, refresh):
        if not (save or again):
            return no_update, no_update
        c = repo.company(company_id)
        if not c:
            return no_update, no_update
        if ctx.triggered_id == f"{p}-typ-again":
            n = urepo.forget(c["id"], kind=k.name)
            return (_said(f"{n} will be read again at the next Check for "
                                "new." if n else "Nothing was discarded."),
                    (refresh or 0) + 1)
        if not structure:
            return _said("There is no table to change yet.", ok=False), \
                no_update
        before = k.grid(_book(c, k), structure, c, _latest(c))[1]
        typed = k.changes(before, edited, structure)
        if wrong := k.slip(before, typed, c):
            return _said(wrong, ok=False), no_update
        if not typed:
            return _said("Nothing was changed.", ok=False), no_update
        urepo.save_typed(c["id"], typed, k.name)
        return (_said(f"{len(typed)} figure(s) saved. " +
                            k.after(_book(c, k), typed, c)), (refresh or 0) + 1)

    if k.follow is None:
        return

    # The difference lines follow what is typed, before anything is saved.
    for grid_id in (f"{p}-rev-grid", f"{p}-typ-grid"):
        @callback(Output(grid_id, "data", allow_duplicate=True),
                  Input(grid_id, "data_timestamp"), State(grid_id, "data"),
                  prevent_initial_call=True)
        def _follow(_when, rows):
            new = k.follow(rows)
            return new if new != rows else no_update


UNITS = Kind(
    name=urepo.UNITS, prefix="co", company="co-unit-company",
    refresh="co-unit-refresh", help="companies.business-units",
    good="Adds up", bad="Does not add up",
    foot="In millions. Change a cell to correct it before saving. The "
         "difference is what the company keeps outside its units, such as "
         "head office costs: a steady one is normal, a sudden jump is worth "
         "a look.",
    tables=tables, grid=grid, changes=changes, slip=slip, after=_gaps,
    follow=with_difference)
register(UNITS)
