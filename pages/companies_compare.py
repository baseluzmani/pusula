"""
Companies -> Compare: all companies in one table, on the last twelve months
and at today's price, and groups of business units side by side in US dollars.

Groups are made and changed here (co_group). A unit is found by its name in
the company's current units or product lines, so a group survives a change of
structure as long as the name stays.
"""

from __future__ import annotations

import plotly.graph_objects as go
from dash import (html, dcc, callback, dash_table, Input, Output, State, ctx,
                  no_update)

from core import company_tables, theme
from core import company_units as units
from core.repo import companies as repo
from core.repo import company_units as urepo
from core.unit_history import PROFIT, REVENUE, Book, growth
from pages import companies_prices as prices
from pages.companies_units import CHART, CONFIG, QUARTERS, money, \
    quarter_axis
from ui import companies as cui
from ui import figures
from ui import tools as tui
from ui.layout import card


def render():
    names = list(urepo.groups())
    return html.Div([
        dcc.Store(id="cc-refresh", data=0),
        card("Companies", company_table(), help_key="companies.compare.table"),
        card("Business units side by side", html.Div([
            html.Div(tui.field("Group", dcc.Dropdown(
                id="cc-group", clearable=False,
                options=names, value=names[0] if names else None),
                grow=0, min_width="220px"), className="tools-row",
                style={"marginBottom": "12px"}),
            html.Div(id="cc-units"),
            html.Div([
                html.Div([html.Div("Size, US dollars", className="co-subhead"),
                          dcc.Graph(id="cc-size", config=CONFIG,
                                    style=CHART)]),
                html.Div([html.Div("Growth on the year before",
                                   className="co-subhead"),
                          dcc.Graph(id="cc-growth", config=CONFIG,
                                    style=CHART)]),
            ], className="co-charts"),
            html.Details([
                html.Summary("Change or add a group", className="co-summary"),
                html.Div([
                    html.Div([
                        tui.field("Name", dcc.Input(
                            id="cc-name", className="tools-input",
                            placeholder="A new name makes a new group"),
                            grow=0, min_width="220px"),
                        tui.field("Units", dcc.Dropdown(
                            id="cc-pick", multi=True, options=unit_options(),
                            placeholder="Up to eight"),
                            min_width="260px"),
                    ], className="tools-row"),
                    html.Div([tui.button("Save group", "cc-save",
                                         primary=True),
                              tui.button("Delete group", "cc-delete")],
                             className="tools-row",
                             style={"marginTop": "12px"}),
                    html.Div(id="cc-msg", style={"marginTop": "10px"}),
                ], style={"marginTop": "14px"}),
            ], style={"marginTop": "14px"}),
        ]), help_key="companies.compare.units"),
    ])


# --- the companies -----------------------------------------------------------

_PCT = {"specifier": "+.1%"}
COLUMNS = (("company", "Company", None), ("to", "Figures to", None),
           ("growth", "Revenue growth", _PCT),
           ("margin", "Op. margin", {"specifier": ".1%"}),
           ("roic", "ROIC", {"specifier": ".1%"}),
           ("fcf", "FCF yield", {"specifier": ".1%"}),
           ("payout", "Div. + buybacks", {"specifier": ".1%"}),
           ("pe", "P/E", {"specifier": ".1f"}),
           ("forward", "Forward P/E", {"specifier": ".1f"}),
           ("peg", "PEG", {"specifier": ".2f"}),
           ("ev", "EV / op. profit", {"specifier": ".1f"}),
           ("debt", "Net debt / EBITDA", {"specifier": ".1f"}))


def company_rows(today=None) -> list[dict]:
    """One row per active company with saved figures."""
    market, out = prices.Market(), []
    for c in repo.companies():
        f = prices.figures(c)
        if not f.periods():
            continue
        layout = units.LAYOUTS.get(c["id"])
        v = prices.valued(c, f, market, layout.currency if layout else "$",
                          today)
        col = f.column(v["period"], True)
        out.append({
            "company": c["name"], "to": cui.label(v["period"], c),
            "growth": col["revenue_growth"], "margin": col["margin"],
            "roic": col["roic"], "fcf": v["fcf_yield"],
            "payout": v["payout_yield"], "pe": v["pe"],
            "forward": v["forward"]["pe"], "peg": v["forward"]["peg"],
            "ev": v["ev_profit"], "debt": col["leverage"],
            "odd": "yes" if v["odd"] and v["pe"] else ""})
    return out


