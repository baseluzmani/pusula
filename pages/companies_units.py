"""
Companies -> Business units: how big each unit is and how fast it grows.

    Figures to confirm   only when something waits (pages/companies_review.py)
    Business units       one quarter, or the twelve months to it: segments,
                         and product lines where the company gives them
    Size, Growth         the same units over time
    Type or correct      an editable grid (pages/companies_review.py)

Figures are in the filing's currency. The rules for which figure counts are
in core/unit_history.py.
"""

from __future__ import annotations

import plotly.graph_objects as go
from dash import html, dcc, callback, Input, Output, State, no_update

from core import company_tables
from core import company_units as units
from core import theme
from core.repo import companies as repo
from core.repo import company_units as urepo
from core.unit_history import PROFIT, REVENUE, TOTAL, Book
from pages import companies_review as review
from ui import companies as cui
from ui import figures
from ui import tools as tui
from ui.layout import card

DOLLARS = "usd"
MOST_ROWS = 15                   # a longer table ends with Other
QUARTERS = 12                    # shown on the charts
CHART = {"height": "330px"}
CONFIG = {"displayModeBar": False, "responsive": True}


def render(company_id=None):
    names = [{"label": c["name"], "value": c["id"]}
             for c in repo.companies(active=None)]
    return html.Div([
        dcc.Store(id="co-unit-refresh", data=0),
        html.Div([
            tui.field("Company", dcc.Dropdown(
                id="co-unit-company", options=names, clearable=False,
                value=cui.start_company(company_id),
                placeholder="Pick a company"), grow=0, min_width="220px"),
            tui.field("Quarter", dcc.Dropdown(
                id="co-unit-period", clearable=False),
                grow=0, min_width="130px"),
            html.Div(tui.field("Units", dcc.Dropdown(
                id="co-unit-structure", clearable=False),
                grow=0, min_width="250px"), id="co-unit-structure-box",
                style={"display": "none"}),
            html.Div(dcc.RadioItems(
                id="co-unit-span", value="quarter", inline=True,
                options=[{"label": "Quarter", "value": "quarter"},
                         {"label": "Last 12 months", "value": "year"}],
                className="co-radio"), className="tools-field",
                style={"alignSelf": "flex-end"}),
            html.Div(dcc.RadioItems(
                id="co-unit-currency", value=DOLLARS, inline=True,
                options=[{"label": "US dollars", "value": DOLLARS},
                         {"label": "Own currency", "value": "own"}],
                className="co-radio"), className="tools-field",
                id="co-unit-currency-box", style={"display": "none"}),
        ], className="tools-row", style={"marginBottom": "16px"}),

        html.Div(id="co-unit-none"),
        review.panel(),
        html.Div([
            card("Business units", html.Div(id="co-unit-table"),
                 help_key="companies.business-units.table"),
            html.Div([
                card("Size over time", dcc.Graph(
                    id="co-unit-size", config=CONFIG, style=CHART),
                    help_key="companies.business-units.size"),
                card("Growth over time", dcc.Graph(
                    id="co-unit-growth", config=CONFIG, style=CHART),
                    help_key="companies.business-units.growth"),
            ], className="co-charts"),
            html.Div([
                card("Lines: size over time", dcc.Graph(
                    id="co-line-size", config=CONFIG, style=CHART)),
                card("Lines: growth over time", dcc.Graph(
                    id="co-line-growth", config=CONFIG, style=CHART)),
            ], id="co-unit-lines-box", className="co-charts"),
        ], id="co-unit-body", style={"display": "none"}),
        review.typing(),
    ])


# --- formatting --------------------------------------------------------------

def money(value: float | None, sign: str = "$"):
    """Millions as $76.8bn or $372m."""
    if value is None:
        return _dash()
    minus, size = "-" if value < 0 else "", abs(value)
    text = f"{size / 1000:,.1f}bn" if size >= 1000 else f"{size:,.0f}m"
    return f"{minus}{sign}{text}"


def _dash():
    return html.Span("—", style={"color": theme.NEUTRAL})


def _pct(value, digits=0):
    return _dash() if value is None else f"{value * 100:.{digits}f}%"


def _marked(text, row: dict, measure: str):
    """Figure with a small note when it was not simply reported."""
    how = row["status"].get(measure)
    if how not in ("calculated", "typed"):
        return text
    tip = ("Worked out from the year-to-date figures"
           if how == "calculated" else "Typed by hand")
    return html.Span([text, html.Span("c" if how == "calculated" else "t",
                                      className="co-mark", title=tip)])


