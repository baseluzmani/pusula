"""
Tools -> PDF to text.

    Convert PDFs   choose PDFs (a phone's file picker works), optional page
                   range, Convert; scripts/pdf_to_text.py runs in the
                   background and its log shows here
    Text           the selected result: Copy, Download .md, Delete
    Saved PDFs     results kept PDF_TEXT_KEEP_DAYS (Data -> Config), newest
                   first

The conversion itself is core/pdftext.py: page markers, tables as Markdown
tables, repeated headers and footers dropped, scans reported.
"""

from __future__ import annotations

import base64

from dash import (html, dcc, callback, Input, Output, State, ALL, ctx,
                  no_update)

from core import background, theme, pdftext as pt
from ui.layout import card
from ui import tools as tui

JOB = "pdf_to_text"


def render():
    days = pt.keep_days()
    pt.purge(days)
    running = background.busy(JOB)
    rows = pt.saved()
    return html.Div([
        dcc.Store(id="pdf-job", data={"log": running} if running else None),
        dcc.Store(id="pdf-waiting", data=[]),
        dcc.Store(id="pdf-selected", data=rows[0]["id"] if rows else None),
        dcc.Store(id="pdf-refresh", data=0),
        dcc.Interval(id="pdf-poll", interval=2000, disabled=not running),
        dcc.Download(id="pdf-dl"),

        card("Convert PDFs", html.Div([
            dcc.Upload(
                id="pdf-upload", multiple=True, accept=".pdf,application/pdf",
                max_size=pt.MAX_MB * 1024 * 1024,
                children=html.Div(["Choose PDFs", html.Span(
                    " or drop them here", className="pdf-drop-hint")]),
                className="pdf-upload"),
            html.Div(id="pdf-waiting-list"),
            html.Div([
                tui.field("Pages (optional)", dcc.Input(
                    id="pdf-pages", value="", type="text",
                    placeholder="all, or e.g. 1-3, 7",
                    className="tools-input", style=tui.INPUT),
                    grow=1, min_width="160px"),
                html.Div(tui.button("Convert", "pdf-run", primary=True),
                         className="tools-field",
                         style={"alignSelf": "flex-end"}),
                html.Div(tui.button("Clear", "pdf-clear"),
                         className="tools-field",
                         style={"alignSelf": "flex-end"}),
            ], className="tools-row", style={"marginTop": "12px"}),
            html.Div(tui.message("A run is going - following it below.")
                     if running else None, id="pdf-msg"),
            tui.log_box("pdf-log"),
        ]), help_key="tools.pdf-to-text.convert"),

        card("Text", html.Div(id="pdf-view"),
             help_key="tools.pdf-to-text.text"),

        card("Saved PDFs", html.Div([
            html.Div(id="pdf-list"),
            html.Div(f"Kept for {days} days, then deleted "
                     "(PDF_TEXT_KEEP_DAYS in Data → Config).",
                     style={"fontSize": "11.5px", "color": theme.SLATE,
                            "marginTop": "10px"}),
        ]), help_key="tools.pdf-to-text.saved"),
    ])


# --- drawing --------------------------------------------------------------

def _stats(m: dict) -> str:
    bits = [tui.when(m.get("saved_at")),
            f"pages {m.get('pages') or '—'} of {m.get('pages_total') or '—'}",
            f"{m.get('tables') or 0} table(s)",
            f"{m.get('words') or 0:,} words",
            f"~{pt.textstore.tokens(m.get('words') or 0):,} tokens"]
    if m.get("scanned"):
        bits.append("looks like a scan")
    return " · ".join(bits)


@callback(Output("pdf-list", "children"),
          Input("pdf-refresh", "data"), Input("pdf-selected", "data"))
def _list(_refresh, selected):
    rows = pt.saved()
    if not rows:
        return tui.empty("Nothing saved yet.")
    return html.Div([tui.item_row("pdf-pick", m["id"], m.get("title"),
                                  _stats(m), selected) for m in rows])


@callback(Output("pdf-view", "children"),
          Input("pdf-selected", "data"), Input("pdf-refresh", "data"))
def _view(pid, _refresh):
    m = pt.details(pid) if pid else None
    text = pt.load_text(pid) if m else None
    if not m or text is None:
        return tui.empty("Convert a PDF above, or pick one from the saved "
                         "list.")
    return tui.text_panel("pdf", m.get("title") or pid, _stats(m), text)


@callback(Output("pdf-waiting-list", "children"),
          Input("pdf-waiting", "data"))
def _waiting(items):
    if not items:
        return None
    def size(mb):
        return f"{mb:.1f} MB" if mb >= 1 else f"{max(1, round(mb * 1024))} KB"
    return html.Div([html.Div(f"Ready: {it['name']} ({size(it['mb'])})",
                              className="yt-meta")
                     for it in items], style={"marginTop": "10px"})


# --- uploading ---------------------------------------------------------------

