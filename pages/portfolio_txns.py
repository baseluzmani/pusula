"""
Portfolio - Transactions tab.

A filterable ledger of every trade, with live pricing per row: what the
position cost in GBP, what it is worth now, and the resulting P&L. Read-only -
entering transactions lives on the Portfolio tab.

Filters: account (multi-select, inactive accounts included, plus "(no
account)" when some trades have none), vehicle (Stock / ETF / Fund / Other,
from instruments.vehicle - set on Data -> Instruments), fund (multi-select,
narrowed to the funds traded in the chosen accounts and vehicle), date from
(defaults to the start of the current month), date to, and type. The totals
row adds up whatever the filters leave, so it gives the P&L of one account or
of single stocks only.

Performance
-----------
The legacy tab called get_latest_price(df_combined, fund_id) once per row, and
each call scanned the whole ~194k-row price frame. With no start date that is
~570 full scans, which is why it crawled. Here every fund's latest price is
resolved once via core.finance.latest_price_map and each row does a dict
lookup instead.

Commission
----------
Commission is included in Cost GBP - it raises the cost of a BUY and reduces
the proceeds of a SELL - and also shown in its own column, converted to GBP,
so you can see how much of the cost was fees. The two are not additive: the
Commission column is a breakdown of Cost GBP, not an extra charge on top.
Rows predating the commission column carry 0, so their figures are unchanged.
"""

from __future__ import annotations

from datetime import date

import dash
from dash import html, dcc, callback, Input, Output, State
import pandas as pd

from core import theme, finance as fin
from core.repo import portfolio as repo
from ui.help import help_icon
from ui import export

TYPE_COLOURS = {"BUY": "#2E6FB5", "SELL": theme.NEGATIVE,
                "DIVIDEND": theme.POSITIVE}

COLUMNS = ["Date", "Fund", "Account", "Type", "Qty", "Price", "Cost GBP",
           "Commission", "Latest price", "Value GBP", "P&L GBP", "P&L %"]
# Left-aligned text columns at the start of the table.
TEXT_COLUMNS = 3


def _month_start() -> str:
    return date.today().replace(day=1).strftime("%Y-%m-%d")


def render():
    return html.Div([
        html.Div([
            html.Div([
                html.Div("Transactions", style={"fontSize": "17px",
                         "fontWeight": 700, "color": theme.INK}),
                html.Div("Every trade with its cost and current value. "
                         "Commission is included in Cost GBP.",
                         style={"fontSize": "12px", "color": theme.SLATE,
                                "marginTop": "2px"}),
            ]),
        ], style={"marginBottom": "12px"}),

        html.Div([
            _field("Account", dcc.Dropdown(
                id="ptx-account", options=repo.transaction_account_options(),
                multi=True, placeholder="All accounts\u2026",
                style={"fontSize": "12px", "minWidth": "220px"}), "220px"),
            _field("Vehicle", dcc.Dropdown(
                id="ptx-vehicle", clearable=False, value="ALL",
                options=repo.transaction_vehicle_options(),
                style={"fontSize": "12px", "width": "120px"}), "120px"),
            _field("Fund", dcc.Dropdown(
                id="ptx-fund", options=repo.transaction_fund_options(),
                multi=True, placeholder="All funds\u2026",
                style={"fontSize": "12px", "minWidth": "260px"}), "260px"),
            _field("From", dcc.DatePickerSingle(
                id="ptx-from", date=_month_start(),
                display_format="DD MMM YYYY"), None),
            _field("To", dcc.DatePickerSingle(
                id="ptx-to", display_format="DD MMM YYYY",
                placeholder="End date"), None),
            _field("Type", dcc.Dropdown(
                id="ptx-type", clearable=False, value="ALL",
                options=[{"label": t.title() if t != "ALL" else "All",
                          "value": t}
                         for t in ("ALL", "BUY", "SELL", "DIVIDEND")],
                style={"fontSize": "12px", "width": "120px"}), "120px"),
        ], style={**theme.CARD, "display": "flex", "alignItems": "flex-end",
                  "flexWrap": "wrap", "gap": "14px", "marginBottom": "12px"}),

        # Line count for the current filters, in the quiet caption style of
        # Data -> Instruments ("6 shown"). Empty when nothing matches.
        html.Div([
            html.Div(id="ptx-count", style={"fontSize": "11.5px",
                     "color": theme.NEUTRAL}),
            help_icon("portfolio.transactions.table"),
            html.Span(export.csv_button(
                "ptx", "Download these transactions as CSV (filters apply)"),
                style={"marginLeft": "auto"}),
        ], style={"display": "flex", "alignItems": "center", "gap": "6px",
                  "margin": "0 0 6px 2px"}),

        html.Div(html.Div(id="ptx-table"),
                 style={**theme.CARD, "padding": "0", "overflow": "auto",
                        "maxHeight": "calc(100vh - 250px)"}),
    ])


