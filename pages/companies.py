"""
Companies: the single stocks held, from their own publications.

    Overview    the companies, their latest quarter and next results, and
                Check for new
    Calendar    past and upcoming earnings dates for all of them
    Documents   one company's reports, releases and slides, opened in a click

Agreed spec: project doc claude/pusula-companies.md. Business units, key
figures, guidance and comparison are later phases.
"""

from __future__ import annotations

import dash
from dash import html, dcc, callback, Input, Output

from core import theme
from pages import companies_calendar, companies_documents, companies_overview
from ui import companies as cui
from ui.layout import subtabs

dash.register_page(__name__, path="/companies", name="Companies", order=2.5)

TABS = {
    "Overview": companies_overview.render,
    "Calendar": companies_calendar.render,
    "Documents": companies_documents.render,
}


def layout():
    return html.Div([
        dcc.Store(id=cui.STORE, storage_type="session"),
        subtabs("co-tabs", list(TABS)),
        html.Div(html.Div(id="co-body"), style=theme.PAGE,
                 className="tools-page"),
    ])


@callback(Output("co-body", "children"), Input("co-tabs", "value"))
def _render(tab):
    return TABS.get(tab, lambda: html.Div())()
