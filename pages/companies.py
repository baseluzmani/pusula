"""
Companies: the single stocks held, from their own publications.

    Overview    the companies, their latest quarter and next results, and
                Check for new
    Calendar    past and upcoming earnings dates for all of them
    Units       one company's business units: size, growth and profit
    Key figures the same figures for every company, with today's valuation
    Compare     all companies in one table, and business units side by side
    Stakes      what the companies hold in other companies
    Documents   one company's reports, releases and slides, opened in a click

Agreed spec: project doc claude/pusula-companies.md. Guidance and
thesis measures are a later phase.
"""

from __future__ import annotations

import dash
from dash import html, dcc, callback, Input, Output, State

from core import theme
from pages import (companies_calendar, companies_compare, companies_documents,
                   companies_figures, companies_overview, companies_stakes,
                   companies_units)
from ui import companies as cui
from ui.layout import subtabs

dash.register_page(__name__, path="/companies", name="Companies", order=2.5)

TABS = {
    "Overview": companies_overview.render,
    "Calendar": companies_calendar.render,
    "Business units": companies_units.render,
    "Key figures": companies_figures.render,
    "Compare": companies_compare.render,
    "Stakes": companies_stakes.render,
    "Documents": companies_documents.render,
}


def layout():
    return html.Div([
        dcc.Store(id=cui.STORE, storage_type="session"),
        subtabs("co-tabs", list(TABS)),
        html.Div(html.Div(id="co-body"), style=theme.PAGE,
                 className="tools-page"),
    ])


@callback(Output("co-body", "children"), Input("co-tabs", "value"),
          State(cui.STORE, "data"))
def _render(tab, company_id):
    if tab in ("Business units", "Key figures", "Documents"):
        return TABS[tab](company_id)
    return TABS.get(tab, html.Div)()
