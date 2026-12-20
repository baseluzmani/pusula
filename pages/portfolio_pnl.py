"""
Portfolio - P&L tab.

Shows P&L per holding - value today plus everything taken out, less
everything paid in - from the verified core.finance engine (commission-aware,
composite-priced), with Period return and XIRR from core.roce. Two
display modes (full / compact), open vs closed positions, and per-period
return columns (1D/1W/1M/3M/YTD) heat-shaded against the spread across
holdings. A totals row sums value, P&L and the 1-day GBP move.

Performance: the legacy tab called calc_return five-plus times per row, each
rescanning the 194k-row price frame. Here latest prices and period returns
are computed once as maps (core.finance.latest_price_map / returns_map) and
looked up per row.

Numbers are validated to match the legacy P&L tab (see tests/parity.py).
"""

from __future__ import annotations

import dash
from dash import html, dcc, callback, Input, Output, State
import pandas as pd

from core import theme, finance as fin
from core.repo import portfolio as repo
from core.roce import MIN_DAYS_TO_ANNUALISE, held_days, roce_map
from ui.help import help_title
from ui import export

def render():
    return html.Div([
        html.Div([
            html.Div([
                help_title("Profit & Loss", "portfolio.pnl.table",
                           {"fontSize": "17px", "fontWeight": 700,
                            "color": theme.INK}),
                html.Div("P&L per holding in GBP: value today plus money "
                         "taken out, less money put in.",
                         style={"fontSize": "12px", "color": theme.SLATE,
                                "marginTop": "2px"}),
            ]),
            html.Div([
                html.Button("Show closed", id="pnl-closed-btn", n_clicks=0,
                            style=_btn(False)),
                html.Button("Compact view", id="pnl-compact-btn", n_clicks=0,
                            style=_btn(False, alt=True)),
                export.csv_button("pnl", "Download the P&L table as CSV "
                                  "(all columns, closed rows if shown)"),
            ], style={"display": "flex", "gap": "8px",
                      "alignItems": "center"}),
        ], style={"display": "flex", "justifyContent": "space-between",
                  "alignItems": "flex-start", "marginBottom": "14px"}),

        dcc.Store(id="pnl-closed", data=False),
        dcc.Store(id="pnl-compact", data=False),
        html.Div(html.Div(id="pnl-table"),
                 style={**theme.CARD, "overflow": "auto", "padding": "0",
                        "maxHeight": "calc(100vh - 190px)"}),
    ])


def _btn(active, alt=False):
    on = (theme.NEGATIVE if not alt else "#D06018")
    return {"background": (on if active else theme.INK), "color": "#fff",
            "border": "none", "borderRadius": "4px", "padding": "6px 14px",
            "fontSize": "11px", "fontWeight": 600, "cursor": "pointer"}


# --- toggles --------------------------------------------------------------

@callback(
    Output("pnl-closed", "data"), Output("pnl-closed-btn", "children"),
    Output("pnl-closed-btn", "style"),
    Input("pnl-closed-btn", "n_clicks"), State("pnl-closed", "data"),
    prevent_initial_call=True,
)
def _toggle_closed(_, state):
    s = not state
    return s, ("Hide closed" if s else "Show closed"), _btn(s)


@callback(
    Output("pnl-compact", "data"), Output("pnl-compact-btn", "children"),
    Output("pnl-compact-btn", "style"),
    Input("pnl-compact-btn", "n_clicks"), State("pnl-compact", "data"),
    prevent_initial_call=True,
)
def _toggle_compact(_, state):
    s = not state
    return s, ("Full view" if s else "Compact view"), _btn(s, alt=True)


# --- the table ------------------------------------------------------------

