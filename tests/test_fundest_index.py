"""
Tests for the Day estimate's index method (core.fundest): a fund priced from
live country indices, its holdings only explaining the day.

    python -m pytest tests/test_fundest_index.py -q
"""
import pandas as pd
import pytest

from core import fundest as fe

DAYS = ["2026-12-15", "2026-12-16", "2026-12-17"]


def _long(series: dict) -> pd.DataFrame:
    rows = [{"fund_id": f, "date": d, "close": c}
            for f, s in series.items() for d, c in s.items()]
    return pd.DataFrame(rows)


CLOSES = _long({
    "YF:^KS11": dict(zip(DAYS, [3000, 3000, 3060])),      # KRW, +2%
    "YF:^AXJO": dict(zip(DAYS, [8000, 8000, 7920])),      # AUD, -1%
    "YF:GBPKRW=X": dict(zip(DAYS, [1900, 1900, 1900])),   # flat
    "YF:GBPAUD=X": dict(zip(DAYS, [2.0, 2.0, 2.02])),     # pound +1%
    "YF:005930.KS": dict(zip(DAYS, [100, 100, 105])),     # Samsung +5%
})
CUR = {"YF:^KS11": "KRW", "YF:^AXJO": "AUD", "YF:005930.KS": "KRW"}
KNOWN = set(CUR)


def _slices(rows):
    return pd.DataFrame(rows, columns=["label", "fund_id", "weight"])


def test_index_estimate_weights_fx_and_cash():
    sl = _slices([("Korea", "YF:^KS11", 60.0), ("Australia", "YF:^AXJO",
                                                 38.0), ("Cash", "CASH", 2.0)])
    s, d = fe.index_estimate(sl, CLOSES, CUR, KNOWN, DAYS[-1])
    au = 0.99 / 1.01 - 1
    assert s["method"] == "index"
    assert s["local"] == pytest.approx((60 * 0.02 + 38 * -0.01) / 100)
    assert s["gbp"] == pytest.approx((60 * 0.02 + 38 * au) / 100)
    assert s["headline"] == s["gbp"]
    assert s["index_weight"] == pytest.approx(100.0)
    # Contributions, cash included, add up to the estimate.
    assert d["contribution"].sum() == pytest.approx(s["gbp"])
    assert d.set_index("name").at["Cash", "status"] == fe.STATUS_CASH


def test_missing_slice_is_left_out_and_others_share_its_weight():
    sl = _slices([("Korea", "YF:^KS11", 50.0), ("Nowhere", "YF:^NOPE", 50.0)])
    s, d = fe.index_estimate(sl, CLOSES, CUR, KNOWN, DAYS[-1])
    assert s["gbp"] == pytest.approx(0.02)
    assert d.set_index("name").at["Nowhere", "status"] == fe.STATUS_MISSING


def test_slices_below_100_are_scaled_up():
    sl = _slices([("Korea", "YF:^KS11", 45.0), ("Australia", "YF:^AXJO",
                                                 45.0)])
    s, _ = fe.index_estimate(sl, CLOSES, CUR, KNOWN, DAYS[-1])
    au = 0.99 / 1.01 - 1
    assert s["gbp"] == pytest.approx((0.02 + au) / 2)


def test_explain_rest_makes_holdings_add_up_to_index():
    sl = _slices([("Korea", "YF:^KS11", 100.0)])
    s, _ = fe.index_estimate(sl, CLOSES, CUR, KNOWN, DAYS[-1])
    hold = pd.DataFrame({"name": ["Samsung", "Unmapped"],
                         "fund_id": ["YF:005930.KS", None],
                         "weight_pct": [20.0, 5.0]})
    _, hd = fe.estimate(hold, CLOSES, CUR, KNOWN, DAYS[-1])
    d = fe.explain(hd, s["headline"])
    assert d["contribution"].sum() == pytest.approx(s["headline"])
    rest = d.set_index("status").loc[fe.STATUS_REST]
    assert rest["weight_pct"] == pytest.approx(80.0)    # unmapped is in it
    # Samsung +5% on 20% = 1pp; index +2% -> rest 1pp over 80% = 1.25%.
    assert rest["contribution"] == pytest.approx(0.01)
    assert rest["gbp"] == pytest.approx(0.0125)


def test_index_backtest_and_alignment():
    sl = _slices([("Korea", "YF:^KS11", 98.0), ("Cash", "CASH", 2.0)])
    actual = pd.Series([0.0195], index=[pd.Timestamp(DAYS[-1])])
    bt = fe.index_backtest(sl, CLOSES, CUR, KNOWN, actual)
    last = bt.iloc[-1]
    assert last["est"] == pytest.approx(0.98 * 0.02)
    assert last["same"] == pytest.approx(0.0195)
    # The holdings-only backtest still runs through the same alignment.
    hold = pd.DataFrame({"name": ["S"], "fund_id": ["YF:005930.KS"],
                         "weight_pct": [20.0]})
    hb = fe.backtest(hold, CLOSES, CUR, KNOWN, actual)
    assert hb.iloc[-1]["est"] == pytest.approx(0.05)
