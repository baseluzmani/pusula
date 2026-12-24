"""
Companies -> Documents: one company's saved files.

    Reports and results   a quarter-by-type grid; a click opens the file in a
                          new tab (core.company_files serves it by id)
    Add a document        upload a file, or paste the link of a PDF or Excel
                          file; for slides, data packs and transcripts
    Files                 every file, with Text (for Claude), PDF or Download,
                          and Delete
    Text                  the chosen file as text; made in the background by
                          scripts/company_text.py the first time, then saved
"""

from __future__ import annotations

import base64
from datetime import date

from dash import (html, dcc, callback, clientside_callback, Input, Output,
                  State, ALL, ctx, no_update)

from core import background, company_pdf, company_text, theme
from core import companies as co
from core import company_files as files
from core.repo import companies as repo
from ui import companies as cui
from ui import tools as tui
from ui.layout import card

JOB = "company_text"
PDF_JOB = "company_pdf"


def render(company_id=None):
    everyone = repo.companies(active=None)
    names = [{"label": c["name"] + ("" if c["active"] else " (archived)"),
              "value": c["id"]} for c in everyone]
    return html.Div([
        dcc.Store(id="co-doc-refresh", data=0),
        dcc.Store(id="co-text-job"),
        dcc.Store(id="co-text-doc"),
        dcc.Store(id="co-del-doc"),
        dcc.Store(id="co-pdf-job"),
        dcc.Store(id="co-pdf-ready"),
        dcc.Interval(id="co-pdf-poll", interval=1000, disabled=True),
        html.Div(id="co-scroll-sink", style={"display": "none"}),
        dcc.Interval(id="co-text-poll", interval=1500, disabled=True),
        dcc.Download(id="co-text-dl"),
        dcc.ConfirmDialog(id="co-del-ask"),

        html.Div(tui.field("Company", dcc.Dropdown(
            id="co-doc-company", options=names, clearable=False,
            value=cui.start_company(company_id),
            placeholder="Pick a company"), grow=0, min_width="280px"),
            className="tools-row", style={"marginBottom": "16px"}),

        card("Reports and results", html.Div(id="co-grid"),
             help_key="companies.documents.grid"),

        card("Add a document", html.Div([
            html.Div([
                tui.field("Quarter", dcc.Dropdown(
                    id="co-add-period", clearable=False),
                    grow=1, min_width="130px"),
                tui.field("Type", dcc.Dropdown(
                    id="co-add-type", clearable=False, value="Slides",
                    options=list(co.DOC_TYPES)), grow=1, min_width="130px"),
                tui.field("Link to a PDF or Excel file", dcc.Input(
                    id="co-add-link", type="url", value="",
                    placeholder="https://…", className="tools-input",
                    style=tui.INPUT), grow=3, min_width="220px"),
                html.Div(tui.button("Save link", "co-add-go"),
                         className="tools-field",
                         style={"alignSelf": "flex-end"}),
            ], className="tools-row"),
            dcc.Upload(
                id="co-upload", multiple=True,
                max_size=files.MAX_MB * 1024 * 1024,
                children=html.Div(["Or choose files", html.Span(
                    " or drop them here", className="pdf-drop-hint")]),
                className="pdf-upload", style={"marginTop": "14px"}),
            dcc.Loading(html.Div(id="co-add-msg"), type="dot",
                        color=theme.NEEDLE),
        ]), help_key="companies.documents.add"),

        card("Files", html.Div([html.Div(id="co-pdf-msg"),
                                html.Div(id="co-files")]),
             help_key="companies.documents.files"),

        html.Div(card("Text", html.Div([
            html.Div(id="co-text-msg"), html.Div(id="co-text-view")]),
            help_key="companies.documents.text"),
            id="co-text-card", style={"display": "none"}),
    ])


# --- which company -----------------------------------------------------------

@callback(Output(cui.STORE, "data", allow_duplicate=True),
          Input("co-doc-company", "value"), prevent_initial_call=True)
def _remember(shown):
    return shown or no_update


def _is_page(d: dict) -> bool:
    return (d["path"] or "").endswith(".html")


# --- the grid and the list -----------------------------------------------------

