"""
Companies -> Overview.

One row per company; its name opens its documents. Check for new runs
scripts/company_check.py in the background and shows its log. Nothing here
runs on a schedule, so the page is as fresh as the last check.
"""

from __future__ import annotations

from datetime import date

import pandas as pd
from dash import (html, dcc, callback, Input, Output, State, ALL, ctx,
                  no_update)

from core import background, config, theme
from core import finance as fin
from core import valuation as val
from core.repo import companies as repo
from core.repo import company_units as urepo
from core.repo import portfolio
from ui import companies as cui
from ui import tools as tui
from ui.layout import card

JOB = "company_check"


def render():
    running = background.busy(JOB)
    warning = None if config.SEC_CONTACT else tui.message(
        "SEC_CONTACT is missing from ~/pusula/.env, so filings cannot be "
        "downloaded. Add a line SEC_CONTACT=your email and restart Pusula.",
        ok=False)
    return html.Div([
        dcc.Store(id="co-job", data={"log": running} if running else None),
        dcc.Store(id="co-refresh", data=0),
        dcc.Interval(id="co-poll", interval=2000, disabled=not running),

        card("Companies", html.Div([
            html.Div([
                html.Div(tui.button("Check for new", "co-check", primary=True),
                         className="tools-field"),
                html.Div(id="co-checked", className="yt-meta",
                         style={"alignSelf": "center", "marginTop": 0}),
            ], className="tools-row", style={"marginBottom": "6px"}),
            warning,
            html.Div(tui.message("A check is running - following it below.")
                     if running else None, id="co-msg"),
            tui.log_box("co-log"),
            html.Button("Show full log", id="co-log-all", n_clicks=0,
                        className="co-small",
                        style={"display": "none", "marginTop": "8px"}),
            html.Div(id="co-list", style={"marginTop": "14px"}),
        ]), help_key="companies.overview.list"),

        card("Add or change a company", html.Div([
            html.Div([
                tui.field("Company", dcc.Dropdown(
                    id="co-edit", clearable=False, value=None,
                    placeholder="Pick one, or add a stock you hold"),
                    grow=2, min_width="220px"),
                tui.field("Name", dcc.Input(
                    id="co-edit-name", type="text", value="",
                    className="tools-input", style=tui.INPUT),
                    grow=2, min_width="160px"),
                tui.field("SEC number", dcc.Input(
                    id="co-edit-cik", type="text", value="",
                    placeholder="blank = look up", className="tools-input",
                    style=tui.INPUT), grow=1, min_width="120px"),
                tui.field("Yahoo symbol", dcc.Input(
                    id="co-edit-symbol", type="text", value="",
                    className="tools-input", style=tui.INPUT),
                    grow=1, min_width="110px"),
            ], className="tools-row"),
            html.Div([
                tui.button("Save", "co-edit-save", primary=True),
                tui.button("Archive", "co-edit-archive"),
            ], className="tools-row", style={"marginTop": "12px"}),
            html.Div(id="co-edit-msg"),
        ]), help_key="companies.overview.edit"),
    ])


# --- the list ----------------------------------------------------------------

def _values() -> dict:
    """{fund_id: value in GBP} of current holdings, as the Portfolio tab."""
    latest = portfolio.latest_prices()
    rates = fin.fx_rates(latest)
    valued = val.value_holdings(portfolio.holdings(), portfolio.instruments(),
                                fin.latest_price_map(latest), rates["USD"],
                                rates)
    if valued.empty:
        return {}
    return {r.fund_id: float(r.value) for r in valued.itertuples()
            if pd.notna(r.value) and r.units > 0}


def _status(c: dict, upcoming: dict | None, new: int, held: bool,
            today: str):
    if c["last_result"]:
        return cui.chip("Check failed" if not c["last_checked"]
                        else "Check had a problem", theme.NEGATIVE,
                        c["last_result"])
    if not c["last_checked"]:
        return cui.chip("Not checked yet", theme.SLATE)
    if new:
        return cui.chip(f"{new} new", theme.NEEDLE,
                        "Documents added since the first check and not "
                        "opened yet")
    if upcoming and upcoming["event_date"] < today:
        return cui.chip("Results due - check", theme.NEEDLE,
                        "The results date has passed and no filing is saved")
    if not held:
        return cui.chip("Not held - archive?", theme.SLATE)
    return cui.chip("Up to date", theme.POSITIVE)


