"""
Shared pieces of the Tools section: buttons, a message line, the log box,
and the background-job helpers every tool tab uses.

Class names (tools-*) carry the phone layout in assets/pusula.css: on a
narrow screen inputs and buttons go full width and text boxes use 16px type
so the phone does not zoom in when you tap them.
"""

from __future__ import annotations

from dash import html

from core import background, theme

LABEL = {"display": "block", "fontSize": "10.5px", "fontWeight": 600,
         "letterSpacing": "0.07em", "textTransform": "uppercase",
         "color": theme.SLATE, "marginBottom": "5px"}

INPUT = {"padding": "8px 10px", "fontSize": "13px", "borderRadius": "5px",
         "border": f"1px solid {theme.LINE}", "color": theme.TEXT,
         "boxSizing": "border-box", "width": "100%",
         "fontFamily": "inherit"}


def button(label, id_, primary=False, danger=False, **extra):
    """A Pusula button. ``extra`` passes attributes such as className or
    data-target (the copy buttons)."""
    colour = theme.NEGATIVE if danger else theme.INK
    style = {"padding": "8px 16px", "borderRadius": "5px",
             "fontSize": "12.5px", "fontWeight": 600, "cursor": "pointer",
             "whiteSpace": "nowrap",
             "border": "none" if primary else f"1px solid "
                       f"{theme.NEGATIVE if danger else theme.LINE}",
             "backgroundColor": theme.NEEDLE if primary else theme.SURFACE,
             "color": "#fff" if primary else colour}
    cls = " ".join(c for c in ("tools-btn", extra.pop("className", "")) if c)
    return html.Button(label, id=id_, n_clicks=0, style=style,
                       className=cls, **extra)


def field(label, component, grow=1, min_width="180px"):
    return html.Div([html.Label(label, style=LABEL), component],
                    className="tools-field",
                    style={"flex": f"{grow} 1 {min_width}",
                           "minWidth": min_width})


def message(text, ok=True):
    if not text:
        return None
    colour = theme.POSITIVE if ok else theme.NEEDLE
    return html.Div(text, style={
        "padding": "9px 14px", "borderRadius": "4px", "fontSize": "12.5px",
        "fontWeight": 500, "color": colour, "marginTop": "12px",
        "border": f"1px solid {colour}44", "background": f"{colour}0D"})


LOG_STYLE = {"display": "none", "marginTop": "12px", "padding": "10px 12px",
             "background": "#F6F7F9", "border": f"1px solid {theme.LINE}",
             "borderRadius": "4px", "fontSize": "11.5px",
             "whiteSpace": "pre-wrap", "wordBreak": "break-word",
             "maxHeight": "260px", "overflowY": "auto", **theme.NUM}


def log_box(id_, text=""):
    style = dict(LOG_STYLE, display="block" if text else "none")
    return html.Pre(text, id=id_, style=style)


def poll_result(job: dict | None, style: dict | None):
    """Shared poll step. Returns (log text, log style, finished, ok, message)
    for a job store {'log': path}; None when there is no job."""
    if not job or not job.get("log"):
        return None
    s = background.status(job["log"], tail=30)
    style = dict(style or LOG_STYLE, display="block")
    if not s["finished"]:
        return s["text"], style, False, False, "Running…"
    if s["stalled"]:
        msg = "The log stopped changing - the run may have been killed."
    elif s["ok"]:
        msg = "Finished."
    else:
        msg = "Finished with errors - see the log."
    return s["text"], style, True, s["ok"], msg