def _file_link(d: dict, text: str):
    new = html.Span("●", className="co-new", title="Not opened yet") \
        if not d["seen"] else None
    return html.A([text, new], href=files.link(d["id"]), target="_blank",
                  className="co-doc", title=f"{d['title']}, "
                                            f"{cui.size(d['size'])}")


def grid(company: dict, today: date | None = None):
    docs = repo.documents(company["id"])
    month = company["year_end_month"]
    periods = co.recent_periods(today or date.today(), month,
                                repo.docs_from())
    periods = sorted(set(periods) | {d["period_end"] for d in docs},
                     reverse=True)
    body = []
    for p in periods:
        row = [cui.label(p, company)]
        for t in co.DOC_TYPES:
            own = [d for d in docs if d["period_end"] == p
                   and d["doc_type"] == t]
            row.append(html.Span([_file_link(
                d, d["title"] if t == "Report" and len(d["title"]) < 30
                else "Open" if len(own) == 1 else f"Open {i + 1}")
                for i, d in enumerate(own)])
                if own else html.Span("—", style={"color": theme.NEUTRAL}))
        body.append(row)
    return cui.table(["Quarter", *co.DOC_TYPES], body)


@callback(Output("co-grid", "children"), Output("co-files", "children"),
          Output("co-add-period", "options"), Output("co-add-period", "value"),
          Input("co-doc-company", "value"), Input("co-doc-refresh", "data"),
          State("co-add-period", "value"))
def _show(company_id, _refresh, period):
    c = repo.company(company_id)
    if not c:
        return tui.empty("Pick a company."), None, [], None
    docs = repo.documents(c["id"])
    rows = []
    for d in docs:
        meta = [cui.label(d["period_end"], c), d["doc_type"],
                cui.size(d["size"])]
        if d["published"]:
            meta.append(f"filed {cui.day(d['published'])}")
        meta.append({"sec": "from the SEC", "link": "from a link",
                     "upload": "uploaded"}[d["added_by"]])
        rows.append(html.Div([
            html.Div([html.A(d["title"], href=files.link(d["id"]),
                             target="_blank", className="yt-view-title",
                             style={"fontSize": "13.5px"}),
                      html.Div(" · ".join(meta), className="yt-meta")],
                     className="co-file-name"),
            html.Div([
                html.Button("Text", id={"type": "co-text", "id": d["id"]},
                            n_clicks=0, className="co-small",
                            title="Show as text to paste into Claude")
                if company_text.readable(d) else None,
                html.Button("PDF", id={"type": "co-pdf", "id": d["id"]},
                            n_clicks=0, className="co-small",
                            title="Save as PDF to Downloads")
                if _is_page(d) else
                html.A("Download", href=files.link(d["id"]) + "/save",
                       className="co-small", title="Save to Downloads"),
                html.Button("Delete", id={"type": "co-del", "id": d["id"]},
                            n_clicks=0, className="co-small co-danger"),
            ], className="co-file-buttons"),
        ], className="co-file", id={"type": "co-row", "id": d["id"]}))
    listing = [html.Div(rows) if rows else tui.empty(
        "Nothing saved yet. Press Check for new on Overview, or add a "
        "document above.")]
    gone = len(repo.documents(c["id"], hidden=True))
    if gone:
        listing.append(html.Button(
            f"Download {gone} deleted filing{'s' if gone > 1 else ''} again "
            "at the next check", id={"type": "co-restore", "id": c["id"]},
            n_clicks=0, className="co-small", style={"marginTop": "12px"}))

    options = co.recent_periods(date.today(), c["year_end_month"],
                                min(repo.docs_from(), co.history_start()))
    values = [{"label": cui.label(p, c), "value": p} for p in options]
    keep = period if period in options else (options[0] if options else None)
    return grid(c), html.Div(listing), values, keep


# --- adding ------------------------------------------------------------------

@callback(Output("co-add-msg", "children"),
          Output("co-doc-refresh", "data"), Output("co-add-link", "value"),
          Output("co-upload", "contents"),
          Input("co-add-go", "n_clicks"), Input("co-upload", "contents"),
          State("co-upload", "filename"), State("co-doc-company", "value"),
          State("co-add-period", "value"), State("co-add-type", "value"),
          State("co-add-link", "value"), State("co-doc-refresh", "data"),
          prevent_initial_call=True)
