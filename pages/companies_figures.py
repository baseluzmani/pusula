"""
Companies -> Key figures: the same figures for every company.

    Figures to confirm   only when something waits (pages/companies_review.py)
    Valuation            at today's price, on the last twelve months, and on
                         Yahoo's forecasts
    Key figures          by quarter, or for the twelve months to it
    Three charts         revenue, operating margin, free cash flow and capex
    Type or correct      an editable grid (pages/companies_review.py)

Definitions are in core/company_ratios.py, sources in core/company_figures.py.
"""

from __future__ import annotations

import plotly.graph_objects as go
from dash import html, dcc, callback, Input, Output, no_update

from core import company_figures as cf
from core import company_units as units
from core import theme
from core.company_ratios import Figures
from core.repo import companies as repo
from core.repo import company_units as urepo
from core.unit_history import REVENUE
from pages import companies_prices as prices
from pages import companies_review as review
from pages.companies_units import CHART, CONFIG, QUARTERS, money, \
    quarter_axis
from ui import companies as cui
from ui import figures
from ui import tools as tui
from ui.layout import card


def render(company_id=None):
    names = [{"label": c["name"], "value": c["id"]}
             for c in repo.companies(active=None)]
    return html.Div([
        dcc.Store(id="cf-refresh", data=0),
        html.Div([
            tui.field("Company", dcc.Dropdown(
                id="cf-company", options=names, clearable=False,
                value=cui.start_company(company_id)), grow=0,
                min_width="220px"),
            html.Div(dcc.RadioItems(
                id="cf-span", value="year", inline=True,
                options=[{"label": "Last 12 months", "value": "year"},
                         {"label": "Quarter", "value": "quarter"}],
                className="co-radio"), className="tools-field",
                style={"alignSelf": "flex-end"}),
        ], className="tools-row", style={"marginBottom": "16px"}),
        review.panel(KIND),
        html.Div(id="cf-none"),
        html.Div([
            card("Valuation", html.Div(id="cf-value"),
                 help_key="companies.key-figures.valuation"),
            card("Key figures", html.Div(id="cf-table"),
                 help_key="companies.key-figures.table"),
            html.Div([
                card("Revenue", dcc.Graph(id="cf-revenue", config=CONFIG,
                                          style=CHART)),
                card("Operating margin", dcc.Graph(
                    id="cf-margin", config=CONFIG, style=CHART)),
                card("Free cash flow and capex", dcc.Graph(
                    id="cf-cash", config=CONFIG, style=CHART),
                    help_key="companies.key-figures.cash"),
            ], className="co-charts co-three"),
        ], id="cf-body", style={"display": "none"}),
        review.typing(KIND),
    ])


# --- valuation ---------------------------------------------------------------

def times(value, digits=1):
    # + 0.0 turns a rounded -0.0 into 0.0
    return "—" if value is None else \
        f"{round(value, digits) + 0.0:,.{digits}f}"


def percent(value, digits=1):
    return "—" if value is None else f"{times(value * 100, digits)}%"


def _tile(name, value, under=None, warn=False):
    return html.Div([
        html.Div(name, className="co-tile-name"),
        html.Div(value, className="co-tile-value"),
        html.Div(under, className="co-tile-under" + (
            " co-tile-warn" if warn else "")) if under else None,
    ], className="co-tile")


def valuation_tiles(c: dict, f: Figures, market, today=None):
    layout = units.LAYOUTS.get(c["id"]) or units.Layout(
        units.Group("Segments", ""))
    v = prices.valued(c, f, market, layout.currency, today)
    period, ahead = v["period"], v["forward"]
    if v["price"] is None:
        return tui.empty("Pusula has no price for this company yet.")
    tiles = [
        _tile("P/E", times(v["pe"]),
              "includes large gains or losses outside operations"
              if v["odd"] and v["pe"] else "last 12 months, as reported",
              warn=v["odd"] and v["pe"] is not None),
        _tile("Forward P/E", times(ahead["pe"]),
              ahead["problem"] or "next 12 months, Yahoo forecast"),
        _tile("PEG", times(ahead["peg"], 2),
              f"EPS forecast {ahead['growth'] * 100:+.0f}% a year on"
              if ahead["growth"] is not None else None),
        _tile("EV / operating profit", times(v["ev_profit"]),
              "price of the whole business, debt included"),
        _tile("Free cash flow yield", percent(v["fcf_yield"]),
              "free cash flow over market value"),
        _tile("Dividends and buybacks", percent(v["payout_yield"]),
              f"dividends alone {percent(v['dividend_yield'])}"),
        _tile("ROIC", percent(f.roic(period)), "operating profit after tax "
              "over capital"),
        _tile("Net debt / EBITDA", times(f.leverage(period)),
              "below zero is net cash" if (f.leverage(period) or 0) < 0
              else None),
    ]
    if v["premium"] is not None:
        tiles.append(_tile("ADR premium", percent(v["premium"]),
                           "over the share in Taiwan"))
    unit = f" ({v['per_unit']} ordinary shares)" if v["per_unit"] > 1 else ""
    e = v["estimate"]
    foot = [f"Price ${v['price']:,.2f}{unit}, market value "
            f"{money(v['market'], layout.currency)}. Figures to "
            f"{cui.label(period, c)}."]
    if e and e["eps_next"] is not None:
        n = f" from {e['analysts']} analysts" if e["analysts"] else ""
        foot.append(f"Forecasts: Yahoo{n}, {cui.day(e['taken_on'])}; "
                    "refreshed by Check for new.")
    return html.Div([html.Div(tiles, className="co-tiles"),
                     html.Div([html.Div(t) for t in foot],
                              className="yt-meta",
                              style={"marginTop": "12px"})])


