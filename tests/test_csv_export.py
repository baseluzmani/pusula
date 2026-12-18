"""
CSV exports (ui/export.py): the file format, each export's frame against the
screen it comes from, and that every CSV button on a page has its download
callback.

    python -m pytest tests/test_csv_export.py -q
"""
import math
import random
import sqlite3
from datetime import date, timedelta

import dash
import pandas as pd
import pytest

from core import config
from ui import export


# --- a small portfolio and spending book --------------------------------------

INSTRUMENTS = [
    # fund_id, name, asset type, ccy, unit, category, vehicle, first price
    ("YF:NVDA", "NVIDIA Corporation", "Tech-AI", "USD", "dollar", "NVIDIA",
     "Stock", 120.0),
    ("YF:SEMI.L", "iShares MSCI Global Semiconductors UCITS ETF USD (Acc)",
     "Tech-AI", "USD", "dollar", "Semis", "ETF", 9.0),
    ("YF:PHGP.L", "WisdomTree Physical Gold GBP", "Gold", "GBP", "pence",
     "Physical Gold", "ETF", 18000.0),
    ("YF:BAE.L", "BAE Systems plc", "Defence", "GBP", "pence", "BAE Systems",
     "Stock", 1300.0),
    ("COMPOSITE:HSBC_EM", "HSBC Pension EM", "Fund", "GBP", "pound", "EM",
     "Fund", 1.6),
    ("YF:GBPUSD=X", "GBP/USD", "FX", "USD", "dollar", "FX", None, 1.27),
    ("YF:GBPTRY=X", "GBP/TRY", "FX", "TRY", "lira", "FX", None, 44.0),
]
TRADES = [
    ("YF:NVDA", "Ahmet ISA", "2025-02-03", "BUY", 30, 125, "USD", 1.25, 2.0),
    ("YF:NVDA", "Burcu ISA", "2025-06-10", "BUY", 10, 140, "USD", 1.30, 2.0),
    ("YF:NVDA", "Ahmet ISA", "2026-03-02", "SELL", 5, 170, "USD", 1.33, 2.0),
    ("YF:NVDA", "Ahmet ISA", "2026-06-01", "DIVIDEND", 1.2, 1, "USD", 1.33, 0),
    ("YF:SEMI.L", "Ahmet ISA", "2025-04-01", "BUY", 400, 8.5, "USD", 1.29, 0),
    ("YF:PHGP.L", "Ahmet SIPP", "2025-03-05", "BUY", 20, 17500, "GBP", 1, 5),
    ("YF:BAE.L", "Burcu ISA", "2025-01-15", "BUY", 300, 1250, "GBP", 1, 5),
    ("YF:BAE.L", "Burcu ISA", "2026-11-20", "SELL", 300, 1700, "GBP", 1, 5),
    ("COMPOSITE:HSBC_EM", "Ahmet SIPP", "2025-01-10", "BUY", 50000, 1.55,
     "GBP", 1, 0),
]
SNAP = "2026-10-31"


