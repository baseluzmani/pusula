"""
Tools: scripts you run on demand, one tab each.

The list of tools lives in core/tools.py. A tool with its own page module
(YouTube transcript -> pages/tools_youtube.py) draws its own tab; any other
gets the standard tab here: a form built from its fields, Run, and the live
log of the background job.
"""

import importlib

import dash
from dash import (html, dcc, callback, Input, Output, State, ALL, ctx,
                  no_update)

from core import background, theme, tools
from core import help as help_content
from ui.help import help_title
from ui.layout import subtabs
from ui import tools as tui

dash.register_page(__name__, path="/tools", name="Tools", order=6)

TABS = tools.labels()

# Import each custom page now, so its callbacks are registered at start-up.
PAGES = {t.page: importlib.import_module(f"pages.{t.page}")
         for t in tools.TOOLS if t.page}

layout = html.Div([
    subtabs("tl-tabs", TABS),
    html.Div(html.Div(id="tl-body"), style=theme.PAGE, className="tools-page"),
])


@callback(Output("tl-body", "children"), Input("tl-tabs", "value"))
def render(label):
    tool = tools.by_label(label)
    if tool is None:
        return html.Div()
    if tool.page:
        return PAGES[tool.page].render()
    return _standard(tool)


# --- the standard tab -----------------------------------------------------

def _input(f):
    fid = {"type": "tl-field", "name": f.name}
    if f.kind == "flag":
        return dcc.Checklist(id=fid, options=[{"label": f" {f.label}",
                                               "value": "on"}],
                             value=["on"] if f.default else [])
    if f.kind == "choice":
        return dcc.Dropdown(id=fid, options=list(f.options), value=f.default,
                            clearable=False)
    if f.kind == "lines":
        return dcc.Textarea(id=fid, value=f.default or "",
                            placeholder=f.hint, className="tools-textarea",
                            style={**tui.INPUT, "minHeight": "80px"})
    return dcc.Input(id=fid, type="number" if f.kind == "number" else "text",
                     value=f.default, placeholder=f.hint,
                     className="tools-input", style=tui.INPUT)


def _standard(tool):
    running = background.busy(tool.id)
    key = f"tools.{help_content.slug(tool.label)}"
    fields = [tui.field("" if f.kind == "flag" else f.label, _input(f))
              for f in tool.fields]
    return html.Div([
        dcc.Store(id="tl-tool", data=tool.id),
        dcc.Store(id="tl-job", data={"log": running} if running else None),
        dcc.Interval(id="tl-poll", interval=2000, disabled=not running),
        html.Div([
            help_title(tool.label, key, {"fontSize": "17px", "fontWeight": 700,
                                         "color": theme.INK}),
            html.Div(tool.summary, style={"fontSize": "12.5px",
                                          "color": theme.SLATE,
                                          "margin": "2px 0 16px"}),
            html.Div([*fields,
                      html.Div(tui.button("Run", "tl-run", primary=True),
                               className="tools-field",
                               style={"alignSelf": "flex-end"})],
                     className="tools-row"),
            html.Div(tui.message("A run is going - following it below.")
                     if running else None, id="tl-msg"),
            tui.log_box("tl-log"),
        ], style=theme.CARD),
    ])


@callback(
    Output("tl-job", "data"),
    Output("tl-poll", "disabled"),
    Output("tl-msg", "children"),
    Input("tl-run", "n_clicks"),
    State("tl-tool", "data"),
    State({"type": "tl-field", "name": ALL}, "value"),
    State({"type": "tl-field", "name": ALL}, "id"),
    prevent_initial_call=True,
)
def _run(n, tool_id, values, ids):
    tool = tools.by_id(tool_id)
    if not n or tool is None:
        return no_update, no_update, no_update
    running = background.busy(tool.id)
    if running:
        return ({"log": running}, False,
                tui.message("A run is already going - following it below."))
    vals = {i["name"]: v for i, v in zip(ids, values)}
    log = background.start(tools.argv(tool, vals), tool.id)
    return {"log": log}, False, tui.message("Started.")


@callback(
    Output("tl-log", "children"),
    Output("tl-log", "style"),
    Output("tl-poll", "disabled", allow_duplicate=True),
    Output("tl-msg", "children", allow_duplicate=True),
    Input("tl-poll", "n_intervals"),
    Input("tl-job", "data"),
    State("tl-log", "style"),
    prevent_initial_call="initial_duplicate",
)
def _poll(_n, job, style):
    got = tui.poll_result(job, style)
    if got is None:
        return no_update, no_update, True, no_update
    text, style, finished, ok, msg = got
    return text, style, finished, tui.message(msg, ok or not finished)