def _add(n, contents, names, company, period, doc_type, url, refresh):
    nothing = (no_update,) * 4
    by_link = ctx.triggered_id == "co-add-go"
    if (by_link and not n) or (not by_link and not contents):
        return nothing
    if not (repo.company(company) and period and doc_type):
        return (tui.message("Pick a company, quarter and type first.",
                            ok=False), no_update, no_update, None)
    done, problems = 0, []
    if by_link:
        try:
            files.add_link(company, period, doc_type, url)
            done = 1
        except ValueError as err:
            problems.append(str(err))
    else:
        for content, name in zip(contents, names or []):
            try:
                data = base64.b64decode(content.split(",", 1)[1])
                files.add_upload(company, period, doc_type, name, data)
                done += 1
            except (ValueError, IndexError) as err:
                problems.append(str(err) or f"{name}: could not read it")
    said = f"{done} file{'s' if done > 1 else ''} saved. " if done else ""
    return (tui.message(said + " ".join(problems), ok=not problems),
            (refresh or 0) + 1 if done else no_update,
            "" if by_link and done else no_update, None)


# --- deleting ----------------------------------------------------------------

@callback(Output("co-del-ask", "displayed"), Output("co-del-ask", "message"),
          Output("co-del-doc", "data"),
          Input({"type": "co-del", "id": ALL}, "n_clicks"),
          prevent_initial_call=True)
def _ask(clicks):
    if not ctx.triggered_id or not any(clicks or []):
        return no_update, no_update, no_update
    d = repo.document(ctx.triggered_id["id"])
    if not d:
        return no_update, no_update, no_update
    c = repo.company(d["company"])
    after = ("It can be downloaded from the SEC again."
             if d["added_by"] == "sec" else "This cannot be undone.")
    return (True, f"Delete {c['name']} {cui.label(d['period_end'], c)}, "
                  f"{d['title']}? {after}", d["id"])


@callback(Output("co-doc-refresh", "data", allow_duplicate=True),
          Input("co-del-ask", "submit_n_clicks"), State("co-del-doc", "data"),
          State("co-doc-refresh", "data"), prevent_initial_call=True)
def _delete(n, doc_id, refresh):
    if not n or not doc_id or not files.delete(doc_id):
        return no_update
    return (refresh or 0) + 1


@callback(Output("co-doc-refresh", "data", allow_duplicate=True),
          Input({"type": "co-restore", "id": ALL}, "n_clicks"),
          State("co-doc-refresh", "data"), prevent_initial_call=True)
def _restore(clicks, refresh):
    if not ctx.triggered_id or not any(clicks or []):
        return no_update
    repo.forget_hidden(ctx.triggered_id["id"])
    return (refresh or 0) + 1


# --- text for Claude ---------------------------------------------------------

@callback(Output("co-text-doc", "data"), Output("co-text-job", "data"),
          Output("co-text-poll", "disabled"),
          Output("co-text-card", "style"),
          Input({"type": "co-text", "id": ALL}, "n_clicks"),
          Input("co-doc-company", "value"), prevent_initial_call=True)
def _want_text(clicks, _company):
    if ctx.triggered_id == "co-doc-company":
        return None, None, True, {"display": "none"}
    if not ctx.triggered_id or not any(clicks or []):
        return (no_update,) * 4
    doc_id = ctx.triggered_id["id"]
    doc = repo.document(doc_id)
    if company_text.saved_text(doc) is not None:
        return doc_id, None, True, {}
    job = f"{JOB}_{doc_id}"
    log = background.busy(job) or background.start(
        ["scripts/company_text.py", str(doc_id)], job)
    return doc_id, {"log": log}, False, {}


@callback(Output("co-text-view", "children"), Output("co-text-msg", "children"),
          Output("co-text-poll", "disabled", allow_duplicate=True),
          Input("co-text-doc", "data"), Input("co-text-job", "data"),
          Input("co-text-poll", "n_intervals"),
          prevent_initial_call=True)