def _field(label, control, width):
    style = {"marginRight": "4px"}
    if width:
        style["width"] = width
    return html.Div([
        html.Label(label, style={"display": "block", "fontSize": "10px",
                   "fontWeight": 700, "letterSpacing": "0.06em",
                   "textTransform": "uppercase", "color": theme.SLATE,
                   "marginBottom": "5px"}),
        control,
    ], style=style)


@callback(
    Output("ptx-fund", "options"), Output("ptx-fund", "value"),
    Input("ptx-account", "value"), Input("ptx-vehicle", "value"),
    State("ptx-fund", "value"),
    prevent_initial_call=True,
)
def _fund_options(accounts, vehicle, funds):
    """Narrow the fund list to what was traded in the chosen accounts and
    vehicle, and drop any picked fund that is no longer in it."""
    options = repo.transaction_fund_options(accounts or None, vehicle)
    valid = {o["value"] for o in options}
    kept = [f for f in (funds or []) if f in valid]
    return options, kept


@callback(
    Output("ptx-table", "children"), Output("ptx-count", "children"),
    Input("ptx-fund", "value"), Input("ptx-from", "date"),
    Input("ptx-to", "date"), Input("ptx-type", "value"),
    Input("ptx-account", "value"), Input("ptx-vehicle", "value"),
)
def _table(funds, date_from, date_to, txn_type, accounts, vehicle):
    lines = _lines(funds, date_from, date_to, txn_type, accounts, vehicle)
    if not lines:
        return _msg("No transactions match these filters."), ""

    rows, totals = [], {"cost": 0.0, "comm": 0.0, "value": 0.0,
                        "pnl": 0.0}
    for ln in lines:
        rows.append(_row(ln, totals))

    rows.append(_totals_row(totals))
    n = len(lines)
    count = f"{n:,} transaction{'' if n == 1 else 's'}"
    return (html.Table([_header(), html.Tbody(rows)],
                       style={"width": "100%", "borderCollapse": "collapse"}),
            count)


def _lines(funds, date_from, date_to, txn_type, accounts, vehicle):
    """One dict of raw figures per transaction, newest first. The table and
    its CSV are both built from this."""
    txns = repo.transactions_filtered(funds or None, date_from, date_to,
                                      txn_type, accounts=accounts or None,
                                      vehicle=vehicle)
    if txns.empty:
        return []
    instruments = repo.instruments()
    prices = repo.latest_prices()
    rates = fin.fx_rates(prices)
    gbpusd = rates["USD"]
    # One pass for every fund's latest close, instead of a full scan per row.
    price_map = fin.latest_price_map(prices)
    return [_line(t, instruments, price_map, gbpusd, rates)
            for t in txns.to_dict("records")]


