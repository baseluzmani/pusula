"""
Companies -> Stakes: what the companies hold in other companies, and what
the business costs without it.

    To confirm   only when something waits; the tables below already show it
    Summary      one row per company
    Stakes       every stake, largest first

What is read, and how it is valued: core/company_stakes.py.
"""

from __future__ import annotations

from dash import html, dcc, callback, Input, Output, State, ctx, no_update

from core import company_stakes as stakes
from core import company_units as units
from core import theme
from core.repo import companies as repo
from core.repo import company_units as urepo
from pages import companies_prices as prices
from pages.companies_figures import percent, times
from pages.companies_units import money
from ui import companies as cui
from ui import tools as tui
from ui.layout import card

SMALL = 100                 # US$ millions; listed stakes below go on one line


def render():
    return html.Div([
        dcc.Store(id="cs-refresh", data=0),
        html.Div(id="cs-msg"),
        html.Div(id="cs-body"),
    ])


# --- figures -----------------------------------------------------------------

def company_stakes(waiting: bool = True) -> list[dict]:
    """One entry per active company with stakes, in US dollars, the largest
    share of its market value first."""
    market, out = prices.Market(), []
    last = urepo.stake_prices()
    for c in repo.companies():
        ids = [r["id"] for r in urepo.readings(
            c["id"], "waiting", urepo.STAKES)] if waiting else []
        rows = urepo.values(c["id"], ids, urepo.STAKES)
        held = stakes.holdings(rows, last)
        if not held:
            continue
        layout = units.LAYOUTS.get(c["id"])
        sign = layout.currency if layout else "$"
        fx = 1.0 if sign == "$" else \
            (market.estimates.get(c["id"]) or {}).get("fx")
        if not fx:
            continue                   # no exchange rate yet
        for h in held:
            for k in ("book", "value"):
                h[k] = None if h[k] is None else h[k] / fx
        total = stakes.total(held)
        entry = {"company": c, "held": held, "total": total, "share": None,
                 "ev": None, "core": None}
        f = prices.figures(c)
        if f.periods():
            v = prices.valued(c, f, market, sign)
            profit = f.year("op_profit", v["period"])
            if v["market"]:
                entry["share"] = total / (v["market"] / fx)
            if v["ev_profit"] and profit:
                entry["ev"] = v["ev_profit"]
                entry["core"] = v["ev_profit"] - (
                    total - stakes.in_cash(rows, v["period"]) / fx) / (
                    profit / fx)
        out.append(entry)
    return sorted(out, key=lambda e: (e["share"] or 0, e["total"]),
                  reverse=True)


def summary(data: list[dict]):
    body = [[html.Strong(e["company"]["name"]), money(e["total"]),
             percent(e["share"]), times(e["ev"]), times(e["core"])]
            for e in data]
    head = ["Company", "Stakes", "Of market value", "EV / op. profit",
            "Without stakes"]
    return cui.table(head, body, numeric=set(head[1:]))


def _basis(h: dict) -> str:
    if not h["counted"]:
        return "Not counted: mostly Anthropic, see its line" \
            if h["value"] is not None else "No value given"
    return {"price": f"Price of {cui.day(h['day'])}",
            "report": f"Market value, {cui.day(h['day'])}",
            "book": f"Book value, {cui.day(h['day'])}"}[h["basis"]]


def _change(h: dict):
    if h["new"]:
        return cui.chip("New", theme.NEEDLE)
    if h["change"] is not None and abs(h["change"]) < 0.0005:
        return "None"
    return cui.move(h["change"])


def stake_table(data: list[dict]):
    body = []
    for e in data:
        rest = [h for h in e["held"] if h["shares"] is not None
                and (h["value"] or 0) < SMALL and h["counted"]]
        rest = rest if len(rest) > 1 else []
        for i, h in enumerate(x for x in e["held"] if x not in rest):
            muted = {} if h["counted"] else {"color": theme.SLATE}
            body.append([
                html.Strong(e["company"]["name"]) if i == 0 else "",
                html.Span(h["name"], style=muted),
                html.Span(money(h["value"]), style=muted),
                "—" if h["owned"] is None else percent(
                    h["owned"], 1 if round(h["owned"] * 100, 1) % 1 else 0),
                "—" if h["shares"] is None else f"{h['shares']:,.1f}m",
                _change(h), money(h["book"]), _basis(h)])
        if rest:
            body.append(["", f"Other listed shares ({len(rest)})",
                         money(sum(h["value"] for h in rest)), "—", "—", "—",
                         "—", "Price, or the last list"])
    head = ["Company", "Stake", "Value now", "Owned", "Shares",
            "Change in shares", "In the books", "Valued at"]
    return cui.table(head, body, numeric=set(head[2:7]),
                     small={"Shares", "Change in shares", "In the books"})


def _sources(waiting: list[dict]):
    """What waits, with a link to each source."""
    lines = []
    for c in repo.companies():
        mine = [r for r in waiting if r["company"] == c["id"]]
        if not mine:
            continue
        links = []
        for r in mine:
            links += [html.A(r["title"], href=r["url"], target="_blank",
                             rel="noopener", className="co-doc")
                      if r["url"] else html.Span(
                          r["title"], style={"marginRight": "12px"})]
        lines.append(html.Div([html.Strong(f"{c['name']}: "), *links],
                              style={"margin": "4px 0"}))
    return html.Div(lines)


def _waiting() -> list[dict]:
    return [r for c in repo.companies()
            for r in urepo.readings(c["id"], "waiting", urepo.STAKES)]


@callback(Output("cs-body", "children"), Input("cs-refresh", "data"))
def _body(_refresh):
    waiting, data = _waiting(), company_stakes()
    if not data:
        return card("Stakes", tui.empty(
            "Nothing read yet. Press Check for new on Overview."),
            help_key="companies.stakes.table")
    note = html.Div(
        "In US dollars, before any tax on a sale. Prices are Yahoo's, "
        "refreshed by Check for new. Book value can be far below what a "
        "private company is worth.", className="yt-meta",
        style={"marginTop": "12px"})
    confirm = card("To confirm", html.Div([
        html.Div(f"{len(waiting)} source{'s' if len(waiting) > 1 else ''} "
                 "read. The tables below already show the new figures: look "
                 "them over, then save.", className="co-text"),
        _sources(waiting),
        html.Div([tui.button("Save all", "cs-save", primary=True),
                  tui.button("Discard all", "cs-drop")],
                 className="tools-row", style={"marginTop": "14px"})]),
        help_key="companies.stakes.review") if waiting else None
    return html.Div([
        confirm,
        card("Summary", summary(data), help_key="companies.stakes.summary"),
        card("Stakes", html.Div([stake_table(data), note]),
             help_key="companies.stakes.table")])


@callback(Output("cs-msg", "children"), Output("cs-refresh", "data"),
          Input("cs-save", "n_clicks"), Input("cs-drop", "n_clicks"),
          State("cs-refresh", "data"), prevent_initial_call=True)
def _decide(save, drop, refresh):
    if not (save or drop):
        return no_update, no_update
    state = "discarded" if ctx.triggered_id == "cs-drop" else "saved"
    n = 0
    for c in repo.companies():
        n += urepo.decide(c["id"], [r["id"] for r in urepo.readings(
            c["id"], "waiting", urepo.STAKES)], state)
    return html.Div(tui.message(f"{n} {state}."),
                    style={"marginBottom": "16px"}), (refresh or 0) + 1