# --- the table ---------------------------------------------------------------

# (name in Figures.column, label, how it is shown, strong)
ROWS = (("revenue", "Revenue", "money", True),
        ("revenue_growth", "Growth", "move", False),
        ("op_profit", "Operating profit", "money", True),
        ("margin", "Margin", "percent", False),
        ("net_income", "Net income", "money", True),
        ("eps", "EPS, diluted", "eps", True),
        ("eps_growth", "Growth", "move", False),
        ("op_cash", "Operating cash flow", "money", True),
        ("capex", "Capex", "money", False),
        ("free_cash", "Free cash flow", "money", True),
        ("dividends", "Dividends", "money", False),
        ("buybacks", "Buybacks", "money", False),
        ("shares", "Shares, diluted", "shares", False),
        ("net_debt", "Net debt", "money", True),
        ("leverage", "Net debt / EBITDA, 12 m", "times", False),
        ("cover", "Interest cover", "times", False),
        ("roic", "ROIC, 12 m", "percent", False))


def _show(value, how, sign):
    if value is None:
        return html.Span("—", style={"color": theme.NEUTRAL})
    if how == "money":
        return money(value, sign)
    if how == "move":
        return cui.move(value)
    if how == "percent":
        return percent(value)
    if how == "eps":
        return f"{'-' if value < 0 else ''}{sign}{abs(value):,.2f}"
    if how == "shares":
        return f"{value:,.0f}m"
    return times(value)


def figure_table(c: dict, f: Figures, twelve: bool, sign: str):
    periods = f.periods()[:QUARTERS]
    columns = [f.column(p, twelve) for p in periods]
    keep = [i for i, col in enumerate(columns) if col["revenue"] is not None]
    if not keep:
        return tui.empty("Four quarters in a row are needed for this view.")
    head = ["", *[cui.label(periods[i], c) for i in keep]]
    body = [[html.Strong(label) if strong else html.Span(
        label, className="co-indent"),
        *[_show(columns[i][name], how, sign) for i in keep]]
        for name, label, how, strong in ROWS]
    return html.Div(cui.table(head, body, numeric=set(head[1:])),
                    className="co-figures")


# --- charts ------------------------------------------------------------------

def _shown(c, f, twelve):
    got = [(cui.label(p, c), f.column(p, twelve))
           for p in f.periods()[:QUARTERS][::-1]]
    got = [(label, col) for label, col in got if col["revenue"] is not None]
    return [g[0] for g in got], [g[1] for g in got]


def _bn(columns, name):
    return [None if c[name] is None else c[name] / 1000 for c in columns]


def _money_axis(sign):
    return dict(gridcolor=theme.LINE_SOFT, zerolinecolor=theme.CHART_ZERO,
                tickprefix=sign, ticksuffix="bn", tickformat=",~g")


def charts(c: dict, f: Figures, twelve: bool, sign: str) -> tuple:
    x, columns = _shown(c, f, twelve)
    if not x:
        blank = figures.empty("Not enough quarters", 200)
        return blank, blank, blank
    base = dict(height=330, margin=dict(l=52, r=12, t=10, b=30),
                xaxis=quarter_axis(x, 6), hovermode="x unified")
    revenue = go.Figure(go.Bar(
        x=x, y=_bn(columns, "revenue"), marker_color=theme.SERIES[0],
        hovertemplate=f"{sign}%{{y:,.1f}}bn<extra></extra>"))
    revenue.update_layout(**figures.base_layout(
        **base, bargap=max(0.45, 1 - 0.1 * len(x)), yaxis=_money_axis(sign)))
    margin = go.Figure(go.Scatter(
        x=x, y=[col["margin"] for col in columns], mode="lines+markers",
        line=dict(color=theme.SERIES[0], width=2),
        marker=dict(size=8, line=dict(width=2, color=theme.SURFACE)),
        hovertemplate="%{y:.1%}<extra></extra>"))
    margin.update_layout(**figures.base_layout(
        **base, yaxis=dict(gridcolor=theme.LINE_SOFT, tickformat=".1%",
                           zerolinecolor=theme.CHART_ZERO)))
    cash = go.Figure()
    for name, label, colour in (
            ("free_cash", "Free cash flow", theme.SERIES[0]),
            ("capex", "Capex", theme.SERIES[1])):
        cash.add_bar(x=x, y=_bn(columns, name), name=label,
                     marker=dict(color=colour, line=dict(
                         width=1, color=theme.SURFACE)),
                     hovertemplate=f"{label}: {sign}%{{y:,.1f}}bn"
                                   "<extra></extra>")
    cash.update_layout(**figures.base_layout(
        **base, barmode="group", bargap=0.35, yaxis=_money_axis(sign),
        legend=dict(orientation="h", y=-0.2, yanchor="top", x=0,
                    font=dict(size=11))))
    return revenue, margin, cash


