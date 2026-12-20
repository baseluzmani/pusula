"""XIRR, period return and market-value exposure in core.roce.

    python -m pytest tests/test_xirr.py -q
"""
import pandas as pd
import pytest

from core.roce import (aggregate, compute_position, held_days, npv,
                        period_return, xirr)


def flows(pairs):
    s = pd.Series({pd.Timestamp(d): v for d, v in pairs})
    return s.sort_index()


def ledger(rows):
    """rows: (date, qty, cash_flow), as core.roce.load_trades gives them."""
    df = pd.DataFrame(rows, columns=["date", "qty", "cash_flow"])
    df["date"] = pd.to_datetime(df["date"])
    return df


# --- the solver ---------------------------------------------------------------

def test_matches_excel_documented_example():
    # Microsoft's XIRR help page example: 0.373362535 (37.34%).
    f = flows([("2008-01-01", -10000), ("2008-03-01", 2750),
               ("2008-10-30", 4250), ("2009-02-15", 3250),
               ("2009-04-01", 2750)])
    assert xirr(f) == pytest.approx(0.373362535, abs=1e-6)


def test_one_year_doubling_is_100_percent():
    f = flows([("2025-01-01", -100), ("2026-01-01", 200)])
    assert xirr(f) == pytest.approx(1.0, abs=1e-9)


def test_microsoft_ledger_from_the_transactions_tab():
    # MSFT buys, a sale near the top, dividends and two buys back, with
    # 160 shares worth 56,013 on 18 Dec 2026 (Transactions tab totals).
    f = flows([("2026-05-15", -9511), ("2026-05-28", -9453),
               ("2026-06-12", 20.35), ("2026-06-23", -5672),
               ("2026-07-14", -14202), ("2026-09-11", 87.57),
               ("2026-11-09", 20292), ("2026-12-11", 60.74),
               ("2026-12-15", -13513), ("2026-12-17", -13643),
               ("2026-12-18", 56013)])
    rate = xirr(f)
    assert rate == pytest.approx(0.664, abs=0.001)
    assert abs(npv(f, rate)) < 1e-6 * f.abs().sum()


def test_no_rate_without_time_or_without_both_signs():
    assert xirr(flows([("2026-01-05", -1000), ("2026-01-05", 1150)])) is None
    assert xirr(flows([("2026-01-01", -1000), ("2026-02-01", -50)])) is None
    assert xirr(flows([("2026-01-01", 1000)])) is None


def test_period_return_compounds_over_days_held():
    assert period_return(0.10, 730) == pytest.approx(1.1 ** 2 - 1)
    assert period_return(None, 730) is None
    assert period_return(0.10, 0) is None


def test_held_days_leaves_out_today_while_still_held():
    assert held_days(366, still_held=True) == 365
    assert held_days(365, still_held=False) == 365
    assert held_days(1, still_held=True) == 0


# --- positions ----------------------------------------------------------------

ASOF = pd.Timestamp("2026-12-18")


def test_profit_taken_out_does_not_shrink_the_return():
    """Selling half at a profit then holding: P&L and XIRR come from the
    cash flows, so a holding that has repaid its cost still has a sensible,
    positive return (ROCE divided by cost and went haywire here)."""
    t = ledger([("2025-12-18", 100, -1000.0),      # 100 at £10
                ("2026-06-18", -60, 1500.0)])      # 60 at £25: cost repaid
    p = compute_position(t, latest_price=20.0, asof=ASOF)
    assert p.total_pnl == pytest.approx(40 * 20 + 1500 - 1000)
    assert p.value == pytest.approx(800.0)
    assert p.xirr is not None and p.xirr > 1.0
    assert p.period_return == pytest.approx(p.xirr, rel=1e-3)   # one year


def test_exposure_uses_daily_closes():
    t = ledger([("2026-12-01", 10, -100.0)])
    closes = pd.Series([10.0, 12.0, 14.0],
                       index=pd.to_datetime(["2026-12-01", "2026-12-08",
                                             "2026-12-15"]))
    p = compute_position(t, latest_price=15.0, asof=ASOF, closes_gbp=closes)
    v = p.daily_value
    assert v[pd.Timestamp("2026-12-05")] == pytest.approx(100.0)
    assert v[pd.Timestamp("2026-12-10")] == pytest.approx(120.0)
    assert v[ASOF] == pytest.approx(150.0)          # today: the live mark
    assert p.value == pytest.approx(150.0)
    assert p.peak_value == pytest.approx(150.0)
    assert p.value_gap_days == 0
    assert 100 < p.avg_value < 150