def _view(c: dict, structure: str | None, currency: str) -> tuple[Book, str]:
    """(the company's figures, currency sign). In US dollars for a company
    that reports in another currency, unless its own is picked."""
    book = Book(urepo.values(c["id"]), c["year_end_month"])
    sign = _layout(c).currency
    if sign == "$" or currency != DOLLARS or not structure:
        return book, sign
    return book.in_dollars(structure, company_tables.USD), "$"


def _layout(c: dict) -> units.Layout:
    return units.LAYOUTS.get(c["id"]) or units.Layout(
        units.Group("Segments", ""))


def _shorten(rows: list[dict]) -> list[dict]:
    """The largest units, and one row for the rest."""
    parts = [r for r in rows if r["share"] is not None]
    if len(parts) <= MOST_ROWS + 2:
        return rows
    kept, rest = parts[:MOST_ROWS], parts[MOST_ROWS:]
    other = {**rest[0], "unit": f"Other ({len(rest)})", "status": {},
             "restated": False, "growth": None, "growth12": None,
             "profit_growth": None, "margin": None, "profit": None,
             "revenue": sum(r["revenue"] for r in rest),
             "share": sum(r["share"] for r in rest)}
    return [*kept, other, *[r for r in rows if r["share"] is None]]


# --- the table ---------------------------------------------------------------

def unit_table(book: Book, structure: str, period: str, twelve: bool,
               layout: units.Layout, total_name: str = "Group",
               sign: str = "$"):
    rows = _shorten(book.table(structure, period, twelve))
    if not rows:
        return tui.empty("Not every one of the four quarters is known for "
                         "this group of units.")
    with_profit = any(r["profit"] is not None for r in rows)
    constant = {r["unit"]: v for r in rows if not twelve and (
        v := book.value(structure, r["unit"], company_tables.CER, period))
        is not None}
    grow = "Growth, 12 m" if twelve else "Growth"
    head = ["Unit", "Revenue", "Share", grow]
    if constant:
        head.append("Constant currency")
    if not twelve:
        head.append("Growth, 12 m")
    if with_profit:
        head += [layout.profit_label, "Profit growth", "Margin"]
    body = []
    for r in rows:
        is_total = r["unit"] == TOTAL
        name = total_name if is_total else r["unit"]
        note = html.Span("restated", className="co-mark",
                         title="The company changed this figure in a later "
                               "report") if r["restated"] else None
        cells = [html.Span([name, " " if note else None, note]),
                 money(r["revenue"], sign) if twelve else
                 _marked(money(r["revenue"], sign), r, REVENUE),
                 "" if is_total else _pct(r["share"]),
                 cui.move(r["growth"])]
        if constant:
            cells.append(cui.move(constant.get(r["unit"]), 0))
        if not twelve:
            cells.append(cui.move(r["growth12"]))
        if with_profit:
            cells += [money(r["profit"], sign) if twelve else
                      _marked(money(r["profit"], sign), r, PROFIT),
                      cui.move(r["profit_growth"]), _pct(r["margin"])]
        body.append([html.Strong(c) if is_total else c for c in cells])
    return cui.table(head, body, numeric=set(head[1:]),
                     small={"Share", "Growth, 12 m", "Profit growth"}
                     if not twelve else {"Share", "Profit growth"})


def _source(company_id: str, book: Book, structure: str, period: str):
    """Where the quarter's figures come from, with a link."""
    cell = book.cell(structure, TOTAL, REVENUE, period) or next(
        (c for u in book.units(structure)
         if (c := book.cell(structure, u, REVENUE, period))), None)
    if cell is None:
        return None
    if cell.source is None:
        return "Source: worked out from the year-to-date figures"
    got = next((r for r in urepo.readings(company_id)
                if r["id"] == cell.source), None)
    if got is None:
        return None
    title = got["title"] if not got["url"] else html.A(
        got["title"], href=got["url"], target="_blank", rel="noopener",
        className="co-doc")
    return html.Span(["Source: ", title])


# --- the charts --------------------------------------------------------------

def _series(book: Book, structure: str) -> tuple[list, list, dict]:
    """(quarters oldest first, unit names, {unit: colour}). Colours follow
    the unit, not the quarter picked. Beyond eight, the rest is Other."""
    periods = book.periods(structure)[:QUARTERS][::-1]
    names = [u for u in book.units(structure)
             if any(book.value(structure, u, REVENUE, p) is not None
                    for p in periods)]
    shown = names if len(names) <= len(theme.SERIES) \
        else names[:len(theme.SERIES) - 1]
    return periods, names, dict(zip(shown, theme.SERIES))


