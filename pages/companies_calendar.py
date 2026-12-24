"""
Companies -> Calendar: upcoming and past earnings dates of every company.

Upcoming dates are Yahoo's estimates until confirmed here from the company's
own announcement. A past date is the day the results were filed; the price
move beside it comes from Pusula's prices (core.companies.price_move).
"""

from __future__ import annotations

from datetime import date, timedelta

from dash import (html, dcc, callback, Input, Output, State, no_update)

from core import companies as co
from core import company_files as files
from core import theme
from core.repo import companies as repo
from pages.companies_overview import _values
from ui import companies as cui
from ui import tools as tui
from ui.layout import card


def render():
    names = [{"label": c["name"], "value": c["id"]} for c in repo.companies()]
    return html.Div([
        dcc.Store(id="co-cal-refresh", data=0),
        card("Upcoming", html.Div(id="co-upcoming"),
             help_key="companies.calendar.upcoming"),
        card("Confirm or change a date", html.Div([
            html.Div([
                tui.field("Company", dcc.Dropdown(
                    id="co-cal-company", options=names, clearable=False,
                    placeholder="Pick a company"), grow=2, min_width="180px"),
                tui.field("Results date", dcc.DatePickerSingle(
                    id="co-cal-date", display_format="D MMM YYYY",
                    first_day_of_week=1, placeholder="Date"),
                    grow=1, min_width="150px"),
                tui.field("Time", dcc.Dropdown(
                    id="co-cal-timing", clearable=True, placeholder="Not known",
                    options=[{"label": v, "value": k}
                             for k, v in co.TIMINGS.items()]),
                    grow=1, min_width="150px"),
            ], className="tools-row"),
            html.Div([
                tui.button("Save as confirmed", "co-cal-save", primary=True),
                tui.button("Use Yahoo's date", "co-cal-undo"),
            ], className="tools-row", style={"marginTop": "12px"}),
            html.Div(id="co-cal-msg"),
        ]), help_key="companies.calendar.confirm"),
        card("Past results", html.Div([
            html.Div(tui.field("Company", dcc.Dropdown(
                id="co-past-company", options=names, clearable=True,
                placeholder="All companies"), grow=0, min_width="240px"),
                className="tools-row", style={"marginBottom": "10px"}),
            html.Div(id="co-past"),
        ]), help_key="companies.calendar.past"),
    ])


def _ahead() -> list[dict]:
    """Dates not reported yet, soonest first."""
    return sorted((e for e in repo.events() if e["status"] != "reported"),
                  key=lambda e: e["event_date"])


@callback(Output("co-upcoming", "children"), Input("co-cal-refresh", "data"))
def _upcoming(_refresh):
    values, body = _values(), []
    today = date.today().isoformat()
    for e in _ahead():
        overdue = e["event_date"] < today
        status = cui.chip("Confirmed", theme.POSITIVE) \
            if e["status"] == "confirmed" else \
            cui.chip("Estimated", theme.NEEDLE, "Yahoo's date, not yet "
                                                "confirmed")
        if overdue:
            status = cui.chip("Awaiting filing", theme.SLATE,
                              "The date has passed. Press Check for new on "
                              "Overview.")
        value = values.get(e["fund_id"])
        body.append([
            cui.dated(e["event_date"]), e["name"], cui.label(e["period_end"], e),
            co.TIMINGS.get(e["timing"], "—"), status,
            theme.money(value) if value is not None else "—"])
    if not body:
        return tui.empty("No dates yet - press Check for new on Overview.")
    return cui.table(["Date", "Company", "Quarter", "Time", "Status", "Value"], body, numeric={"Value"},
                     small={"Quarter", "Time", "Value"})


@callback(Output("co-cal-date", "date"), Output("co-cal-timing", "value"),
          Input("co-cal-company", "value"), Input("co-cal-refresh", "data"),
          prevent_initial_call=True)
def _load(company, _refresh):
    e = next((e for e in _ahead() if e["company"] == company), None)
    return (e["event_date"], e["timing"]) if e else (None, None)


