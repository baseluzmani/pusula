"""
Tools -> YouTube transcript.

    Fetch transcripts   paste links, Run; scripts/youtube_transcript.py runs
                        in the background and its log shows here
    Transcript          the selected one: Copy (whole text to the clipboard),
                        Download .txt (to the device you are on), Delete
    Saved transcripts   everything kept (TRANSCRIPT_KEEP_DAYS, Data ->
                        Config), newest first; tap one to show it

Copy is done by assets/tools.js in the click itself rather than by a Dash
callback: browsers only allow writing to the clipboard during a click, and
over plain http (how Pusula is served) navigator.clipboard does not exist.

Files live in ~/data/transcripts (core/transcripts.py). Built for a phone as
much as a desktop: Share -> copy link in the YouTube app, paste, Run, Copy.
"""

from __future__ import annotations

from datetime import datetime

from dash import (html, dcc, callback, Input, Output, State, ALL, ctx,
                  no_update)

from core import background, theme, transcripts as tr
from ui.layout import card
from ui import tools as tui

JOB = "youtube_transcript"


def render():
    days = tr.keep_days()
    tr.purge(days)
    running = background.busy(JOB)
    rows = tr.saved()
    return html.Div([
        dcc.Store(id="yt-job", data={"log": running} if running else None),
        dcc.Store(id="yt-selected", data=rows[0]["id"] if rows else None),
        dcc.Store(id="yt-refresh", data=0),
        dcc.Interval(id="yt-poll", interval=2000, disabled=not running),
        dcc.Download(id="yt-dl"),

        card("Fetch transcripts", html.Div([
            html.Div([
                tui.field("YouTube links", dcc.Textarea(
                    id="yt-links", value="", className="tools-textarea",
                    placeholder="Paste one or more links, one per line",
                    style={**tui.INPUT, "minHeight": "74px"}),
                    grow=4, min_width="260px"),
                tui.field("Languages", dcc.Input(
                    id="yt-langs", value="en, tr", type="text",
                    className="tools-input", style=tui.INPUT),
                    grow=1, min_width="110px"),
                html.Div(tui.button("Run", "yt-run", primary=True),
                         className="tools-field",
                         style={"alignSelf": "flex-end"}),
            ], className="tools-row"),
            html.Div(tui.message("A run is going - following it below.")
                     if running else None, id="yt-msg"),
            tui.log_box("yt-log"),
        ]), help_key="tools.youtube-transcript.fetch"),

        card("Transcript", html.Div(id="yt-view"),
             help_key="tools.youtube-transcript.text"),

        card("Saved transcripts", html.Div([
            html.Div(id="yt-list"),
            html.Div(f"Kept for {days} days, then deleted "
                     "(TRANSCRIPT_KEEP_DAYS in Data → Config).",
                     style={"fontSize": "11.5px", "color": theme.SLATE,
                            "marginTop": "10px"}),
        ]), help_key="tools.youtube-transcript.saved"),
    ])


# --- drawing --------------------------------------------------------------

def _when(iso: str | None) -> str:
    try:
        d = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return "—"
    return d.strftime("%d %b %H:%M")


def _stats(m: dict) -> str:
    bits = [_when(m.get("fetched_at")),
            f"{m.get('words') or 0:,} words",
            f"~{tr.tokens(m.get('words') or 0):,} tokens"]
    if m.get("language"):
        bits.append(m["language"] + (" auto" if m.get("auto") else ""))
    return " · ".join(bits)


def _row(m: dict, selected: str | None):
    cls = "yt-item selected" if m["id"] == selected else "yt-item"
    return html.Div([
        html.Div(m.get("title") or m["id"], className="yt-title"),
        html.Div(f"{m['id']} · {_stats(m)}", className="yt-meta"),
    ], id={"type": "yt-pick", "id": m["id"]}, n_clicks=0, className=cls,
        role="button")


def _empty(text):
    return html.Div(text, style={"color": theme.SLATE, "fontSize": "13px",
                                 "padding": "6px 0"})


@callback(Output("yt-list", "children"),
          Input("yt-refresh", "data"), Input("yt-selected", "data"))
def _list(_refresh, selected):
    rows = tr.saved()
    if not rows:
        return _empty("Nothing saved yet.")
    return html.Div([_row(m, selected) for m in rows])


@callback(Output("yt-view", "children"),
          Input("yt-selected", "data"), Input("yt-refresh", "data"))