def _labels(periods, company):
    return [cui.label(p, company) for p in periods]


def size_chart(book: Book, structure: str, company: dict,
               sign: str = "$") -> go.Figure:
    periods, names, colours = _series(book, structure)
    x, fig = _labels(periods, company), go.Figure()
    for unit, colour in colours.items():
        y = [book.value(structure, unit, REVENUE, p) for p in periods]
        fig.add_bar(name=unit, x=x, y=[v / 1000 if v is not None else None
                                       for v in y],
                    marker=dict(color=colour, line=dict(
                        width=1, color=theme.SURFACE)),
                    hovertemplate=f"{unit}: {sign}%{{y:,.1f}}bn"
                                  "<extra></extra>")
    rest = [u for u in names if u not in colours]
    if rest:
        y = [sum(book.value(structure, u, REVENUE, p) or 0 for u in rest)
             for p in periods]
        fig.add_bar(name=f"Other ({len(rest)})", x=x,
                    y=[v / 1000 or None for v in y],
                    marker=dict(color=theme.NEUTRAL, line=dict(
                        width=1, color=theme.SURFACE)),
                    hovertemplate=f"Other: {sign}%{{y:,.1f}}bn"
                                  "<extra></extra>")
    fig.update_layout(**figures.base_layout(
        height=330, barmode="relative",
        bargap=max(0.45, 1 - 0.1 * len(x)), hovermode="x unified",
        margin=dict(l=46, r=12, t=10, b=30), legend=_legend(),
        xaxis=quarter_axis(x),
        yaxis=dict(gridcolor=theme.LINE_SOFT, zerolinecolor=theme.CHART_ZERO,
                   tickprefix=sign, ticksuffix="bn",
                   tickformat=",~g")))
    return fig


def growth_chart(book: Book, structure: str, company: dict) -> go.Figure:
    periods, _names, colours = _series(book, structure)
    fig, any_line = go.Figure(), False
    grown = {u: [_growth(book, structure, u, p) for p in periods]
             for u in colours}
    keep = [i for i in range(len(periods))
            if any(g[i] is not None for g in grown.values())]
    x = _labels([periods[i] for i in keep], company)
    for unit, colour in colours.items():
        y = [grown[unit][i] for i in keep]
        if not any(v is not None for v in y):
            continue
        any_line = True
        fig.add_scatter(name=unit, x=x, y=y, mode="lines+markers",
                        line=dict(color=colour, width=2),
                        marker=dict(size=8, color=colour, line=dict(
                            width=2, color=theme.SURFACE)),
                        hovertemplate=f"{unit}: %{{y:+.0%}}<extra></extra>")
    if not any_line:
        return figures.empty("No quarter has a year-earlier figure yet", 200)
    fig.add_hline(y=0, line=dict(color=theme.CHART_ZERO, width=1))
    fig.update_layout(**figures.base_layout(
        height=330, hovermode="x unified", legend=_legend(),
        margin=dict(l=46, r=12, t=10, b=30),
        xaxis=quarter_axis(x),
        yaxis=dict(gridcolor=theme.LINE_SOFT, zeroline=False,
                   tickformat="+.0%")))
    return fig


def _growth(book, structure, unit, period):
    from core.unit_history import growth
    return growth(book.value(structure, unit, REVENUE, period),
                  book.value(structure, unit, REVENUE,
                             book.year_before(period)))


