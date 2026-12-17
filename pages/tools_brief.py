"""
Tools -> Portfolio brief.

Tick the sections (Summary and Holdings by default; the ticks are
remembered in this browser), Build, then Copy or Download. The text is built
by core/brief.py from the same figures as the Portfolio and P&L tabs. It is
quick, so it runs inside the page rather than as a background job, and it is
not saved - build it again when you want a fresh one.
"""

from __future__ import annotations

from datetime import datetime

from dash import html, dcc, callback, Input, Output, State, no_update

from core import brief, textstore, theme
from ui.layout import card
from ui import tools as tui


def render():
    return html.Div([
        dcc.Download(id="pb-dl"),
        card("Build a brief", html.Div([
            html.Div("Pick what to include. Summary and Holdings are "
                     "enough for most questions; add the rest when the "
                     "question needs them.",
                     style={"fontSize": "12.5px", "color": theme.SLATE,
                            "marginBottom": "10px"}),
            dcc.Checklist(
                id="pb-sections",
                options=[{"label": f" {label}", "value": key}
                         for key, label in brief.SECTIONS],
                value=list(brief.DEFAULT), persistence=True, inline=True,
                persistence_type="local", className="pb-sections",
                labelStyle={"display": "inline-flex", "alignItems": "center",
                            "marginRight": "18px", "fontSize": "13.5px",
                            "padding": "4px 0", "cursor": "pointer"}),
            html.Div(tui.button("Build brief", "pb-build", primary=True),
                     className="tools-row", style={"marginTop": "12px"}),
        ]), help_key="tools.portfolio-brief.build"),
        card("Brief", dcc.Loading(html.Div(
            tui.empty("Press Build brief."), id="pb-view"),
            type="dot", color=theme.NEEDLE),
            help_key="tools.portfolio-brief.text"),
    ])


@callback(Output("pb-view", "children"),
          Input("pb-build", "n_clicks"), State("pb-sections", "value"),
          prevent_initial_call=True)
def _build(n, sections):
    if not n:
        return no_update
    if not sections:
        return tui.empty("Tick at least one section.")
    text = brief.build(sections)
    words = len(text.split())
    meta = (f"{datetime.now():%d %b %H:%M} · {words:,} words · "
            f"~{textstore.tokens(words):,} tokens")
    return tui.text_panel("pb", "Portfolio brief", meta, text, delete=False)


@callback(Output("pb-dl", "data"),
          Input("pb-dl-btn", "n_clicks"), State("pb-text", "value"),
          prevent_initial_call=True)
def _download(n, text):
    if not n or not text:
        return no_update
    return dcc.send_string(text, f"pusula_brief_{datetime.now():%Y-%m-%d}.md")
