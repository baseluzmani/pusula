"""
Shared pieces of the Companies section: dates and labels as shown, status
chips, and a table that scrolls sideways on a phone.

The company picked on any tab is remembered in one store (co-company), so
moving between tabs keeps it.
"""

from __future__ import annotations

from datetime import date

from dash import html

from core import companies as co
from core import theme

STORE = "co-company"

CHIP = {"display": "inline-block", "padding": "1px 8px", "borderRadius": "9px",
        "fontSize": "11px", "fontWeight": 600, "whiteSpace": "nowrap"}


def start_company(remembered: str | None) -> str | None:
    """The company a tab opens with: the one picked last, or the first."""
    from core.repo import companies as repo
    if remembered and repo.company(remembered):
        return remembered
    first = repo.companies()
    return first[0]["id"] if first else None


def chip(text: str, colour: str, title: str | None = None):
    return html.Span(text, title=title, style={
        **CHIP, "color": colour, "background": f"{colour}14"})


def day(value: str | None) -> str:
    """'2026-10-28' -> '28 Oct 2026'."""
    if not value:
        return "—"
    d = date.fromisoformat(value[:10])
    return f"{d.day} {d:%b %Y}"


def days_away(value: str, today: date | None = None) -> str:
    n = (date.fromisoformat(value) - (today or date.today())).days
    if n == 0:
        return "today"
    if n == 1:
        return "tomorrow"
    return f"in {n} days" if n > 0 else \
        f"{-n} day{'s' if n < -1 else ''} ago"


def dated(value: str, note: str = ""):
    """A coming date with how far away it is underneath."""
    return html.Span([
        html.Span(day(value), style={"whiteSpace": "nowrap"}),
        html.Span(f" {note}" if note else "", style={"color": theme.SLATE}),
        html.Div(days_away(value), className="yt-meta",
                 style={"whiteSpace": "nowrap"})])


def move(value: float | None, digits: int = 1):
    """A price move, coloured; a dash when there is none."""
    if value is None:
        return html.Span("—", style={"color": theme.NEUTRAL})
    colour = theme.POSITIVE if value > 0 else theme.NEGATIVE \
        if value < 0 else theme.SLATE
    return html.Span(f"{value * 100:+.{digits}f}%", style={"color": colour})


def size(n: int | None) -> str:
    mb = (n or 0) / 1024 / 1024
    return f"{mb:.1f} MB" if mb >= 1 else f"{max(1, round(mb * 1024))} KB"


def label(period: str, company: dict) -> str:
    return co.period_label(period, company["year_end_month"])


def table(head: list, rows: list, numeric: set | None = None,
          small: set | None = None):
    """``head``: column names. ``rows``: lists of cells. ``numeric``: columns
    set in figures, right-aligned. ``small``: columns left out on a phone."""
    numeric, small = numeric or set(), small or set()

    def cls(i):
        return " ".join(c for c, on in (("num", head[i] in numeric),
                                        ("co-wide", head[i] in small)) if on)
    return html.Div(html.Table([
        html.Thead(html.Tr([html.Th(h, className=cls(i))
                            for i, h in enumerate(head)])),
        html.Tbody([html.Tr([html.Td(c, className=cls(i))
                             for i, c in enumerate(r)]) for r in rows]),
    ], className="pz co-table"), className="co-scroll")