def _with_figures(status, c: dict, waiting: dict):
    """The status, and a button per kind of figures that wait to be
    confirmed. They take the place of "Up to date"."""
    buttons = [html.Button(text, n_clicks=0,
                           id={"type": "co-open-units", "id": c["id"],
                               "tab": tab},
                           className="co-chip-btn", title=f"Open {tab}")
               for text, tab, kind in (
                   ("Units to confirm", "Business units", urepo.UNITS),
                   ("Key figures to confirm", "Key figures", urepo.FIGURES),
                   ("Stakes to confirm", "Stakes", urepo.STAKES))
               if waiting.get(kind)]
    if not buttons:
        return status
    if status.children == "Up to date":
        status = None
    return html.Div([x for x in (status, *buttons) if x is not None],
                    className="co-chips")


def rows(today: date | None = None) -> list[dict]:
    """The figures behind the list, active companies first."""
    now = (today or date.today()).isoformat()
    values, docs, events = _values(), repo.documents(), repo.events()
    waiting = {k: urepo.waiting_counts(k)
               for k in (urepo.UNITS, urepo.FIGURES, urepo.STAKES)}
    out = []
    for c in repo.companies():
        own = [e for e in events if e["company"] == c["id"]]
        done = [e for e in own if e["status"] == "reported"]
        ahead = [e for e in own if e["status"] != "reported"]
        mine = [d for d in docs if d["company"] == c["id"]]
        out.append({"company": c, "last": done[0] if done else None,
                    "next": min(ahead, key=lambda e: e["event_date"])
                    if ahead else None,
                    "files": len(mine),
                    "new": sum(1 for d in mine if not d["seen"]),
                    "waiting": {k: n.get(c["id"], 0)
                                for k, n in waiting.items()},
                    "value": values.get(c["fund_id"]),
                    "today": now})
    return out


@callback(Output("co-list", "children"), Output("co-checked", "children"),
          Input("co-refresh", "data"))
def _list(_refresh):
    body = []
    data = rows()
    for r in data:
        c, last, ahead = r["company"], r["last"], r["next"]
        when = "—"
        if ahead:
            when = cui.dated(ahead["event_date"], "est."
                             if ahead["status"] == "estimated" else "")
        body.append([
            html.Button(c["name"], id={"type": "co-open", "id": c["id"]},
                        n_clicks=0, className="co-link"),
            cui.label(last["period_end"], c) if last else "—",
            cui.day(last["event_date"]) if last else "—",
            when, r["files"],
            _with_figures(_status(c, ahead, r["new"], r["value"] is not None,
                                  r["today"]), c, r["waiting"]),
            theme.money(r["value"]) if r["value"] is not None else "—",
        ])
    parts = [cui.table(["Company", "Latest", "Reported", "Next results",
                        "Files", "Status", "Value"], body,
                       numeric={"Files", "Value"},
                       small={"Latest", "Reported", "Files", "Value"})
             if body else tui.empty("No companies yet - add one below.")]

    old = repo.companies(active=False)
    if old:
        parts.append(html.Details([
            html.Summary(f"Archived ({len(old)})", className="co-summary"),
            html.Div([html.Button(
                c["name"], id={"type": "co-open", "id": c["id"]}, n_clicks=0,
                className="co-link", style={"marginRight": "16px"})
                for c in old], style={"marginTop": "8px"}),
        ], style={"marginTop": "14px"}))

    checked = [r["company"]["last_checked"] for r in data
               if r["company"]["last_checked"]]
    note = f"Last checked {tui.when(max(checked))}" if checked \
        else "Not checked yet. The first check downloads about a year of " \
             "documents and takes several minutes."
    return html.Div(parts), note


@callback(Output(cui.STORE, "data"), Output("co-tabs", "value"),
          Input({"type": "co-open", "id": ALL}, "n_clicks"),
          Input({"type": "co-open-units", "id": ALL, "tab": ALL}, "n_clicks"),
          prevent_initial_call=True)
def _open(names, chips):
    if not ctx.triggered_id or not any([*(names or []), *(chips or [])]):
        return no_update, no_update
    return ctx.triggered_id["id"], ctx.triggered_id.get("tab", "Documents")


# --- checking ----------------------------------------------------------------

@callback(Output("co-job", "data"), Output("co-poll", "disabled"),
          Output("co-msg", "children"),
          Input("co-check", "n_clicks"), prevent_initial_call=True)
def _check(n):
    if not n:
        return no_update, no_update, no_update
    running = background.busy(JOB)
    if running:
        return ({"log": running}, False,
                tui.message("A check is already running - following it below."))
    log = background.start(["scripts/company_check.py"], JOB)
    return {"log": log}, False, tui.message("Checking…")