def quarter_axis(labels: list[str], most: int = 12) -> dict:
    """Two-line quarter labels, so twelve fit without tilting. A narrow
    chart shows fewer (`most`), counted back from the newest."""
    step = -(-len(labels) // most) or 1
    shown = labels[::-1][::step][::-1]
    return dict(type="category", showgrid=False, tickmode="array",
                tickvals=shown, tickangle=0, tickfont=dict(size=10),
                ticktext=[t.replace(" ", "<br>") for t in shown])


def _legend():
    return dict(orientation="h", y=-0.2, yanchor="top", x=0,
                font=dict(size=11), traceorder="normal")


# --- which company -----------------------------------------------------------

@callback(Output(cui.STORE, "data", allow_duplicate=True),
          Input("co-unit-company", "value"), prevent_initial_call=True)
def _remember(shown):
    return shown or no_update


@callback(Output("co-unit-structure", "options"),
          Output("co-unit-structure", "value"),
          Output("co-unit-structure-box", "style"),
          Output("co-unit-none", "children"), Output("co-unit-body", "style"),
          Output("co-unit-currency-box", "style"),
          Output("co-unit-currency", "options"),
          Input("co-unit-company", "value"), Input("co-unit-refresh", "data"),
          State("co-unit-structure", "value"))
def _structures(company_id, _refresh, now):
    hide = {"display": "none"}
    c = repo.company(company_id)
    if not c:
        return [], None, hide, None, hide, hide, no_update
    book = Book(urepo.values(c["id"]), c["year_end_month"])
    found = book.structures()
    if not found:
        return [], None, hide, card("Business units", tui.empty(
            _why_empty(c)), help_key="companies.business-units.table"), hide, \
            hide, no_update
    sign = _layout(c).currency
    options = [{"label": _structure_name(book, s, c, i == 0), "value": s,
                "title": s} for i, s in enumerate(found)]
    return (options, now if now in found else found[0],
            {} if len(found) > 1 else hide, None, {},
            hide if sign == "$" else {"alignSelf": "flex-end"},
            [{"label": "US dollars", "value": DOLLARS},
             {"label": sign, "value": "own"}])


def _why_empty(c: dict) -> str:
    if c["id"] not in units.LAYOUTS:
        return (f"There is no reader for {c['name']} yet. Ask Claude to add "
                "one.")
    if urepo.readings(c["id"], "waiting"):
        return "Nothing saved yet. Confirm the figures below first."
    return ("Nothing read yet. Press Check for new on Overview; the first "
            "time it reads three years of reports.")


def _structure_name(book: Book, s: str, c: dict, current: bool) -> str:
    periods = book.periods(s)
    if not periods:
        return s
    span = f"{cui.label(periods[-1], c)} to {cui.label(periods[0], c)}"
    return f"{'Current' if current else 'Earlier'} units, {span}"


@callback(Output("co-unit-period", "options"), Output("co-unit-period", "value"),
          Input("co-unit-structure", "value"), Input("co-unit-refresh", "data"),
          State("co-unit-company", "value"), State("co-unit-period", "value"),
          State("co-unit-period", "options"))
def _periods(structure, _refresh, company_id, now, before):
    c = repo.company(company_id)
    if not c or not structure:
        return [], None
    book = Book(urepo.values(c["id"]), c["year_end_month"])
    periods = book.periods(structure)
    if before and now == before[0]["value"]:
        now = None               # was on the newest: move on to the new one
    return ([{"label": cui.label(p, c), "value": p} for p in periods],
            now if now in periods else periods[0] if periods else None)


@callback(Output("co-unit-table", "children"),
          Input("co-unit-period", "value"), Input("co-unit-span", "value"),
          Input("co-unit-structure", "value"), Input("co-unit-refresh", "data"),
          Input("co-unit-currency", "value"),
          State("co-unit-company", "value"))
def _table(period, span, structure, _refresh, currency, company_id):
    c = repo.company(company_id)
    if not (c and structure and period):
        return None
    layout = _layout(c)
    book, sign = _view(c, structure, currency)
    if period not in book.periods(structure):
        return tui.empty("No US dollar figure for this quarter. Pick "
                         f"{layout.currency} above.")
    twelve = span == "year"
    parts = [unit_table(book, structure, period, twelve, layout, sign=sign)]
    for lines in book.structures(structure):
        if period not in book.periods(lines):
            continue
        line = layout.line
        name = (line.total or line.within) if line else None
        parts += [html.Div(layout.line.title if layout.line else "Lines",
                           className="co-subhead"),
                  unit_table(book, lines, period, twelve, layout,
                             name or "Group", sign)]
        break
    foot = [_source(c["id"], book, structure, period), layout.note or None]
    parts.append(html.Div([html.Div(f) for f in foot if f],
                          className="yt-meta", style={"marginTop": "12px"}))
    return html.Div(parts)


@callback(Output("co-unit-size", "figure"), Output("co-unit-growth", "figure"),
          Output("co-line-size", "figure"), Output("co-line-growth", "figure"),
          Output("co-unit-lines-box", "style"),
          Input("co-unit-structure", "value"), Input("co-unit-refresh", "data"),
          Input("co-unit-currency", "value"),
          State("co-unit-company", "value"))
def _charts(structure, _refresh, currency, company_id):
    c = repo.company(company_id)
    hide, blank = {"display": "none"}, figures.empty(height=200)
    if not (c and structure):
        return blank, blank, blank, blank, hide
    book, sign = _view(c, structure, currency)
    lines = book.structures(structure)[:1]
    return (size_chart(book, structure, c, sign), growth_chart(book, structure, c),
            size_chart(book, lines[0], c, sign) if lines else blank,
            growth_chart(book, lines[0], c) if lines else blank,
            {} if lines else hide)