@callback(
    Output("pnl-table", "children"),
    Input("pnl-closed", "data"), Input("pnl-compact", "data"),
)
def _table(show_closed, compact):
    d = _data()
    if isinstance(d, str):
        return _msg(d)
    df, instruments, price_map, ret_map, rates, roce_by_id = d
    open_df = df[df["qty"] > 0]
    closed_df = df[df["qty"] == 0]

    # Heat ranges: min/max of each period across open holdings.
    ranges = _ranges(open_df, ret_map)

    body = []
    for r in open_df.to_dict("records"):
        body.append(_row(r, instruments, price_map, ret_map, rates, ranges,
                         compact, closed=False, roce_by_id=roce_by_id))

    if not closed_df.empty:
        closed_pnl = closed_df["pnl"].dropna().sum()
        if show_closed:
            span = 8 if compact else 15
            body.append(html.Tr([html.Td(
                f"CLOSED POSITIONS ({len(closed_df)})", colSpan=span,
                style={"padding": "6px 10px", "fontSize": "10px",
                       "fontWeight": 700, "color": theme.SLATE,
                       "background": theme.SURFACE})]))
            for r in closed_df.to_dict("records"):
                body.append(_row(r, instruments, price_map, ret_map, rates,
                                 ranges, compact, closed=True,
                                 roce_by_id=roce_by_id))
        else:
            body.append(_closed_summary(len(closed_df), closed_pnl, compact))

    body.append(_totals(df, ret_map, compact))

    return html.Table([_header(compact), html.Tbody(body)],
                      style={"width": "100%", "borderCollapse": "collapse"})

def _data():
    """Everything the table is drawn from, shared with its CSV:
    (positions sorted by value, instruments, price_map, ret_map, rates,
    roce_by_id), or a message string when there is nothing to show."""
    instruments = repo.instruments()
    txns = repo.transactions()
    if txns.empty:
        return "No transactions found."

    # Only the funds the ledger mentions, plus the FX crosses fx_rates reads.
    # Composites are priced from the table too, so they come in by name.
    wanted = set(txns["fund_id"]) | {"YF:GBPUSD=X", "YF:GBPTRY=X"}
    prices = repo.prices(fund_ids=wanted)

    rates = fin.fx_rates(prices)
    gbpusd = rates["USD"]
    price_map = fin.latest_price_map(prices)

    ret_map = fin.returns_map(prices)
    # Recomputed every render like everything else on this page, so a newly
    # entered transaction is reflected immediately.
    roce_by_id = roce_map()

    rows = _compute(txns, instruments, price_map, rates, gbpusd)
    if not rows:
        return "No positions to show."

    df = pd.DataFrame(rows).sort_values("current_value", ascending=False,
                                        na_position="last")
    return df, instruments, price_map, ret_map, rates, roce_by_id


def _compute(txns, instruments, price_map, rates, gbpusd):
    rows = []
    for fid, g in txns.groupby("fund_id", sort=False):
        inst = instruments.get(fid, {})
        punit = inst.get("price_unit", "pound")
        curr = inst.get("currency", "GBP")

        tmp = fin.position_pnl(g, None)
        if tmp["qty"] <= 0:
            cur = None
        elif fid.startswith(("ASSET:", "LIABILITY:")):
            # The house and the mortgage have no meaningful cost basis: their
            # transactions are milestones, not purchases. Skipped rather than
            # priced, or the house reads as a 100% loss against a cost that
            # was never paid.
            continue
        elif fid.startswith("CASH:"):
            cur = 1.0
        else:
            # Composites need no branch of their own: their price is written
            # into prices in GBP by importers/composites.py, so price_map
            # holds it like any other instrument.
            cur = fin.to_gbp(price_map.get(fid), punit, curr, gbpusd, rates)    

        res = fin.position_pnl(g, cur)
        if res["pnl"] is None:
            continue
        res["fund_id"] = fid
        res["Fund"] = inst.get("name", fid)
        res["Category"] = inst.get("category", "\u2014")
        rows.append(res)
    return rows

def _ranges(open_df, ret_map):
    out = {}
    for period in ("1D", "1W", "1M", "3M", "YTD"):
        vals = [ret_map.get(fid, {}).get(period) for fid in open_df["fund_id"]]
        vals = [v for v in vals if v is not None]
        out[period] = (min(vals), max(vals)) if vals else (0, 0)
    return out


# --- row rendering --------------------------------------------------------