@callback(Output("pdf-waiting", "data"),
          Output("pdf-msg", "children"),
          Output("pdf-upload", "contents"),
          Input("pdf-upload", "contents"),
          State("pdf-upload", "filename"), State("pdf-waiting", "data"),
          prevent_initial_call=True)
def _upload(contents, names, items):
    if not contents:
        return no_update, no_update, no_update
    items = list(items or [])
    problems = []
    for content, name in zip(contents, names or []):
        try:
            data = base64.b64decode(content.split(",", 1)[1])
            pid = pt.stash(name, data)
        except (ValueError, IndexError) as err:
            problems.append(str(err) or f"{name}: could not read it")
            continue
        if pid not in [i["id"] for i in items]:
            items.append({"id": pid, "name": name,
                          "mb": len(data) / 1024 / 1024})
    msg = (tui.message("; ".join(problems), ok=False) if problems
           else tui.message(f"{len(items)} PDF(s) ready - press Convert."))
    return items, msg, None          # clearing lets the same file be re-chosen


@callback(Output("pdf-waiting", "data", allow_duplicate=True),
          Output("pdf-msg", "children", allow_duplicate=True),
          Input("pdf-clear", "n_clicks"), State("pdf-waiting", "data"),
          prevent_initial_call=True)
def _clear(n, items):
    if not n:
        return no_update, no_update
    for it in items or []:
        pt.discard(it["id"])
    return [], None


# --- picking, downloading, deleting ---------------------------------------

@callback(Output("pdf-selected", "data", allow_duplicate=True),
          Input({"type": "pdf-pick", "id": ALL}, "n_clicks"),
          prevent_initial_call=True)
def _pick(clicks):
    if not ctx.triggered_id or not any(clicks or []):
        return no_update
    return ctx.triggered_id["id"]


@callback(Output("pdf-dl", "data"),
          Input("pdf-dl-btn", "n_clicks"), State("pdf-selected", "data"),
          prevent_initial_call=True)
def _download(n, pid):
    text = pt.load_text(pid) if n and pid else None
    if text is None:
        return no_update
    title = (pt.details(pid) or {}).get("title") or pid
    stem = title[:-4] if title.lower().endswith(".pdf") else title
    return dcc.send_string(text, f"{stem}.md")


@callback(Output("pdf-selected", "data", allow_duplicate=True),
          Output("pdf-refresh", "data", allow_duplicate=True),
          Input("pdf-del", "n_clicks"),
          State("pdf-selected", "data"), State("pdf-refresh", "data"),
          prevent_initial_call=True)
def _delete(n, pid, refresh):
    if not n or not pid:
        return no_update, no_update
    pt.delete(pid)
    rows = pt.saved()
    return (rows[0]["id"] if rows else None), (refresh or 0) + 1


# --- running --------------------------------------------------------------

@callback(
    Output("pdf-job", "data"),
    Output("pdf-poll", "disabled"),
    Output("pdf-msg", "children", allow_duplicate=True),
    Output("pdf-waiting", "data", allow_duplicate=True),
    Input("pdf-run", "n_clicks"),
    State("pdf-waiting", "data"), State("pdf-pages", "value"),
    prevent_initial_call=True,
)
def _run(n, items, pages):
    if not n:
        return no_update, no_update, no_update, no_update
    ids = [i["id"] for i in items or [] if pt.waiting(i["id"])]
    if not ids:
        return (no_update, no_update,
                tui.message("Choose a PDF first.", ok=False), no_update)
    if (pages or "").strip():
        try:
            pt.check_pages(pages)
        except ValueError as err:
            return (no_update, no_update, tui.message(str(err), ok=False),
                    no_update)
    running = background.busy(JOB)
    if running:
        return ({"log": running}, False,
                tui.message("A run is already going - following it below."),
                no_update)
    log = background.start(["scripts/pdf_to_text.py", *ids, "--pages",
                            (pages or "").strip()], JOB)
    return ({"log": log, "ids": ids}, False,
            tui.message(f"Converting {len(ids)} PDF(s)…"), [])


@callback(
    Output("pdf-log", "children"),
    Output("pdf-log", "style"),
    Output("pdf-poll", "disabled", allow_duplicate=True),
    Output("pdf-msg", "children", allow_duplicate=True),
    Output("pdf-refresh", "data", allow_duplicate=True),
    Output("pdf-selected", "data", allow_duplicate=True),
    Input("pdf-poll", "n_intervals"), Input("pdf-job", "data"),
    State("pdf-log", "style"), State("pdf-refresh", "data"),
    prevent_initial_call="initial_duplicate",
)
def _poll(_n, job, style, refresh):
    got = tui.poll_result(job, style)
    if got is None:
        return no_update, no_update, True, no_update, no_update, no_update
    text, style, finished, ok, msg = got
    if not finished:
        return text, style, False, tui.message(msg), no_update, no_update
    pick = next((p for p in (job.get("ids") or []) if pt.exists(p)), None)
    if pick is None:
        rows = pt.saved()
        pick = rows[0]["id"] if rows else None
    return (text, style, True, tui.message(msg, ok), (refresh or 0) + 1,
            pick if pick else no_update)
