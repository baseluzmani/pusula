"""
Portfolio brief (core/brief.py) on the synthetic book the CSV export tests
use: every section builds, figures agree with the Portfolio and P&L tabs,
and the table helper is sound.

    python -m pytest tests/test_brief.py -q
"""
import re

import pandas as pd

from core import brief
from tests.test_csv_export import book  # noqa: F401  (pytest fixture)


def _rows(md: str, title: str) -> list[list[str]]:
    """Body rows of the first table after a '## title' heading."""
    block = []
    for ln in md.split(f"## {title}", 1)[1].splitlines():
        if ln.startswith("|"):
            block.append(ln)
        elif block:
            break                                  # end of the first table
    return [[c.strip() for c in ln.strip("|").split("|")] for ln in block[2:]]


def _gbp(s: str) -> float:
    return float(s.replace("£", "").replace(",", ""))


def test_default_is_summary_and_holdings(book):
    md = brief.build()
    assert md.startswith("# Portfolio brief - ")
    assert "## Summary" in md and "## Holdings" in md
    for other in ("## Allocation", "## Recent transactions",
                  "## Market context"):
        assert other not in md


def test_sections_follow_their_own_order(book):
    md = brief.build(["market", "holdings", "summary"])
    assert md.index("## Summary") < md.index("## Holdings") \
        < md.index("## Market context")


def test_holdings_match_the_portfolio_tab(book):
    from pages import portfolio_holdings as ph
    md = brief.build(["holdings"])
    rows = {r[1]: r for r in _rows(md, "Holdings")}
    frame = ph.holdings_frame("none").set_index("fund_id")
    for fid in ("YF:NVDA", "YF:SEMI.L", "YF:PHGP.L", "COMPOSITE:HSBC_EM"):
        assert abs(_gbp(rows[fid][6]) - frame.at[fid, "Value GBP"]) < 1
    assert "YF:BAE.L" not in rows                  # sold out in November
    assert rows["CASH"][6] == "£3,150"             # GBP 2,500 + TRY 30,000
    weights = [float(r[5].rstrip("%")) for r in rows.values()]
    assert abs(sum(weights) - 100) < 0.3
    assert rows["YF:NVDA"][4] == "Ahmet ISA, Burcu ISA"


def test_holdings_pnl_matches_the_pnl_tab(book):
    from pages import portfolio_pnl as pp
    md = brief.build(["holdings"])
    rows = {r[1]: r for r in _rows(md, "Holdings")}
    frame = pp.pnl_frame(False).set_index("fund_id")
    for fid in ("YF:NVDA", "YF:PHGP.L", "COMPOSITE:HSBC_EM"):
        assert abs(_gbp(rows[fid][10]) - frame.at[fid, "P&L GBP"]) < 1
        assert rows[fid][11] == f"{frame.at[fid, 'XIRR'] * 100:+.1f}%"
        ytd = frame.at[fid, "YTD %"] * 100
        assert rows[fid][9] == f"{ytd:+.1f}%"


def test_summary_and_snapshots(book):
    md = brief.build(["summary"])
    assert "- Investments: £" in md and "of which cash £3,150" in md
    assert "Latest day move:" in md
    snaps = [r[1] for r in _rows(md, "Summary")]
    assert len(snaps) == len(set(snaps))           # no snapshot twice


def test_allocation_adds_up(book):
    md = brief.build(["allocation"])
    part = md.split("By account", 1)[1]
    by_type = _rows(md, "Allocation")
    assert {r[0] for r in by_type} >= {"Fund", "Tech-AI", "Gold", "Cash"}
    assert abs(sum(float(r[2].rstrip("%")) for r in by_type) - 100) < 0.3
    accounts = [ln for ln in part.splitlines() if ln.startswith("| Ahmet")]
    assert accounts


def test_recent_transactions(book, monkeypatch):
    import datetime as dt

    class Day(dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 10)

    monkeypatch.setattr(brief, "date", Day)
    md = brief.build(["transactions"])
    rows = _rows(md, "Recent transactions")
    assert rows == [["20 Nov 2026", "SELL", "BAE Systems plc", "Burcu ISA",
                     "300", "1,700p", "£5,100"]]


def test_market_context_handles_missing_series(book):
    md = brief.build(["market"])
    rows = _rows(md, "Market context")
    assert [r[0] for r in rows] == ["GBP/USD"]     # only one in the book
    assert re.fullmatch(r"[+-]\d+\.\d%", rows[0][3])


def test_a_failing_section_does_not_cost_the_rest(book, monkeypatch):
    def boom(_book):
        raise RuntimeError("bad data")
    monkeypatch.setitem(brief.BUILDERS, "allocation", boom)
    md = brief.build(["holdings", "allocation"])
    assert "## Holdings" in md
    assert "Could not build this section: RuntimeError: bad data" in md


def test_table_helper():
    md = brief.table(["A", "B"], [["x|y", 1], ["z", 2]], {1})
    assert md.splitlines() == ["| A | B |", "| --- | ---: |",
                               "| x/y | 1 |", "| z | 2 |"]
    assert brief.table(["A"], []) == "_None._"


def test_formatters():
    assert brief._gbp(-1234.5) == "-£1,234"
    assert brief._gbp(None) == "—"
    assert brief._pct(3.14159, 2) == "+3.14%"
    assert brief._pct(float("nan")) == "—"
    assert brief._change(4.5, 4.25, "rate") == "+25bp"
    assert brief._change(110, 100, "price") == "+10.0%"
    assert brief._change(20, 18.5, "level") == "+1.5"
    assert brief._change(None, 1, "level") == "—"
    s = pd.Series([1.0, 2.0], index=pd.to_datetime(["2026-01-01",
                                                     "2026-02-01"]))
    assert brief._at_or_before(s, pd.Timestamp("2026-01-15")) == 1.0
    assert brief._at_or_before(s, pd.Timestamp("2025-12-01")) is None