def _latest(fid, instruments, price_map, gbpusd, rates, punit, curr):
    """
    Latest price for one fund as (display_string, gbp_value).

    Composites need no special case any more: importers/composites.py writes a
    real GBP price into prices, and their instruments row says GBP and 'pound',
    so the generic path below handles them. They used to be valued here from
    their components, which was one of two competing pricings of the same
    thing.

    Cash and fixed assets are worth their face value.
    """
    if fid.startswith(("CASH:", "ASSET:")):
        return "\u2014", 1.0
    raw = price_map.get(fid)
    if raw is None:
        return "\u2014", None
    return _native(raw, punit, curr), fin.to_gbp(raw, punit, curr, gbpusd, rates)


def _header():
    return html.Thead(html.Tr([
        html.Th(c, style={"background": theme.INK, "color": "#fff",
                "padding": "6px 10px", "fontSize": "10px", "fontWeight": 600,
                "textAlign": "left" if i < TEXT_COLUMNS else "right",
                "whiteSpace": "nowrap", "position": "sticky", "top": 0,
                "zIndex": 1})
        for i, c in enumerate(COLUMNS)]))


def _line(t, instruments, price_map, gbpusd, rates):
    """Raw figures for one transaction, before any formatting."""
    fid = t["fund_id"]
    qty = float(t["quantity"])
    price = float(t["price"])
    fx = float(t["fx_rate"]) if t["fx_rate"] else 1.0
    ttype = t["type"]

    inst = instruments.get(fid, {})
    curr = inst.get("currency", t["currency"] or "GBP")
    punit = inst.get("price_unit", t["price_unit"] or "pound")

    # A dividend stores its cash amount in `quantity` and pins price at 1.0, so
    # that price is a placeholder, not a quote - never read it as pence.
    is_div = ttype == "DIVIDEND"
    cost_per_unit = fin.txn_price_to_gbp(
        price, t["currency"], fx, "pound" if is_div else punit)
    comm = fin.commission_to_gbp(t.get("commission", 0.0), t["currency"], fx)

    latest_str, latest_gbp = _latest(fid, instruments, price_map, gbpusd,
                                     rates, punit, curr)

    signed_qty, signed_cost, signed_value, pnl = _signed(
        ttype, qty, cost_per_unit, comm, latest_gbp)

    # A trade with no account reads back as NaN (pandas 3), not None.
    raw_acc = t.get("account")
    account = raw_acc.strip() if isinstance(raw_acc, str) else ""
    pct = (pnl / abs(signed_cost) * 100) if (pnl is not None and signed_cost) else None
    latest_raw = (None if fid.startswith(("CASH:", "ASSET:"))
                  else price_map.get(fid))
    veh = t.get("vehicle")
    return {
        "txn_id": t.get("txn_id"),
        "date": pd.Timestamp(t["trade_date"]),
        "fund_id": fid,
        "name": t["name"] or fid,
        "account": account,
        "vehicle": veh if isinstance(veh, str) else "",
        "type": ttype,
        "is_div": is_div,
        "trade_ccy": t["currency"],
        "fx_rate": fx,
        "ccy": curr,
        "price_unit": punit,
        "qty": signed_qty,
        "price": None if is_div else price,
        "cost": signed_cost,
        "comm": comm,
        "latest": latest_raw,
        "latest_str": latest_str,
        "value": signed_value,
        "pnl": pnl,
        "pnl_pct": pct,
    }


