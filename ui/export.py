"""
ui.export
=========

CSV download for a table: a small "CSV" button beside the table's title and
the dcc.Download it fills.

What a page does
----------------
    from ui import export

    # layout: put the button beside the title
    export.with_csv(help_title("Holdings Detail", key), "pf-hold")

    # callback: rebuild the same frame the table was drawn from
    @callback(export.download("pf-hold"), export.clicked("pf-hold"),
              State(...filters...), prevent_initial_call=True)
    def _csv(_n, *filters):
        return export.send(frame, "portfolio_holdings", money=[...])

Rules every export follows (agreed Dec 2026)
--------------------------------------------
- The CSV is what the screen shows: same filters, toggles and snapshot. A
  display-only mode (P&L compact view, an unopened category) does not cut
  columns or rows.
- Numbers are raw: no symbols, no thousands separators, no "k". Money is
  rounded to 2 dp, everything else to 6 dp.
- Percentages are decimals: 0.1234 is 12.34%. Pages convert before calling
  send(), because some sources hold percent and some fractions.
- Dates are ISO (2026-12-13). Full names, never the shortened display ones.
- No totals row, except on the Portfolio -> Portfolio tab.
- File name pusula_<name>_<YYYY-MM-DD>.csv, UTF-8 with a BOM so Excel reads
  the pound sign.
"""

from __future__ import annotations

import re
from datetime import date

import pandas as pd
from dash import html, dcc, Input, Output

MONEY_DP = 2
OTHER_DP = 6


# --- layout -----------------------------------------------------------------

def csv_button(export_id: str, tip: str = "Download this table as CSV"):
    """The button and its download target. Ids: <export_id>-csv and
    <export_id>-dl."""
    return html.Span([
        html.Button("CSV", id=f"{export_id}-csv", n_clicks=0,
                    className="csv-btn", title=tip),
        dcc.Download(id=f"{export_id}-dl"),
    ], style={"display": "inline-flex", "flexShrink": 0})


def with_csv(title, export_id: str, tip: str = "Download this table as CSV"):
    """A title row with the CSV button at its right.

    The title's bottom margin moves to the row, so the button lines up with
    the text instead of sitting above the gap under it.
    """
    style = dict(getattr(title, "style", None) or {})
    gap = style.pop("marginBottom", None)
    title.style = {**style, "marginBottom": 0}
    return html.Div([title, csv_button(export_id, tip)],
                    style={"display": "flex", "alignItems": "center",
                           "justifyContent": "space-between", "gap": "10px",
                           "marginBottom": gap or 0})


def download(export_id: str) -> Output:
    return Output(f"{export_id}-dl", "data")


def clicked(export_id: str) -> Input:
    return Input(f"{export_id}-csv", "n_clicks")


# --- the file -----------------------------------------------------------------

def tidy(df: pd.DataFrame, money=()) -> pd.DataFrame:
    """Round numbers and turn dates into ISO strings. money: columns to 2 dp,
    every other float column to 6 dp."""
    out = df.copy()
    money = set(money or ())
    for col in out.columns:
        s = out[col]
        if pd.api.types.is_datetime64_any_dtype(s):
            out[col] = s.dt.strftime("%Y-%m-%d")
        elif pd.api.types.is_bool_dtype(s):
            continue
        elif pd.api.types.is_integer_dtype(s):
            continue
        elif pd.api.types.is_numeric_dtype(s):
            # + 0.0 turns -0.0 (a closed position's cost) into 0.0.
            out[col] = s.round(MONEY_DP if col in money else OTHER_DP) + 0.0
        elif s.dtype == object:
            # Mixed columns (a number with a blank, a Timestamp among Nones)
            # arrive as object: round and format cell by cell.
            out[col] = s.map(lambda v, m=col in money: _cell(v, m))
    return out


def _cell(v, money):
    if v is None:
        return None
    if isinstance(v, (pd.Timestamp, date)):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, bool):
        return v
    if isinstance(v, float):
        if pd.isna(v):
            return None
        return round(v, MONEY_DP if money else OTHER_DP) + 0.0
    return v


def filename(name: str, day: date | None = None) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_").lower()
    return f"pusula_{slug}_{(day or date.today()).isoformat()}.csv"


def to_bytes(df: pd.DataFrame, money=()) -> bytes:
    text = tidy(df, money).to_csv(index=False, lineterminator="\n")
    return text.encode("utf-8-sig")


def send(df: pd.DataFrame, name: str, money=()) -> dict:
    """What a download callback returns."""
    return dcc.send_bytes(to_bytes(df, money), filename(name), type="text/csv")


def pct(v):
    """Percent (12.3) to decimal (0.123); None stays None."""
    if v is None:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return float(v) / 100.0