def _header(compact):
    def th(c, i):
        return html.Th(c, style={"background": theme.INK, "color": "#fff",
                       "padding": "6px 10px", "fontSize": "10px",
                       "fontWeight": 600, "position": "sticky", "top": 0,
                       "textAlign": "left" if i == 0 else "right",
                       "whiteSpace": "nowrap"})
    if compact:
        cols = ["Fund", "Price", "1D", "1D %", "1W %", "1M %", "3M %", "YTD %"]
    else:
        cols = ["Fund", "Category", "Price", "Net cost", "Qty", "Value",
                "P&L", "Period", "XIRR", "1D", "1D %", "1W %", "1M %", "3M %", "YTD %"]
    return html.Thead(html.Tr([th(c, i) for i, c in enumerate(cols)]))


def _fmt(v, symbol="", suffix=""):
    if v is None:
        return "\u2014"
    return (f"{symbol}{v:,.2f}{suffix}" if abs(v) < 100
            else f"{symbol}{v:,.0f}{suffix}")


def _native_price(price, fid, instruments):
    if price is None:
        return "\u2014"
    inst = instruments.get(fid, {})
    punit = inst.get("price_unit", "pound")
    sym = {"GBP": "\u00A3", "USD": "$", "TRY": "\u20BA"}.get(
        inst.get("currency", "GBP"), "")
    if punit == "pence":
        return _fmt(price, suffix="p")
    if punit == "point":
        return _fmt(price)
    return _fmt(price, symbol=sym)

def _net_cost_td(pos, instruments):
    """Net cost per unit from the ROCE engine, in the instrument's own unit:
    everything paid in less sell proceeds and dividends, over units held."""
    if pos is None or pos.error:
        return html.Td("\u2014", style=_num_td(theme.NEUTRAL))
    inst = instruments.get(pos.instrument, {})
    return html.Td(
        fin.fmt_native_cost(pos.net_cost_native, pos.qty, pos.currency,
                            inst.get("price_unit")),
        style=_num_td(theme.NEUTRAL),
        title="Break-even per unit: cost paid in, less sell proceeds and "
              "dividends, divided by units held")

def _ret_td(v, rng):
    return html.Td(f"{v:+.1f}%" if v is not None else "\u2014",
                   style={"padding": "4px 8px", "fontSize": "10.5px",
                          "textAlign": "center", "fontWeight": 600, **theme.NUM,
                          "background": (theme.heat_rgb(v) if v is not None
                                         else "transparent"),
                          "color": theme.INK})

def _return_td(pos, attr):
    """One Period / XIRR cell from core.roce. Em dash when there is no
    solvable return (no mark, or a same-day round trip).

    XIRR is greyed and italicised below the minimum holding period rather
    than blanked, with the span on hover, so a short-dated yearly rate is
    visibly unreliable instead of looking like a missing value.
    """
    v = None if pos is None or pos.error else getattr(pos, attr)
    if v is None:
        return html.Td("\u2014", style=_num_td(theme.NEUTRAL))

    short = attr == "xirr" and pos.days_deployed < MIN_DAYS_TO_ANNUALISE
    colour = theme.NEUTRAL if short else (
        theme.POSITIVE if v >= 0 else theme.NEGATIVE)
    style = _num_td(colour, weight=600)
    if short:
        style = {**style, "fontStyle": "italic"}
    span = ""
    if pos.start_date is not None and pos.end_date is not None:
        days = held_days(pos.days_deployed, pos.qty > 0)
        span = f"{pos.start_date:%d %b %Y} to {pos.end_date:%d %b %Y}, {days:,} days held"
    tip = ("Period return: the XIRR compounded over the days held. "
           if attr == "period_return" else
           "XIRR: annual money-weighted return from the dated cash flows. ")
    return html.Td(f"{v * 100:+.1f}%", style=style, title=tip + span)