def _row(ln, totals):
    ttype = ln["type"]
    signed_cost, signed_value, pnl = ln["cost"], ln["value"], ln["pnl"]
    comm, pct = ln["comm"], ln["pnl_pct"]

    totals["cost"] += signed_cost
    totals["comm"] += comm
    if signed_value is not None:
        totals["value"] += signed_value
    if pnl is not None:
        totals["pnl"] += pnl

    name = ln["name"]
    disp = name if len(name) <= 30 else name[:30] + "\u2026"
    account = ln["account"]
    acc_disp = account if len(account) <= 22 else account[:22] + "\u2026"
    pnl_col = theme.POSITIVE if (pnl or 0) >= 0 else theme.NEGATIVE
    cost_col = theme.POSITIVE if signed_cost >= 0 else theme.NEGATIVE
    val_col = theme.POSITIVE if (signed_value or 0) >= 0 else theme.NEGATIVE

    return html.Tr([
        _td(ln["date"].strftime("%Y-%m-%d"),
            colour=theme.SLATE, align="left", mono=False),
        html.Td(html.Span(disp, title=name),
                style={"padding": "4px 10px", "fontSize": "12px",
                       "color": theme.INK, "whiteSpace": "nowrap"}),
        html.Td(html.Span(acc_disp or "\u2014", title=account or None),
                style={"padding": "4px 10px", "fontSize": "11px",
                       "color": theme.SLATE, "whiteSpace": "nowrap"}),
        _td(ttype, colour=TYPE_COLOURS.get(ttype, theme.TEXT), weight=600,
            mono=False),
        _td(_fmt_qty(ln["qty"]), colour=theme.SLATE),
        _td("\u2014" if ln["is_div"] else
            _native(ln["price"], ln["price_unit"], ln["ccy"]),
            colour=theme.SLATE),
        _td(_fmt_signed(signed_cost), colour=cost_col, weight=600),
        _td(f"{comm:,.2f}" if comm else "\u2014", colour=theme.NEUTRAL),
        _td(ln["latest_str"], colour=theme.SLATE),
        _td(_fmt_signed(signed_value), colour=val_col),
        _td(_fmt_signed(pnl), colour=pnl_col, weight=700),
        _td(f"{pct:+.1f}%" if pct is not None else "\u2014",
            colour=pnl_col, weight=700),
    ], style={"borderBottom": f"1px solid {theme.LINE}"})


def _signed(ttype, qty, cost_per_unit, comm, latest_gbp):
    """
    Cash-flow view of one transaction, in GBP.

    Cost is negative for money out (a buy) and positive for money in (a sell
    or dividend). Commission always works against you: it deepens the outflow
    on a buy and trims the inflow on a sell.
    """
    if ttype == "BUY":
        signed_qty = qty
        signed_cost = -(qty * cost_per_unit + comm)
        signed_value = latest_gbp * qty if latest_gbp is not None else None
        pnl = (signed_value + signed_cost) if signed_value is not None else None
    elif ttype == "SELL":
        signed_qty = -qty
        signed_cost = qty * cost_per_unit - comm
        signed_value = -latest_gbp * qty if latest_gbp is not None else None
        # How much better off the sale left you versus holding on.
        pnl = (cost_per_unit - (latest_gbp or cost_per_unit)) * qty - comm
    elif ttype == "DIVIDEND":
        signed_qty = None
        signed_cost = qty * cost_per_unit
        signed_value = None
        pnl = signed_cost
    else:
        signed_qty = qty
        signed_cost = -(qty * cost_per_unit + comm)
        signed_value = latest_gbp * qty if latest_gbp is not None else None
        pnl = None
    return signed_qty, signed_cost, signed_value, pnl


def _totals_row(totals):
    cost, value, pnl = totals["cost"], totals["value"], totals["pnl"]
    comm = totals["comm"]
    pct = (pnl / abs(cost) * 100) if cost else None
    base = {"padding": "7px 10px", "fontSize": "12px", "textAlign": "right",
            **theme.NUM, "fontWeight": 700,
            "borderTop": f"2px solid {theme.INK}"}
    return html.Tr([
        html.Td("TOTAL", colSpan=6, style={**base, "textAlign": "left"}),
        html.Td(f"{cost:+,.0f}", style={**base, "color":
                theme.POSITIVE if cost >= 0 else theme.NEGATIVE}),
        html.Td(f"{comm:,.2f}", style={**base, "color": theme.SLATE}),
        html.Td("", style={"borderTop": f"2px solid {theme.INK}"}),
        html.Td(f"{value:+,.0f}", style={**base, "color":
                theme.POSITIVE if value >= 0 else theme.NEGATIVE}),
        html.Td(f"{pnl:+,.0f}", style={**base, "color":
                theme.POSITIVE if pnl >= 0 else theme.NEGATIVE}),
        html.Td(f"{pct:+.1f}%" if pct is not None else "\u2014",
                style={**base, "color":
                       theme.POSITIVE if pnl >= 0 else theme.NEGATIVE}),
    ])