@pytest.fixture
def book(tmp_path, monkeypatch):
    path = tmp_path / "funds.db"
    monkeypatch.setattr(config, "DB_PATH", path)
    random.seed(7)
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE instruments (fund_id TEXT PRIMARY KEY, name TEXT,
          asset_type TEXT, currency TEXT, price_unit TEXT, category TEXT,
          subcategory TEXT, source TEXT, source_id TEXT, provider TEXT,
          holdings_id TEXT, active INTEGER DEFAULT 1, vehicle TEXT);
        CREATE TABLE prices (id INTEGER PRIMARY KEY AUTOINCREMENT,
          fund_id TEXT, date TEXT, open REAL, high REAL, low REAL,
          close REAL, volume INTEGER);
        CREATE TABLE accounts (id INTEGER PRIMARY KEY, name TEXT UNIQUE,
          owner TEXT, wrapper TEXT, sort_order INTEGER,
          active INTEGER DEFAULT 1);
        CREATE TABLE transactions (id INTEGER PRIMARY KEY AUTOINCREMENT,
          fund_id TEXT, account TEXT, trade_date TEXT, type TEXT,
          quantity REAL, price REAL, currency TEXT, fx_rate REAL,
          price_unit TEXT, commission REAL DEFAULT 0);
        CREATE TABLE portfolio_holdings (fund_id TEXT PRIMARY KEY,
          units REAL);
        CREATE TABLE cash_accounts (id INTEGER PRIMARY KEY, name TEXT,
          currency TEXT, amount REAL);
        CREATE TABLE portfolio_snapshots (id INTEGER PRIMARY KEY,
          snap_date TEXT, total_gbp REAL);
        CREATE TABLE snapshot_holdings (snapshot_id INTEGER, fund_id TEXT,
          units REAL, value_gbp REAL);
        CREATE TABLE snapshot_cash (snapshot_id INTEGER, name TEXT,
          currency TEXT, amount REAL, value_gbp REAL);
        CREATE TABLE networth_history (date TEXT, total_gbp REAL);
        CREATE TABLE composites (fund_id TEXT PRIMARY KEY,
          display_name TEXT, asset_type TEXT, account TEXT);
        CREATE TABLE composite_components (composite_fund_id TEXT,
          component_fund_id TEXT, weight REAL);
        CREATE TABLE app_settings (key TEXT PRIMARY KEY, value TEXT,
          value_type TEXT, description TEXT);
        CREATE TABLE macro_series (id TEXT PRIMARY KEY, source TEXT,
          source_id TEXT);
        CREATE TABLE macro_observations (series_id TEXT, date TEXT,
          value REAL);
    """)
    days = [date(2025, 1, 2) + timedelta(d) for d in range(700)]
    days = [d for d in days if d.weekday() < 5 and d <= date(2026, 12, 11)]
    for fid, name, at, ccy, unit, cat, veh, p in INSTRUMENTS:
        con.execute("INSERT INTO instruments (fund_id, name, asset_type, "
                    "currency, price_unit, category, source, vehicle) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (fid, name, at, ccy, unit, cat, "yahoo", veh))
        for d in days:
            p *= math.exp(random.gauss(0.0004, 0.012))
            con.execute("INSERT INTO prices (fund_id, date, close) "
                        "VALUES (?,?,?)", (fid, d.isoformat(), round(p, 4)))
    con.executemany("INSERT INTO transactions (fund_id, account, trade_date,"
                    " type, quantity, price, currency, fx_rate, commission) "
                    "VALUES (?,?,?,?,?,?,?,?,?)", TRADES)
    held = {}
    for fid, _a, _d, kind, qty, *_ in TRADES:
        held[fid] = held.get(fid, 0) + {"BUY": qty, "SELL": -qty}.get(kind, 0)
    con.executemany("INSERT INTO portfolio_holdings VALUES (?,?)",
                    [(f, u) for f, u in held.items() if u > 0])
    con.executemany("INSERT INTO cash_accounts (name, currency, amount) "
                    "VALUES (?,?,?)", [("Ahmet ISA", "GBP", 2500.0),
                                       ("Ziraat", "TRY", 30000.0)])
    for sid, d in enumerate(["2026-08-31", "2026-09-30", SNAP], start=1):
        con.execute("INSERT INTO portfolio_snapshots VALUES (?,?,?)",
                    (sid, d, 0))
        for fid, v in [("YF:NVDA", 4000 + sid), ("YF:BAE.L", 3800),
                       ("COMPOSITE:HSBC_EM", 78000)]:
            con.execute("INSERT INTO snapshot_holdings VALUES (?,?,?,?)",
                        (sid, fid, None, v))
        con.execute("INSERT INTO snapshot_cash VALUES (?,?,?,?,?)",
                    (sid, "Ahmet ISA", "GBP", 2500, 2500))
        con.execute("INSERT INTO networth_history VALUES (?,?)",
                    (d, 88300 + sid))
    con.commit()

    from core.repo import spending as sp_repo
    sp_repo.ensure_tables()
    con.executemany("INSERT INTO spend_cards (name, sort_order, currency) "
                    "VALUES (?,?,?)", [("Amex", 1, "GBP")])
    con.executemany("INSERT INTO spend_categories VALUES (?,?)",
                    [("Food", 1), ("Home", 2), ("Finance", 3), ("Income", 4)])
    con.execute("INSERT INTO spend_statements (card, currency, period_from, "
                "period_to, previous_balance, new_balance, debits, credits, "
                "lines, filename, imported_at) VALUES ('Amex', 'GBP', "
                "'2026-10-01', '2026-10-31', 0, 70, 70, 0, 3, 'oct.pdf', "
                "'2026-11-02')")
    con.executemany(
        "INSERT INTO spend_transactions (date, card, description, amount, "
        "category, subcategory, status, statement_id, note) "
        "VALUES (?,?,?,?,?,?,?,?,?)", [
            ("2026-10-02", "Amex", "TESCO", -40.0, "Food", "Groceries",
             "confirmed", 1, None),
            ("2026-10-05", "Amex", "PIZZA", -20.0, "Food", "Eating out",
             "confirmed", 1, None),
            ("2026-10-09", "Amex", "CLEANER", -10.0, "Home", "Cleaning",
             "confirmed", 1, None),
            ("2026-11-09", "Amex", "CARD REPAYMENT", -500.0, "Finance",
             "Card", "confirmed", None, None),
            ("2026-11-25", "Amex", "PAYROLL", 5000.0, "Income", "Salary",
             "confirmed", None, None),
            ("2026-12-01", "Amex", "AMAZON MKTPLACE", -12.5, None, None,
             "pending", None, "check"),
        ])
    con.executemany("INSERT INTO spend_rules (keyword, category, subcategory,"
                    " priority, amount_kind, amount, note) "
                    "VALUES (?,?,?,?,?,?,?)",
                    [("TESCO", "Food", "Groceries", 10, None, None, None),
                     ("CLEANER", "Home", "Cleaning", 20, "exact", 10.0, "x")])
    con.commit()
    con.close()
    return path


def _csv_lines(df, money=()):
    return export.to_bytes(df, money).decode("utf-8-sig").splitlines()


# --- the file format ----------------------------------------------------------

def test_file_format():
    df = pd.DataFrame({
        "Date": pd.to_datetime(["2026-12-13", "2026-01-02"]),
        "Value GBP": [1234.5678, -0.0],
        "Weight": [0.123456789, None],
        "Days": pd.array([3, None], dtype="Int64"),
        "Mixed": [pd.Timestamp("2026-05-01"), None],
        "Name": ["Fund £ one", "Two"],
    })
    raw = export.to_bytes(df, money=["Value GBP"])
    assert raw.startswith(b"\xef\xbb\xbf")             # Excel reads the £
    lines = raw.decode("utf-8-sig").splitlines()
    assert lines[0] == "Date,Value GBP,Weight,Days,Mixed,Name"
    assert lines[1] == "2026-12-13,1234.57,0.123457,3,2026-05-01,Fund £ one"
    assert lines[2] == "2026-01-02,0.0,,,,Two"           # no -0.0, blanks empty


def test_filename_and_pct():
    assert export.filename("P&L ROCI", date(2026, 12, 13)) == \
        "pusula_p_l_roci_2026-12-13.csv"
    assert export.pct(12.5) == 0.125
    assert export.pct(None) is None and export.pct(float("nan")) is None


def test_send_shape():
    out = export.send(pd.DataFrame({"a": [1]}), "x")
    assert out["base64"] and out["type"] == "text/csv"
    assert out["filename"].startswith("pusula_x_")


# --- Portfolio -> Portfolio (the tab with totals) -------------------------------

def test_holdings_frame_matches_table_and_totals(book):
    from pages import portfolio_holdings as m
    rows, _snap, total, _show, _label = m._data("none")
    df = m.holdings_frame("none")
    body, last = df.iloc[:-1], df.iloc[-1]
    assert list(body["fund_id"]) == [r["fund_id"] for r in rows]
    assert last["Fund"] == "TOTAL"
    assert last["Value GBP"] == pytest.approx(total)
    assert body["Value GBP"].sum() == pytest.approx(total)
    assert body["Weight"].sum() == pytest.approx(1.0)       # decimals
    # full name, not the 32-character display one
    assert "iShares MSCI Global Semiconductors UCITS ETF USD (Acc)" in \
        set(body["Fund"])
    nvda = body.set_index("fund_id").loc["YF:NVDA"]
    assert nvda["Accounts"] == "Ahmet ISA; Burcu ISA"
    assert "Change GBP" not in df.columns


def test_holdings_frame_with_snapshot(book):
    from pages import portfolio_holdings as m
    df = m.holdings_frame(SNAP)
    assert f"{SNAP} GBP" in df.columns and "Change %" in df.columns
    bae = df.set_index("fund_id").loc["YF:BAE.L"]        # sold since
    assert bae["Value GBP"] == 0 and bae["Change %"] == pytest.approx(-1.0)
    last = df.iloc[-1]
    body = df.iloc[:-1]
    assert last["Change GBP"] == pytest.approx(body["Change GBP"].sum())


@pytest.mark.parametrize("which,name", [(0, "Category"), (1, "Asset type"),
                                        (2, "Account")])
def test_breakdown_frames_have_totals(book, which, name):
    from pages import portfolio_holdings as m
    _rows, _snap, total, _show, _label = m._data(SNAP)
    df = m.breakdown_frame(SNAP, which, name)
    body, last = df.iloc[:-1], df.iloc[-1]
    assert last[name] == "Total"
    assert last["Value GBP"] == pytest.approx(body["Value GBP"].sum())
    assert f"{SNAP} GBP" in df.columns
    if which < 2:
        assert last["Value GBP"] == pytest.approx(total)
        assert last["Weight"] == pytest.approx(1.0)


def test_summary_frame_has_totals(book):
    from pages import portfolio_summary as m
    rows, _snap, total, _label = m._data(SNAP)
    df = m.summary_frame(SNAP)
    body, last = df.iloc[:-1], df.iloc[-1]
    assert list(body["fund_id"]) == [r["fund_id"] for r in rows]
    assert last["Fund"] == "TOTAL"
    assert last["Value GBP"] == pytest.approx(total)
    assert body["Weight"].sum() == pytest.approx(1.0)
    assert last["Change GBP"] == pytest.approx(body["Change GBP"].sum())
    bae = body.set_index("fund_id").loc["YF:BAE.L"]        # sold since
    assert bae["Change %"] == pytest.approx(-1.0)
    plain = m.summary_frame("none")
    assert "Change GBP" not in plain.columns
    assert plain.iloc[-1]["Fund"] == "TOTAL"


# --- the other Portfolio tabs: no totals ------------------------------------

def test_pnl_frame(book):
    from pages import portfolio_pnl as m
    shut = m.pnl_frame(False)
    both = m.pnl_frame(True)
    assert set(shut["Status"]) == {"open"}
    assert "YF:BAE.L" in set(both["fund_id"]) - set(shut["fund_id"])
    assert "TOTAL" not in set(both["Fund"])
    for col in ("Net cost", "XIRR", "1D GBP", "YTD %", "Net cash in GBP"):
        assert col in shut.columns
    df, *_ = m._data()
    open_df = df[df["qty"] > 0]
    assert shut["Value GBP"].sum() == pytest.approx(
        open_df["current_value"].sum())
    gold = shut.set_index("fund_id").loc["YF:PHGP.L"]
    assert gold["Price unit"] == "pence"
    assert gold["Net cost"] == pytest.approx(17525.0)    # pence, like price
    assert abs(shut["1D %"]).max() < 1                   # decimals


def test_roci_frames(book):
    from pages import pnl_analysis as m
    shown = m.table_frame("", 0)
    assert set(shown["Status"]) == {"open"}
    assert len(m.table_frame("", 1)) == len(shown) + 1   # BAE, closed
    assert list(m.table_frame("nvid", 0)["fund_id"]) == ["YF:NVDA"]
    assert str(shown["Days since buy"].dtype) == "Int64"
    line = _csv_lines(m.table_frame("bae", 1))[1]
    assert ",2026-11-20," in line                        # last sell date
    assert m.capital_frame([]) is None
    cap = m.capital_frame(["YF:NVDA", "YF:SEMI.L"])
    assert list(cap.columns)[0] == "Date" and len(cap.columns) == 3


def test_transactions_frame(book):
    from pages import portfolio_txns as m
    args = (None, "2025-01-01", None, "ALL", None, "ALL")
    df = m.txns_frame(*args)
    assert len(df) == len(TRADES)
    assert m._table(*args)[1] == f"{len(TRADES)} transactions"
    assert df["txn_id"].notna().all()
    buys = m.txns_frame(None, "2025-01-01", None, "BUY", ["Burcu ISA"], "ALL")
    assert set(buys["Account"]) == {"Burcu ISA"} and set(buys["Type"]) == {"BUY"}
    div = df[df["Type"] == "DIVIDEND"].iloc[0]
    assert pd.isna(div["Qty"]) and pd.isna(div["Price"])
    assert div["P&L %"] == pytest.approx(1.0)


def test_accounts_frame(book):
    from pages import portfolio_accounts as m
    df = m.accounts_frame()
    shown = m._accounts(None)[1]                         # "£134,727"
    assert df["Value GBP"].sum() == pytest.approx(
        float(shown.strip("£").replace(",", "")), abs=1)
    assert set(df["Line"]) == {"Holding", "Cash"}
    assert df.loc[df["Fund"] == "Cash (TRY)", "Cash amount"].iloc[0] == 30000


def test_chart_frames(book):
    from pages import portfolio_charts as m
    nw = m._networth_data("2026-09-01")
    assert [str(d)[:10] for d in nw["date"]] == ["2026-09-30", SNAP]
    cats = m.categories_frame("2026-01-01")
    assert cats.columns[0] == "Date" and len(cats) == 3
    pivot, cols = m._category_pivot("2026-01-01")
    assert list(cats.columns[1:]) == cols


# --- Spending ---------------------------------------------------------------------

def test_spending_frames(book):
    from pages import (spending_overview as ov, spending_statements as st,
                       spending_queue as q, spending_rules as ru)
    months = ov.month_frame("2026", ["income", "pending"], ["Finance"], [], [])
    assert set(months["Section"]) == {"Spending", "Income", "Pending"}
    assert "Finance" not in set(months["Category"])
    oct_food = months[(months["Category"] == "Food")]["Oct"].sum()
    assert oct_food == pytest.approx(-60.0)

    df, name = st.cats_frame(1)
    assert name.startswith("statement_Amex_2026-10-01")
    assert df["Amount"].sum() == pytest.approx(-70.0)
    assert df["Share"].sum() == pytest.approx(1.0)
    assert st.cats_frame(None) is None

    pend = q.pending_frame("All", None, None, None, ["y"])
    assert list(pend["Description"]) == ["AMAZON MKTPLACE"]
    assert list(pend["Note"]) == ["check"]

    rules = ru.rules_frame(None, None)
    assert list(rules["Keyword"]) == ["TESCO", "CLEANER"]
    assert list(ru.rules_frame("Home", None)["Keyword"]) == ["CLEANER"]


# --- every button has its download ---------------------------------------------

def _ids(component, out):
    cid = getattr(component, "id", None)
    if isinstance(cid, str):
        out.add(cid)
    kids = getattr(component, "children", None)
    if kids is None:
        return out
    for k in kids if isinstance(kids, (list, tuple)) else [kids]:
        if hasattr(k, "to_plotly_json"):
            _ids(k, out)
    return out


EXPECTED = {
    "portfolio_holdings": {"pf-hold", "pf-bycat", "pf-bytype", "pf-byacc"},
    "portfolio_summary": {"psum"},
    "portfolio_pnl": {"pnl"},
    "pnl_analysis": {"basket-table", "basket-capital"},
    "portfolio_txns": {"ptx"},
    "portfolio_accounts": {"pac"},
    "portfolio_charts": {"pch-networth", "pch-categories"},
    "spending_overview": {"sp-ov"},
    "spending_queue": {"sp-mq-all"},
    "spending_rules": {"sp-ru-rules"},
}


def test_every_csv_button_has_a_callback(book):
    import importlib
    from dash._callback import GLOBAL_CALLBACK_MAP
    outputs = " ".join(GLOBAL_CALLBACK_MAP)
    for module, ids in EXPECTED.items():
        page = importlib.import_module(f"pages.{module}")
        found = {i[:-4] for i in _ids(page.render(), set())
                 if i.endswith("-csv")}
        assert found == ids, (module, found)
        for i in ids:
            assert f"{i}-dl.data" in outputs, i
    # The statement's button is drawn with its statement, not in render().
    import pages.spending_statements  # noqa: F401
    assert "sp-st-cats-dl.data" in " ".join(GLOBAL_CALLBACK_MAP)