def company_table():
    rows = company_rows()
    if not rows:
        return tui.empty("Nothing saved yet. Press Check for new on Overview, "
                         "then confirm the figures on Key figures.")
    table = dash_table.DataTable(
        id="cc-table", data=rows, sort_action="native",
        sort_by=[{"column_id": "growth", "direction": "desc"}],
        columns=[{"id": i, "name": name, "type": "numeric", "format": spec}
                 if spec else {"id": i, "name": name}
                 for i, name, spec in COLUMNS],
        style_table={"overflowX": "auto"}, cell_selectable=False,
        style_cell={"fontFamily": theme.FONT_NUM, "fontSize": "12.5px",
                    "padding": "9px 10px", "border": "none",
                    "borderBottom": f"1px solid {theme.LINE_SOFT}",
                    "textAlign": "right", "minWidth": "76px"},
        style_header={"fontFamily": theme.FONT_UI, "fontWeight": 600,
                      "fontSize": "11.5px", "color": theme.SLATE,
                      "whiteSpace": "normal", "height": "auto",
                      "backgroundColor": theme.SURFACE,
                      "borderBottom": f"1px solid {theme.LINE}"},
        style_cell_conditional=[
            {"if": {"column_id": i}, "textAlign": "left",
             "fontFamily": theme.FONT_UI} for i in ("company", "to")],
        style_data_conditional=[
            {"if": {"column_id": "company"}, "fontWeight": 600},
            {"if": {"column_id": "growth", "filter_query": "{growth} < 0"},
             "color": theme.NEGATIVE},
            {"if": {"column_id": "growth", "filter_query": "{growth} > 0"},
             "color": theme.POSITIVE},
            {"if": {"column_id": "pe", "filter_query": '{odd} = "yes"'},
             "color": theme.SLATE, "fontStyle": "italic",
             "backgroundColor": theme.TINT_NEAR}])
    foot = ["Last twelve months, at today's price. Click a heading to sort.",
            "A shaded P/E includes large gains or losses outside operations; "
            "EV / operating profit is the better guide there."
            if any(r["odd"] for r in rows) else None,
            "Forward P/E and PEG use Yahoo's forecasts."]
    return html.Div([table, html.Div(
        [html.Div(t) for t in foot if t], className="yt-meta",
        style={"marginTop": "12px"})])


# --- business units ----------------------------------------------------------

def _books() -> dict:
    return {c["id"]: (c, Book(urepo.values(c["id"]), c["year_end_month"]))
            for c in repo.companies(active=None)}


def _tables(book: Book) -> list[str]:
    """The current units, then their product lines."""
    now = book.structures()[:1]
    return [*now, *book.structures(now[0])[:1]] if now else []


def unit_options() -> list[dict]:
    out = []
    for cid, (c, book) in _books().items():
        seen = set()
        for table in _tables(book):
            for unit in book.units(table):
                if unit not in seen:
                    out.append({"label": f"{c['name']}: {unit}",
                                "value": f"{cid}|{unit}"})
                seen.add(unit)
    return out


def _find(cid: str, unit: str, books: dict) -> dict | None:
    """One unit's quarters in US dollars, or None if it is not there."""
    c, book = books.get(cid, (None, None))
    if c is None:
        return None
    tables = _tables(book)
    table = next((t for t in tables if unit in book.units(t)), None)
    if table is None:
        return None
    layout = units.LAYOUTS.get(cid)
    if layout and layout.currency != "$":
        book = book.in_dollars(tables[0], company_tables.USD)
    return {"company": c, "book": book, "table": table, "unit": unit,
            "name": f"{unit} ({c['name']})",
            "periods": book.periods(table)}


@callback(Output("cc-units", "children"), Output("cc-size", "figure"),
          Output("cc-growth", "figure"),
          Input("cc-group", "value"), Input("cc-refresh", "data"))