def _show_text(doc_id, job, _n):
    doc = repo.document(doc_id) if doc_id else None
    if not doc:
        return None, None, True
    text = company_text.saved_text(doc)
    if text is None:
        got = tui.poll_result(job, None)
        if got and got[2]:                      # finished without a text
            last = [ln for ln in got[0].splitlines()
                    if ln.strip() and not ln.startswith("==")]
            return None, tui.message(last[-1] if last else got[4],
                                     ok=False), True
        return None, tui.message("Turning it into text - a long report can "
                                 "take a minute…"), False
    from core.textstore import tokens
    c = repo.company(doc["company"])
    words = len(text.split())
    title = (f"{c['name']} {cui.label(doc['period_end'], c)} - "
             f"{doc['title']}")
    return (tui.text_panel("co-txt", title, f"{words:,} words · "
                           f"~{tokens(words):,} tokens", text,
                           href=files.link(doc["id"]), delete=False,
                           download="Download text"),
            None, True)


@callback(Output("co-text-dl", "data"), Input("co-txt-dl-btn", "n_clicks"),
          State("co-text-doc", "data"), prevent_initial_call=True)
def _download(n, doc_id):
    doc = repo.document(doc_id) if n and doc_id else None
    text = company_text.saved_text(doc)
    if text is None:
        return no_update
    return dcc.send_string(text, f"{doc['company']}_{doc['period_end']}_"
                                 f"{co.slug(doc['title'])}.md")


@callback(Output({"type": "co-row", "id": ALL}, "className"),
          Input("co-text-doc", "data"), Input("co-files", "children"),
          State({"type": "co-row", "id": ALL}, "id"))
def _mark(doc_id, _files, rows):
    return ["co-file co-chosen" if r["id"] == doc_id else "co-file"
            for r in rows]


# The text opens at the bottom of the page: go there when it is asked for.
clientside_callback(
    """function (doc) {
        if (doc) {
            setTimeout(function () {
                var el = document.getElementById("co-text-card");
                if (el) { el.scrollIntoView({behavior: "smooth"}); }
            }, 150);
        }
        return "";
    }""",
    Output("co-scroll-sink", "children"), Input("co-text-doc", "data"),
    prevent_initial_call=True)


# --- PDF ---------------------------------------------------------------------

@callback(Output("co-pdf-job", "data"), Output("co-pdf-poll", "disabled"),
          Output("co-pdf-msg", "children"),
          Input({"type": "co-pdf", "id": ALL}, "n_clicks"),
          prevent_initial_call=True)
def _want_pdf(clicks):
    if not ctx.triggered_id or not any(clicks or []):
        return no_update, no_update, no_update
    doc_id = ctx.triggered_id["id"]
    if not company_pdf.browser():
        return None, True, tui.message(company_pdf.NEEDS, ok=False)
    job = f"{PDF_JOB}_{doc_id}"
    log = background.busy(job) or background.start(
        ["scripts/company_pdf.py", str(doc_id)], job)
    return ({"log": log, "doc": doc_id}, False,
            tui.message("Making the PDF - it goes to your Downloads when "
                        "ready…"))


@callback(Output("co-pdf-ready", "data"),
          Output("co-pdf-poll", "disabled", allow_duplicate=True),
          Output("co-pdf-msg", "children", allow_duplicate=True),
          Input("co-pdf-poll", "n_intervals"), State("co-pdf-job", "data"),
          prevent_initial_call=True)
def _pdf_poll(_n, job):
    got = tui.poll_result(job, None)
    if got is None:
        return no_update, True, no_update
    text, _style, finished, ok, said = got
    if not finished:
        return no_update, False, no_update
    lines = [ln for ln in text.splitlines()
             if ln.strip() and not ln.startswith("==")]
    if not ok:
        return no_update, True, tui.message(lines[-1] if lines else said,
                                            ok=False)
    return ({"url": files.link(job["doc"]) + "/pdf", "log": job["log"]}, True,
            tui.message(f"PDF ready ({lines[-1]}) - see your Downloads."))


# An address that is sent as a file downloads without leaving the page.
clientside_callback(
    """function (ready) {
        if (ready) { window.location.href = ready.url; }
        return "";
    }""",
    Output("co-scroll-sink", "title"), Input("co-pdf-ready", "data"),
    prevent_initial_call=True)