@callback(Output("co-log", "children"), Output("co-log", "style"),
          Output("co-poll", "disabled", allow_duplicate=True),
          Output("co-msg", "children", allow_duplicate=True),
          Output("co-refresh", "data"),
          Input("co-poll", "n_intervals"), Input("co-job", "data"),
          State("co-log", "style"), State("co-refresh", "data"),
          prevent_initial_call="initial_duplicate")
def _poll(_n, job, style, refresh):
    got = tui.poll_result(job, style)
    if got is None:
        return no_update, no_update, True, no_update, no_update
    text, style, finished, ok, msg = got
    if not finished:
        return text, style, False, tui.message(msg), no_update
    return text, style, True, tui.message(msg, ok), (refresh or 0) + 1


@callback(Output("co-log-all", "style"), Input("co-poll", "disabled"),
          Input("co-job", "data"), State("co-log-all", "style"))
def _offer_full(idle, job, style):
    """The box shows the last lines; offer the rest once the run is over."""
    shown = bool(idle and job and job.get("log"))
    return {**(style or {}), "display": "inline-block" if shown else "none"}


@callback(Output("co-log", "children", allow_duplicate=True),
          Input("co-log-all", "n_clicks"), State("co-job", "data"),
          prevent_initial_call=True)
def _full_log(n, job):
    if not n or not job:
        return no_update
    return background.status(job["log"], tail=100_000)["text"]


# --- adding and changing -----------------------------------------------------

NEW = "new:"                      # prefix of a holding that can be added


@callback(Output("co-edit", "options"), Input("co-refresh", "data"))
def _options(_refresh):
    def named(c):
        return {"label": c["name"] + ("" if c["active"] else " (archived)"),
                "value": c["id"]}
    add = [{"label": f"Add: {o['label']}", "value": NEW + o["value"]}
           for o in repo.stock_options()]
    return [named(c) for c in repo.companies(active=None)] + add


@callback(Output("co-edit-name", "value"), Output("co-edit-cik", "value"),
          Output("co-edit-symbol", "value"),
          Output("co-edit-archive", "children"),
          Input("co-edit", "value"), Input("co-refresh", "data"),
          prevent_initial_call=True)
def _load(picked, _refresh):
    if picked and picked.startswith(NEW):
        fund = picked[len(NEW):]
        name = next((o["label"] for o in repo.stock_options()
                     if o["value"] == fund), fund)
        symbol = fund[3:] if fund.startswith("YF:") else ""
        return name, "", symbol, "Archive"
    c = repo.company(picked)
    if not c:
        return "", "", "", "Archive"
    return (c["name"], str(c["sec_cik"] or ""), c["yahoo_symbol"] or "",
            "Archive" if c["active"] else "Bring back")


@callback(Output("co-edit-msg", "children"),
          Output("co-refresh", "data", allow_duplicate=True),
          Output("co-edit", "value"),
          Input("co-edit-save", "n_clicks"),
          Input("co-edit-archive", "n_clicks"),
          State("co-edit", "value"), State("co-edit-name", "value"),
          State("co-edit-cik", "value"), State("co-edit-symbol", "value"),
          State("co-refresh", "data"), prevent_initial_call=True)
def _save(save, archive, picked, name, cik, symbol, refresh):
    if not (save or archive):
        return no_update, no_update, no_update
    if not picked:
        return tui.message("Pick a company first.", ok=False), no_update, \
            no_update
    after = (refresh or 0) + 1
    is_new = picked.startswith(NEW)
    if ctx.triggered_id == "co-edit-archive":
        c = None if is_new else repo.company(picked)
        if not c:
            return tui.message("Save it first.", ok=False), no_update, no_update
        repo.update_company(c["id"], active=0 if c["active"] else 1)
        done = "archived. Its files are kept and it is no longer checked." \
            if c["active"] else "is back on the list."
        return tui.message(f"{c['name']} {done}"), after, no_update

    name, cik = (name or "").strip(), (cik or "").strip()
    symbol = (symbol or "").strip().upper()
    if not name:
        return tui.message("Give it a name.", ok=False), no_update, no_update
    if cik and not cik.isdigit():
        return tui.message("The SEC number is digits only, e.g. 789019.",
                           ok=False), no_update, no_update
    number = int(cik) if cik else None
    if is_new:
        try:
            cid = repo.add_company(name, picked[len(NEW):], number, symbol)
        except ValueError as err:
            return tui.message(str(err), ok=False), no_update, no_update
        return (tui.message(f"{name} added. Press Check for new to fetch its "
                            "documents."), after, cid)
    repo.update_company(picked, name=name, sec_cik=number,
                        yahoo_symbol=symbol or None)
    return tui.message(f"{name} saved."), after, no_update