def _group(name, _refresh):
    blank = figures.empty("Nothing to show yet", 200)
    wanted = urepo.groups().get(name) or []
    books = _books()
    found = [(u, _find(*u, books)) for u in wanted]
    lost = [f"{unit} ({books[c][0]['name'] if c in books else c})"
            for (c, unit), got in found if got is None]
    found = [got for _u, got in found if got]
    note = html.Div(f"Not found in the saved figures: {', '.join(lost)}.",
                    className="yt-meta") if lost else None
    if not found:
        return html.Div([tui.empty("Save the business units of these "
                                   "companies first."), note]), blank, blank
    # Calendar quarters, so that companies with other year ends line up.
    periods = sorted({p for g in found for p in g["periods"]})[-QUARTERS:]
    x = [f"Q{int(p[5:7]) // 3} {p[:4]}" for p in periods]
    size, grown = go.Figure(), go.Figure()
    body = []
    for g, colour in zip(found, theme.SERIES):
        def at(p, measure=REVENUE, g=g):
            return g["book"].value(g["table"], g["unit"], measure, p)

        def up(p, g=g, at=at):
            return growth(at(p), at(g["book"].year_before(p)))
        for fig, y, how in (
                (size, [None if (v := at(p)) is None else v / 1000
                        for p in periods], "$%{y:,.1f}bn"),
                (grown, [up(p) for p in periods], "%{y:+.0%}")):
            fig.add_scatter(
                name=g["name"], x=x, y=y, mode="lines+markers",
                line=dict(color=colour, width=2),
                marker=dict(size=8, color=colour, line=dict(
                    width=2, color=theme.SURFACE)),
                hovertemplate=f"{g['name']}: {how}<extra></extra>")
        last = g["periods"][0]
        year = g["book"].year(g["table"], g["unit"], REVENUE, last)
        before = g["book"].year(g["table"], g["unit"], REVENUE,
                                g["book"].year_before(last))
        profit, revenue = at(last, PROFIT), at(last)
        body.append([
            html.Span([html.Span(className="co-dot",
                                 style={"background": colour}), g["name"]]),
            f"Q{int(last[5:7]) // 3} {last[:4]}", money(revenue),
            cui.move(up(last)), money(year), cui.move(growth(year, before)),
            "—" if profit is None or not revenue
            else f"{profit / revenue * 100:.0f}%"])
    legend = dict(orientation="h", y=-0.2, yanchor="top", x=0,
                  font=dict(size=11))
    size.update_layout(**figures.base_layout(
        height=330, hovermode="x unified", legend=legend,
        margin=dict(l=46, r=12, t=10, b=30), xaxis=quarter_axis(x),
        yaxis=dict(gridcolor=theme.LINE_SOFT, rangemode="tozero",
                   zerolinecolor=theme.CHART_ZERO, tickprefix="$",
                   ticksuffix="bn", tickformat=",~g")))
    grown.add_hline(y=0, line=dict(color=theme.CHART_ZERO, width=1))
    grown.update_layout(**figures.base_layout(
        height=330, hovermode="x unified", legend=legend,
        margin=dict(l=46, r=12, t=10, b=30), xaxis=quarter_axis(x),
        yaxis=dict(gridcolor=theme.LINE_SOFT, zeroline=False,
                   tickformat="+.0%")))
    head = ["Unit", "Quarter", "Revenue", "Growth", "Last 12 months",
            "Growth, 12 m", "Margin"]
    return html.Div([cui.table(head, body, numeric=set(head[2:]),
                               small={"Last 12 months", "Growth, 12 m"}),
                     note]), size, grown


# --- changing groups ---------------------------------------------------------

@callback(Output("cc-name", "value"), Output("cc-pick", "value"),
          Input("cc-group", "value"), Input("cc-refresh", "data"))
def _fill(name, _refresh):
    return name, [f"{c}|{u}" for c, u in urepo.groups().get(name) or []]


@callback(Output("cc-msg", "children"), Output("cc-refresh", "data"),
          Output("cc-group", "options"), Output("cc-group", "value"),
          Input("cc-save", "n_clicks"), Input("cc-delete", "n_clicks"),
          State("cc-name", "value"), State("cc-pick", "value"),
          State("cc-group", "value"), State("cc-refresh", "data"),
          prevent_initial_call=True)
def _change(save, delete, name, picked, shown, refresh):
    same = (no_update,) * 3
    if not (save or delete):
        return no_update, *same
    if ctx.triggered_id == "cc-delete":
        urepo.delete_group(shown)
        names = list(urepo.groups())
        return (tui.message(f"{shown} deleted."), (refresh or 0) + 1, names,
                names[0] if names else None)
    name = (name or "").strip()[:40]
    if not name or not picked:
        return tui.message("Give a name and at least one unit.",
                           ok=False), *same
    if len(picked) > len(theme.SERIES):
        return tui.message(f"At most {len(theme.SERIES)} units, so the lines "
                           "stay readable.", ok=False), *same
    urepo.save_group(name, [tuple(p.split("|", 1)) for p in picked])
    return (tui.message(f"{name} saved."), (refresh or 0) + 1,
            list(urepo.groups()), name)