def _row(r, instruments, price_map, ret_map, rates, ranges, compact, closed, roce_by_id):
    fid = r["fund_id"]
    pnl = r["pnl"]
    pct = r["pnl_pct"]
    colour = theme.POSITIVE if (pnl or 0) >= 0 else theme.NEGATIVE
    name = r["Fund"]
    ndisp = name if len(name) <= 35 else name[:35] + "\u2026"
    cp = price_map.get(fid)
    rr = ret_map.get(fid, {})
    r1d = rr.get("1D")

    price_c = html.Td(_native_price(cp, fid, instruments),
                      style=_num_td(theme.SLATE))
    name_c = html.Td(html.Span(ndisp, title=name),
                     style={"padding": "5px 10px", "fontSize": "12px",
                            "color": theme.INK, "whiteSpace": "nowrap"})

    val = r["current_value"]
    if val is not None and pd.isna(val):
        val = None          # a closed position's value arrives as NaN
    d1_gbp = (val * r1d / 100) if (val and r1d is not None) else None
    d1_c = html.Td(f"{d1_gbp:+,.0f}" if d1_gbp is not None else "\u2014",
                   style=_num_td(theme.POSITIVE if (r1d or 0) >= 0
                                 else theme.NEGATIVE, weight=600))
    ret_cells = [_ret_td(rr.get("1D"), ranges["1D"]),
                 _ret_td(rr.get("1W"), ranges["1W"]),
                 _ret_td(rr.get("1M"), ranges["1M"]),
                 _ret_td(rr.get("3M"), ranges["3M"]),
                 _ret_td(rr.get("YTD"), ranges["YTD"])]

    if compact:
        cells = [name_c, price_c, d1_c] + ret_cells
    else:
        qty = r["qty"]
        qty_disp = ("\u2014" if qty <= 0 else
                    (f"{qty:,.2f}".rstrip("0").rstrip(".") if qty < 100
                     else f"{qty:,.0f}"))
        val_disp = (f"{val:,.0f}" if val else
                    ("Closed" if qty == 0 else "N/A"))
        cells = [
            name_c,
            html.Td(r["Category"], style={"padding": "5px 10px",
                    "fontSize": "10px", "textAlign": "center",
                    "color": theme.SLATE}),
            price_c,
            _net_cost_td(roce_by_id.get(fid), instruments),
            html.Td(qty_disp, style=_num_td(theme.TEXT)),
            html.Td(val_disp, style=_num_td(theme.INK, weight=600)),
            html.Td(f"{pnl:+,.0f}" if pnl is not None else "N/A",
                    style=_num_td(colour, weight=700)),
            _return_td(roce_by_id.get(fid), "period_return"),
            _return_td(roce_by_id.get(fid), "xirr"),
            d1_c,
        ] + ret_cells

    bg = theme.SURFACE if closed else "transparent"
    return html.Tr(cells, style={"borderBottom": f"1px solid {theme.LINE}",
                                 "background": bg})


def _num_td(colour, weight=400):
    return {"padding": "5px 10px", "fontSize": "11.5px", "textAlign": "right",
            **theme.NUM, "fontWeight": weight, "color": colour}


def _closed_summary(count, pnl, compact):
    span = 8 if compact else 5
    colour = theme.POSITIVE if pnl >= 0 else theme.NEGATIVE
    cells = [html.Td(f"Closed positions ({count})", colSpan=span,
             style={"padding": "5px 10px", "fontSize": "12px",
                    "color": theme.NEUTRAL, "fontStyle": "italic"})]
    if not compact:
        cells += [
            html.Td("Closed", style=_num_td(theme.NEUTRAL)),
            html.Td(f"{pnl:+,.0f}", style=_num_td(colour, weight=700)),
            html.Td("\u2014", colSpan=8, style=_num_td(theme.NEUTRAL)),
        ]
    return html.Tr(cells, style={"borderBottom": f"1px solid {theme.LINE}",
                                 "background": theme.SURFACE})