def _view(vid, _refresh):
    m = tr.details(vid) if vid else None
    text = tr.load_text(vid) if m else None
    if not m or text is None:
        return _empty("Fetch a video above, or pick one from the saved list.")
    return html.Div([
        html.A(m.get("title") or m["id"], href=m.get("url"), target="_blank",
               rel="noopener", className="yt-view-title"),
        html.Div(_stats(m), className="yt-meta", style={"marginTop": "3px"}),
        html.Div([
            tui.button("Copy", "yt-copy", primary=True,
                       className="copy-btn", **{"data-target": "yt-text"}),
            tui.button("Download .txt", "yt-dl-btn"),
            tui.button("Delete", "yt-del", danger=True),
        ], className="tools-row yt-actions"),
        dcc.Textarea(id="yt-text", value=text, readOnly=True,
                     className="yt-text", style={**tui.INPUT,
                                                 "height": "260px",
                                                 "lineHeight": "1.5"}),
    ])


# --- picking, downloading, deleting ---------------------------------------

@callback(Output("yt-selected", "data", allow_duplicate=True),
          Input({"type": "yt-pick", "id": ALL}, "n_clicks"),
          prevent_initial_call=True)
def _pick(clicks):
    if not ctx.triggered_id or not any(clicks or []):
        return no_update
    return ctx.triggered_id["id"]


@callback(Output("yt-dl", "data"),
          Input("yt-dl-btn", "n_clicks"), State("yt-selected", "data"),
          prevent_initial_call=True)
def _download(n, vid):
    text = tr.load_text(vid) if n and vid else None
    if text is None:
        return no_update
    return dcc.send_string(text, f"{vid}.txt")


@callback(Output("yt-selected", "data", allow_duplicate=True),
          Output("yt-refresh", "data", allow_duplicate=True),
          Input("yt-del", "n_clicks"),
          State("yt-selected", "data"), State("yt-refresh", "data"),
          prevent_initial_call=True)
def _delete(n, vid, refresh):
    if not n or not vid:
        return no_update, no_update
    tr.delete(vid)
    rows = tr.saved()
    return (rows[0]["id"] if rows else None), (refresh or 0) + 1


# --- running --------------------------------------------------------------

@callback(
    Output("yt-job", "data"),
    Output("yt-poll", "disabled"),
    Output("yt-msg", "children"),
    Output("yt-links", "value"),
    Input("yt-run", "n_clicks"),
    State("yt-links", "value"), State("yt-langs", "value"),
    prevent_initial_call=True,
)
def _run(n, links, langs):
    if not n:
        return no_update, no_update, no_update, no_update
    ids, bad = tr.parse_links(links)
    if not ids:
        why = f" ({', '.join(bad[:3])})" if bad else ""
        return (no_update, no_update,
                tui.message(f"No YouTube link found{why}.", ok=False),
                no_update)
    running = background.busy(JOB)
    if running:
        return ({"log": running}, False,
                tui.message("A run is already going - following it below."),
                no_update)
    log = background.start(
        ["scripts/youtube_transcript.py", *ids, "--languages",
         ",".join(tr.languages(langs))], JOB)
    note = f"Fetching {len(ids)} video(s)…"
    if bad:
        note += f" Skipped {len(bad)} piece(s) that were not links."
    return {"log": log, "ids": ids}, False, tui.message(note), ""


@callback(
    Output("yt-log", "children"),
    Output("yt-log", "style"),
    Output("yt-poll", "disabled", allow_duplicate=True),
    Output("yt-msg", "children", allow_duplicate=True),
    Output("yt-refresh", "data", allow_duplicate=True),
    Output("yt-selected", "data", allow_duplicate=True),
    Input("yt-poll", "n_intervals"), Input("yt-job", "data"),
    State("yt-log", "style"), State("yt-refresh", "data"),
    prevent_initial_call="initial_duplicate",
)
def _poll(_n, job, style, refresh):
    got = tui.poll_result(job, style)
    if got is None:
        return no_update, no_update, True, no_update, no_update, no_update
    text, style, finished, ok, msg = got
    if not finished:
        return text, style, False, tui.message(msg), no_update, no_update
    # Show the first video of this run that was saved, else the newest.
    pick = next((v for v in (job.get("ids") or []) if tr.exists(v)), None)
    if pick is None:
        rows = tr.saved()
        pick = rows[0]["id"] if rows else None
    return (text, style, True, tui.message(msg, ok), (refresh or 0) + 1,
            pick if pick else no_update)