def test_held_days_before_the_first_close_are_valued_at_cost():
    t = ledger([("2026-12-01", 10, -100.0)])
    closes = pd.Series([12.0], index=pd.to_datetime(["2026-12-10"]))
    p = compute_position(t, latest_price=12.0, asof=ASOF, closes_gbp=closes)
    assert p.value_gap_days == 9                    # 1 to 9 Dec
    assert p.daily_value[pd.Timestamp("2026-12-03")] == pytest.approx(100.0)


def test_transfer_between_accounts_changes_nothing():
    """A same-day sell and buy of the same units (a move between accounts)
    leaves value, P&L and XIRR as they were. (It does move book cost, which
    is why held days are valued at closes, not at cost.)"""
    closes = pd.Series([10.0, 13.0, 15.0],
                       index=pd.to_datetime(["2025-01-02", "2025-07-01",
                                             "2026-01-02"]))
    base = [("2025-01-02", 100, -1000.0)]
    moved = base + [("2025-07-01", -100, 1300.0), ("2025-07-01", 100, -1300.0)]
    a = compute_position(ledger(base), 15.0, ASOF, closes_gbp=closes)
    b = compute_position(ledger(moved), 15.0, ASOF, closes_gbp=closes)
    assert b.total_pnl == pytest.approx(a.total_pnl)
    assert b.value == pytest.approx(a.value)
    assert b.xirr == pytest.approx(a.xirr)
    assert b.avg_value == pytest.approx(a.avg_value)
    assert b.peak_value == pytest.approx(a.peak_value)


def test_period_leaves_out_a_stretch_with_nothing_held():
    """Sold out, then bought back months later (the UBS CMCI case): the
    months in between had no money in them, so Period is the XIRR over the
    days actually held, close to P&L / average value - not the rate
    compounded over the whole calendar span."""
    closes = pd.Series(
        [100.0, 95.0, 95.0, 90.0],
        index=pd.to_datetime(["2026-05-07", "2026-06-15",
                              "2026-10-20", "2026-12-18"]))
    t = ledger([("2026-05-07", 100, -10000.0),     # 100 at 100
                ("2026-06-15", -100, 9500.0),      # out at 95
                ("2026-10-20", 100, -9500.0)])     # back in at 95
    p = compute_position(t, latest_price=90.0, asof=ASOF, closes_gbp=closes)
    held = held_days(p.days_deployed, True)
    assert held == ((pd.Timestamp("2026-06-15") - pd.Timestamp("2026-05-07")).days
                    + (ASOF - pd.Timestamp("2026-10-20")).days)
    assert p.period_return == pytest.approx((1 + p.xirr) ** (held / 365) - 1)
    span = (ASOF - pd.Timestamp("2026-05-07")).days
    assert p.period_return > (1 + p.xirr) ** (span / 365) - 1   # smaller loss
    assert p.period_return == pytest.approx(p.total_pnl / p.avg_value, abs=0.01)


def test_closed_position_ends_at_its_last_trade():
    t = ledger([("2025-01-01", 10, -100.0), ("2026-01-01", -10, 150.0)])
    p = compute_position(t, latest_price=None, asof=ASOF)
    assert p.status == "closed" and p.value == 0.0
    assert p.end_date == pd.Timestamp("2026-01-01")
    assert p.xirr == pytest.approx(0.5, abs=1e-6)
    assert p.period_return == pytest.approx(0.5, abs=1e-6)


def test_unpriced_open_position_has_no_rate():
    t = ledger([("2026-01-01", 10, -100.0)])
    p = compute_position(t, latest_price=None, asof=ASOF)
    assert p.status == "unpriced" and p.xirr is None and p.period_return is None


# --- basket -------------------------------------------------------------------

def test_basket_pools_flows_and_does_not_average_rates():
    big = compute_position(ledger([("2025-12-18", 100, -10000.0)]), 110.0, ASOF)
    small = compute_position(ledger([("2025-12-18", 1, -100.0)]), 300.0, ASOF)
    b = aggregate([big, small])
    assert big.xirr == pytest.approx(0.10, abs=1e-6)
    assert small.xirr == pytest.approx(2.00, abs=1e-6)
    # Money-weighted: (11,000 + 300) / 10,100 - 1 over one year.
    assert b.xirr == pytest.approx(11300 / 10100 - 1, abs=1e-6)
    assert b.value == pytest.approx(11300.0)
    assert b.total_pnl == pytest.approx(1200.0)