@callback(Output("co-cal-msg", "children"),
          Output("co-cal-refresh", "data"),
          Input("co-cal-save", "n_clicks"), State("co-cal-company", "value"),
          State("co-cal-date", "date"), State("co-cal-timing", "value"),
          State("co-cal-refresh", "data"), prevent_initial_call=True)
def _save(n, company, day, timing, refresh):
    if not n:
        return no_update, no_update
    c = repo.company(company)
    if not c or not day:
        return tui.message("Pick a company and a date.", ok=False), no_update
    day = day[:10]
    today = date.today()
    if not today <= date.fromisoformat(day) <= today + timedelta(days=200):
        return tui.message("Choose a date from today to about six months "
                           "ahead.", ok=False), no_update
    period = co.period_of(day, c["year_end_month"])
    if any(e["company"] == company and e["period_end"] == period
           and e["status"] == "reported" for e in repo.events(company)):
        return tui.message(f"{cui.label(period, c)} is already reported.",
                           ok=False), no_update
    repo.save_confirmed(company, period, day, timing)
    return (tui.message(f"{c['name']} {cui.label(period, c)}: {cui.day(day)} "
                        "confirmed."), (refresh or 0) + 1)


@callback(Output("co-cal-msg", "children", allow_duplicate=True),
          Output("co-cal-refresh", "data", allow_duplicate=True),
          Input("co-cal-undo", "n_clicks"), State("co-cal-company", "value"),
          State("co-cal-refresh", "data"), prevent_initial_call=True)
def _undo(n, company, refresh):
    if not n:
        return no_update, no_update
    done = sum(repo.unconfirm(company, e["period_end"])
               for e in _ahead() if e["company"] == company)
    if not done:
        return tui.message("Nothing confirmed for that company.",
                           ok=False), no_update
    return (tui.message("Back to an estimate. The next check takes Yahoo's "
                        "date."), (refresh or 0) + 1)


# --- past ------------------------------------------------------------------

def past_rows(company: str | None = None) -> list[dict]:
    """Reported dates of the last three years with price moves and links."""
    since = co.history_start()
    events = [e for e in repo.events() if e["status"] == "reported"
              and e["event_date"] >= since
              and (not company or e["company"] == company)]
    prices = repo.closes({e["fund_id"] for e in events},
                         (date.fromisoformat(since)
                          - timedelta(days=14)).isoformat())
    docs = {}
    for d in repo.documents():
        docs.setdefault((d["company"], d["period_end"]), []).append(d)
    order = {t: i for i, t in enumerate(co.DOC_TYPES)}
    out = []
    for e in events:
        one, five = co.price_move(prices.get(e["fund_id"], []),
                                  e["event_date"], e["timing"])
        found = sorted(docs.get((e["company"], e["period_end"]), []),
                       key=lambda d: order[d["doc_type"]])
        out.append({**e, "one": one, "five": five, "docs": found})
    return out


@callback(Output("co-past", "children"), Input("co-past-company", "value"),
          Input("co-cal-refresh", "data"))
def _past(company, _refresh):
    body = []
    for r in past_rows(company):
        links = [html.A(d["doc_type"], href=files.link(d["id"]),
                        target="_blank", className="co-doc")
                 for d in r["docs"] if d["doc_type"] in ("Report", "Release",
                                                         "Slides")]
        body.append([
            cui.day(r["event_date"]), r["name"],
            cui.label(r["period_end"], r), co.TIMINGS.get(r["timing"], "—"),
            cui.move(r["one"]), cui.move(r["five"]),
            html.Span(links) if links else "—"])
    if not body:
        return tui.empty("No results dates yet - press Check for new on "
                         "Overview.")
    return cui.table(["Date", "Company", "Quarter", "Time", "First day",
                      "5 days", "Documents"], body,
                     numeric={"First day", "5 days"},
                     small={"Quarter", "Time", "5 days"})