def _totals(all_df, ret_map, compact):
    # Sum P&L over ALL positions (open + closed) to match legacy — closed
    # realised P&L belongs in the total. Value and 1D come from open only.
    open_df = all_df[all_df["qty"] > 0]
    total_value = open_df["current_value"].dropna().sum()
    total_pnl = all_df["pnl"].dropna().sum()
    total_1d = 0.0
    for r in open_df.to_dict("records"):
        v = r["current_value"]; d = ret_map.get(r["fund_id"], {}).get("1D")
        if v and d is not None:
            total_1d += v * d / 100

    pc = theme.POSITIVE if total_pnl >= 0 else theme.NEGATIVE
    dc = theme.POSITIVE if total_1d >= 0 else theme.NEGATIVE
    tb = {"padding": "7px 10px", "fontSize": "12px", "textAlign": "right",
          **theme.NUM, "fontWeight": 700, "borderTop": f"2px solid {theme.INK}"}

    if compact:
        return html.Tr([
            html.Td("TOTAL", style={**tb, "textAlign": "left"}),
            html.Td("", style={"borderTop": f"2px solid {theme.INK}"}),
            html.Td(f"{total_1d:+,.0f}", style={**tb, "color": dc}),
            html.Td("", colSpan=5, style={"borderTop": f"2px solid {theme.INK}"}),
        ])
    return html.Tr([
        html.Td("TOTAL", colSpan=5, style={**tb, "textAlign": "left"}),
        html.Td(f"{total_value:,.0f}", style=tb),
        html.Td(f"{total_pnl:+,.0f}", style={**tb, "color": pc}),
        # A portfolio return is not the sum or the average of the columns
        # above - it needs every position's cash flows pooled and solved once.
        # Left blank rather than showing a number that does not mean anything.
        html.Td("\u2014", style={**tb, "color": theme.NEUTRAL}),
        html.Td("\u2014", style={**tb, "color": theme.NEUTRAL}),
        html.Td(f"{total_1d:+,.0f}", style={**tb, "color": dc}),
        html.Td("", colSpan=5, style={"borderTop": f"2px solid {theme.INK}"}),
    ])


def _msg(text):
    return html.P(text, style={"color": theme.NEUTRAL, "fontSize": "12px",
                               "padding": "14px"})


# --- CSV export (ui/export.py) ----------------------------------------------
# Same _data() as the table. Always the full column set - compact is a view
# choice - and closed positions only when "Show closed" is on.

PERIODS = ("1D", "1W", "1M", "3M", "YTD")


def _rate(pos, attr):
    """As the table: blank when there is no solvable return."""
    if pos is None or pos.error:
        return None
    return getattr(pos, attr)


def _net_cost(pos, inst):
    """Net cost per unit on the price's own scale, as the table shows it."""
    if pos is None or pos.error:
        return None
    return fin.native_cost_value(pos.net_cost_native, pos.qty, pos.currency,
                                 inst.get("price_unit"))


def _net_cash_in(value, pnl, closed):
    """Everything paid in less everything taken out, from value and P&L
    (P&L = value - net cash in). None when the value is unknown."""
    if pnl is None or pd.isna(pnl):
        return None
    if closed:
        return -pnl
    if value is None or pd.isna(value):
        return None
    return value - pnl


def pnl_frame(show_closed) -> pd.DataFrame:
    d = _data()
    if isinstance(d, str):
        return pd.DataFrame()
    df, instruments, price_map, ret_map, _rates, roce_by_id = d
    parts = [df[df["qty"] > 0]]
    if show_closed:
        parts.append(df[df["qty"] == 0])
    out = []
    for r in pd.concat(parts).to_dict("records"):
        fid = r["fund_id"]
        inst = instruments.get(fid, {})
        pos = roce_by_id.get(fid)
        rr = ret_map.get(fid, {})
        value = r["current_value"]
        r1d = rr.get("1D")
        closed = r["qty"] == 0
        line = {
            "fund_id": fid,
            "Fund": r["Fund"],
            "Category": r["Category"],
            "Status": "closed" if closed else "open",
            "CCY": inst.get("currency", "GBP"),
            "Price unit": inst.get("price_unit", "pound"),
            "Price": price_map.get(fid),
            "Net cost": _net_cost(pos, inst),
            "Qty": r["qty"],
            "Value GBP": value,
            # Paid in less taken out: what is left of your own money in it.
            "Net cash in GBP": _net_cash_in(value, r["pnl"], closed),
            "P&L GBP": r["pnl"],
            "Period return": _rate(pos, "period_return"),
            "XIRR": _rate(pos, "xirr"),
            "1D GBP": (value * r1d / 100) if (value and r1d is not None)
                      else None,
        }
        for period in PERIODS:
            line[f"{period} %"] = export.pct(rr.get(period))
        out.append(line)
    return pd.DataFrame(out)


@callback(export.download("pnl"), export.clicked("pnl"),
          State("pnl-closed", "data"), prevent_initial_call=True)
def _csv(_n, show_closed):
    df = pnl_frame(show_closed)
    return export.send(df, "pnl",
                       money=[c for c in df.columns if c.endswith(" GBP")])