# --- showing it --------------------------------------------------------------

@callback(Output(cui.STORE, "data", allow_duplicate=True),
          Input("cf-company", "value"), prevent_initial_call=True)
def _remember(shown):
    return shown or no_update


@callback(Output("cf-none", "children"), Output("cf-body", "style"),
          Output("cf-value", "children"), Output("cf-table", "children"),
          Output("cf-revenue", "figure"), Output("cf-margin", "figure"),
          Output("cf-cash", "figure"),
          Input("cf-company", "value"), Input("cf-span", "value"),
          Input("cf-refresh", "data"))
def _page(company_id, span, _refresh):
    c = repo.company(company_id)
    hide, blank = {"display": "none"}, figures.empty(height=200)
    if not c:
        return None, hide, None, None, blank, blank, blank
    f = prices.figures(c)
    if not f.periods():
        why = "Nothing saved yet. Confirm the figures above first." \
            if urepo.readings(c["id"], "waiting", urepo.FIGURES) else \
            "Nothing read yet. Press Check for new on Overview."
        return (card("Key figures", tui.empty(why),
                     help_key="companies.key-figures.table"),
                hide, None, None, blank, blank, blank)
    layout = units.LAYOUTS.get(c["id"])
    sign = layout.currency if layout else "$"
    twelve = span == "year"
    note = cf.NOTES.get(c["id"])
    foot = ["Fourth quarters, and most quarters of cash flow, are worked out "
            "from year-to-date figures.", note]
    table = html.Div([figure_table(c, f, twelve, sign), html.Div(
        [html.Div(t) for t in foot if t], className="yt-meta",
        style={"marginTop": "12px"})])
    return (None, {}, valuation_tiles(c, f, prices.Market()), table,
            *charts(c, f, twelve, sign))


# --- confirming and typing -----------------------------------------------------

def _book(rows, month):
    return Figures(rows, month).book


def _tables(book, c):
    return [{"label": "All key figures", "value": cf.STRUCTURE}] \
        if book.periods(cf.STRUCTURE) else []


def _cell(book, name, period):
    kind = cf.FIGURES[name][1]
    if kind == "flow":
        return book.value(cf.STRUCTURE, name, REVENUE, period)
    cell = book._cum.get((cf.STRUCTURE, name, cf.LEVEL, period,
                          0 if kind == "balance" else 3))
    return cell.value if cell else None


def _grid(book, _structure, c, extra=None):
    """One row per figure, quarters newest first. The row's id carries the
    figure's name; "measure" and "unit" are what the shared grid shows."""
    periods = book.periods(cf.STRUCTURE)
    if extra and extra not in periods:
        periods = sorted([extra, *periods], reverse=True)
    columns = [{"name": "Figure", "id": "unit", "editable": False}]
    columns += [{"name": cui.label(p, c), "id": p, "type": "numeric",
                 "format": {"specifier": ",.6~g"}} for p in periods]
    rows = []
    for name, (label, _kind) in cf.FIGURES.items():
        row = {"id": name, "unit": label}
        for p in periods:
            v = _cell(book, name, p)
            row[p] = None if v is None else round(v, 2 if name == "eps"
                                                  else 0)
        rows.append(row)
    return columns, rows


def _changes(before, after, _structure):
    old, out = {r["id"]: r for r in before}, []
    for r in after or []:
        was = old.get(r.get("id"), {})
        for p in was:
            value = review._float(r.get(p))
            if p in ("id", "unit") or value is None or value == was[p]:
                continue
            out.append(cf.row(r["id"], p, 3, value))
    return out


def _slip(before, typed, c):
    """Ten times anything in the figure's own row is a typing slip."""
    known = {r["id"]: [abs(v) for k, v in r.items()
                       if k not in ("id", "unit") and v] for r in before}
    for t in typed:
        others = known.get(t["unit"])
        if others and abs(t["value"]) > 10 * max(others):
            return (f"{cf.FIGURES[t['unit']][0]} "
                    f"{cui.label(t['period_end'], c)} is {t['value']:,.0f}, "
                    "far above anything in its row. Nothing was saved - "
                    "correct that cell first.")
    return None


KIND = review.Kind(
    name=urepo.FIGURES, prefix="cf", company="cf-company",
    refresh="cf-refresh", help="companies.key-figures",
    good="Complete", bad="Check this",
    foot="In millions, EPS in units. Money going out is positive. Change a "
         "cell to correct it before saving.",
    tables=_tables, grid=_grid, changes=_changes, slip=_slip,
    after=lambda book, typed, c: "", book=_book)
review.register(KIND)