# --- formatting -----------------------------------------------------------

def _td(text, colour=theme.TEXT, weight=400, align="right", mono=True):
    style = {"padding": "4px 10px", "fontSize": "11px", "textAlign": align,
             "color": colour, "fontWeight": weight, "whiteSpace": "nowrap"}
    if mono:
        style.update(theme.NUM)
    return html.Td(text, style=style)


def _fmt(val, symbol="", suffix=""):
    if val is None:
        return "\u2014"
    return (f"{symbol}{val:,.0f}{suffix}" if abs(val) >= 100
            else f"{symbol}{val:,.2f}{suffix}")


def _fmt_signed(val):
    if val is None:
        return "\u2014"
    return f"{val:+,.0f}" if abs(val) >= 100 else f"{val:+,.2f}"


def _fmt_qty(val):
    if val is None:
        return "\u2014"
    if val == int(val):
        return f"{int(val):+,}"
    return f"{val:+,.4f}".rstrip("0").rstrip(".")


def _native(price, price_unit, currency):
    if price is None:
        return "\u2014"
    if price_unit == "pence":
        return _fmt(price, suffix="p")
    sym = {"GBP": "\u00A3", "USD": "$", "TRY": "\u20BA"}.get(currency, "")
    return _fmt(price, symbol=sym)


def _msg(text):
    return html.P(text, style={"color": theme.NEUTRAL, "fontSize": "12px",
                               "padding": "14px"})


# --- CSV export (ui/export.py) ----------------------------------------------

def txns_frame(funds, date_from, date_to, txn_type, accounts, vehicle):
    """The table as filtered, one row per transaction, raw numbers. Signs as
    on screen: cost is cash flow (negative = money out)."""
    out = []
    for ln in _lines(funds, date_from, date_to, txn_type, accounts, vehicle):
        out.append({
            "txn_id": ln["txn_id"],
            "Date": ln["date"],
            "fund_id": ln["fund_id"],
            "Fund": ln["name"],
            "Account": ln["account"],
            "Vehicle": ln["vehicle"],
            "Type": ln["type"],
            "Qty": ln["qty"],
            "Price": ln["price"],
            "CCY": ln["ccy"],
            "Price unit": ln["price_unit"],
            "Trade CCY": ln["trade_ccy"],
            "FX rate": ln["fx_rate"],
            "Cost GBP": ln["cost"],
            "Commission GBP": ln["comm"],
            "Latest price": ln["latest"],
            "Value GBP": ln["value"],
            "P&L GBP": ln["pnl"],
            "P&L %": export.pct(ln["pnl_pct"]),
        })
    df = pd.DataFrame(out)
    if not df.empty:
        df["txn_id"] = df["txn_id"].astype("Int64")
    return df


@callback(export.download("ptx"), export.clicked("ptx"),
          State("ptx-fund", "value"), State("ptx-from", "date"),
          State("ptx-to", "date"), State("ptx-type", "value"),
          State("ptx-account", "value"), State("ptx-vehicle", "value"),
          prevent_initial_call=True)
def _csv(_n, funds, date_from, date_to, txn_type, accounts, vehicle):
    df = txns_frame(funds, date_from, date_to, txn_type, accounts, vehicle)
    return export.send(df, "transactions",
                       money=[c for c in df.columns if c.endswith(" GBP")])
