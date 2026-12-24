"""
Key figures, ratios, valuation and comparison. Real figures of the Q3 2026
reports, and made-up ones for what can go wrong over time. Nothing goes to
the internet.

    python -m pytest tests/test_company_figures.py -q
"""
import gzip
from datetime import date
from pathlib import Path

import pytest

from core import company_figures as cf
from core import company_ratios as ratios
from core.repo import companies as repo
from core.repo import company_units as urepo
from core.unit_history import REVENUE
from tests.test_companies import book, YAHOO  # noqa: F401
from tests.test_company_units import UnitSec

REAL = Path(__file__).parent / "fixtures" / "company_figures"
NOW, BEFORE, TODAY = "2026-09-30", "2025-09-30", date(2026, 12, 24)


def _real(company):
    if company in cf.PAGES:
        page = gzip.decompress((REAL / f"{company}.html.gz").read_bytes())
        return cf.PAGES[company](page.decode())
    xml = gzip.decompress((REAL / f"{company}.xml.gz").read_bytes())
    return cf.read_tagged(xml, 6 if company == "microsoft" else 12)


def _get(reading, name, months=3, period=NOW):
    return next((r["value"] for r in reading["rows"] if r["unit"] == name
                 and (r["period_end"], r["months"]) == (period, months)), None)


def _of(rows, filed="2026-10-30", reading=1):
    return [{**r, "filed": filed, "reading": reading} for r in rows]


# --- the real reports ----------------------------------------------------------

@pytest.mark.parametrize("company,want", [
    # revenue, operating profit, net income, EPS, shares (quarter);
    # cash, debt, minority, equity (at its end)
    ("microsoft", (92279, 45915, 36629, 4.92, 7446,
                   64509, 35481, 0, 470509)),
    ("alphabet", (127577, 40576, 26468, 2.12, 12368,
                  265098, 126118, 0, 677549)),
    ("sp-global", (3678, 1956, 1240, 4.25, 291.6, 2441, 13062, 5468, 19710)),
    ("netflix", (12874, 4459, 3664, 0.87, 4195, 8223, 15133, 0, 29286)),
    ("newmont", (6363, 3241, 2475, 2.35, 1051, 8827, 5087, 175, 35675)),
    ("freeport", (7546, 2353, 1174, 0.81, 1442, 4335, 9398, 12632, 20981)),
    ("shell", (92848, 19153, 12057, 2.13, 5651.3,
               36425, 76075, 1078, 198435)),
    ("astrazeneca", (16209, 4387, 3117, 2.00, 1560, 8166, 31414, 86, 51728)),
    ("tsmc", (1494243, 876445, 763064, 29.43, 25928,
              4016959, 1031579, 45326, 6997901)),
])
def test_real_reports(company, want):
    got = _real(company)
    assert got["problems"] == []
    names = ("revenue", "op_profit", "net_income", "eps", "shares")
    assert [_get(got, n) for n in names] == \
        [pytest.approx(w, abs=0.6 if w > 100 else 0.001) for w in want[:5]]
    names = ("cash", "debt", "minority", "equity")
    assert [_get(got, n, 0) for n in names] == \
        [pytest.approx(w, abs=0.6) for w in want[5:]]


@pytest.mark.parametrize("company,cash,capex,da,dividends,buybacks", [
    ("microsoft", 58000, 39367, 11744, 6757, 4379),            # one quarter
    ("alphabet", 127149, 131953, 21955 + 920, 8167, 0),        # nine months
    ("sp-global", 3661, 93, 86 + 598, 856, 4100),
    ("freeport", 5524, 827 + 477 + 1435 + 69 + 428, 1557, 650, 305),
    ("shell", 48538, 15366, 18336, 6416, 9366),
    ("astrazeneca", 10890, 1986, 4900, 4955, None),
    ("tsmc", 2402117, 1289971, 577300 + 6892, 440853, None),
])
def test_real_cash_flows(company, cash, capex, da, dividends, buybacks):
    got, months = _real(company), 3 if company == "microsoft" else 9
    values = [_get(got, n, months) for n in
              ("op_cash", "capex", "da", "dividends", "buybacks")]
    assert values == [w if w is None else pytest.approx(w, abs=0.6)
                      for w in (cash, capex, da, dividends, buybacks)]


def test_a_report_without_the_essentials_is_flagged():
    got = cf.read_tagged(b"<xbrl/>", 12)
    assert got["rows"] == [] and got["problems"]
    for read in cf.PAGES.values():
        assert read("<html><table><tr><td>x</td></tr></table></html>")[
            "problems"] == ["no statements recognised in this document"]
    page = gzip.decompress((REAL / "shell.html.gz").read_bytes()).decode()
    got = cf.shell(page.replace("Cash flow from operating activities", "?"))
    assert got["problems"] == ["not found: operating cash flow"]


# --- over time -------------------------------------------------------------------

def _year(start_year, quarter, **changed):
    """A full, simple set of figures for one quarter."""
    base = dict(revenue=100, op_profit=40, pretax=40, tax=10, net_income=30,
                eps=3.0, op_cash=35, capex=5, da=10, interest=2, dividends=4,
                buybacks=6, shares=10, cash=20, debt=80, minority=0,
                equity=140)
    base.update(changed)
    end = f"{start_year}-{('03-31', '06-30', '09-30', '12-31')[quarter - 1]}"
    return [cf.row(n, end, 3, v) for n, v in base.items()]


def _two_years(**last):
    rows = []
    for y in (2025, 2026):
        for q in (1, 2, 3, 4):
            rows += _of(_year(y, q, **(last if (y, q) == (2026, 4) else {})),
                        f"{y}-{q * 3:02d}-31", y * 10 + q)
    return rows


def test_ratios_by_hand():
    f = ratios.Figures(_two_years())
    end = "2026-12-31"
    col = f.column(end, True)
    assert (col["revenue"], col["margin"], col["free_cash"]) == (400, .4, 120)
    assert col["net_debt"] == 60 and col["leverage"] == 60 / 200
    assert col["cover"] == 20
    # 160 after 25% tax over 140 + 80 - 20
    assert col["roic"] == pytest.approx(120 / 200)
    v = f.valuation(end, price=60)
    assert v["market"] == 600 and v["pe"] == 5 and not v["odd"]
    assert v["ev_profit"] == pytest.approx((600 + 60) / 160)
    assert v["fcf_yield"] == .2 and v["payout_yield"] == pytest.approx(40/600)
    assert f.valuation(end, None)["pe"] is None
    # gains outside operations: 100 extra before tax in the last quarter
    odd = ratios.Figures(_two_years(pretax=140, net_income=105, eps=10.5))
    assert odd.valuation(end, 60)["odd"]
    # a loss has no P/E, and negative capital no return
    loss = ratios.Figures(_two_years(eps=-30, equity=-500))
    assert loss.valuation(end, 60)["pe"] is None and loss.roic(end) is None


def test_quarters_from_year_to_date():
    rows = _of([cf.row("revenue", "2026-03-31", 3, 10),
                cf.row("op_cash", "2026-03-31", 3, 10)], "2026-04-20", 1)
    rows += _of([cf.row("revenue", "2026-06-30", 3, 12),
                 cf.row("op_cash", "2026-06-30", 6, 25)], "2026-07-20", 2)
    rows += _of([cf.row("revenue", NOW, 3, 13),
                 cf.row("op_cash", NOW, 9, 45)], "2026-10-20", 3)
    f = ratios.Figures(rows)
    assert [f.value("op_cash", p) for p in f.periods()] == [20, 15, 10]
    assert f.cell("op_cash", NOW).status == "calculated"


def test_a_separated_business_does_not_end_up_in_a_quarter():
    """S&P Global: the 2025 year includes Mobility, last year's nine months
    in the newest report do not."""
    rows = _of([cf.row("revenue", BEFORE, 9, 1100),
                cf.row("revenue", BEFORE, 3, 380)], "2025-10-30", 1)
    rows += _of([cf.row("revenue", "2025-12-31", 12, 1500)], "2026-02-10", 2)
    rows += _of([cf.row("revenue", "2026-03-31", 3, 420)], "2026-04-28", 3)
    rows += _of([cf.row("revenue", "2026-06-30", 3, 430)], "2026-07-28", 4)
    rows += _of([cf.row("revenue", BEFORE, 9, 1000),
                 cf.row("revenue", BEFORE, 3, 340),
                 cf.row("revenue", NOW, 9, 1110),
                 cf.row("revenue", NOW, 3, 370)], "2026-10-28", 5)
    f = ratios.Figures(rows)
    assert f.value("revenue", "2025-12-31") == 400       # not 1500 - 1000
    # the year to date as restated, not the sum of the quarters
    assert f.year("revenue", NOW) == 1110 + 400
    typed = [{**r, "typed": True} for r in _of(
        [cf.row("revenue", "2026-06-30", 3, 999)], "2026-12-24", 6)]
    assert ratios.Figures(rows + typed).year("revenue", NOW) == \
        370 + 999 + 420 + 400


def test_share_split():
    """Netflix: ten for one between two reports."""
    def quarter(end, eps, shares):
        return [cf.row("eps", end, 3, eps), cf.row("shares", end, 3, shares),
                cf.row("revenue", end, 3, 100)]
    rows = _of(quarter("2024-09-30", 5.40, 438), "2024-10-18", 1)
    rows += _of(quarter("2025-06-30", 7.19, 434), "2025-07-18", 2)
    rows += _of(quarter(BEFORE, 5.87, 434), "2025-10-22", 3)
    rows += _of(quarter(NOW, 0.87, 4195) + quarter(BEFORE, 0.587, 4340),
                "2026-10-16", 4)
    rows += _of(quarter("2026-06-30", 0.80, 4240)
                + quarter("2025-06-30", 0.719, 4340), "2026-07-17", 5)
    f = ratios.Figures(rows)
    assert f.value("eps", "2024-09-30") == pytest.approx(0.54)
    assert f.value("shares", "2024-09-30") == 4380
    assert f.value("eps", BEFORE) == 0.587 and f.value("eps", NOW) == 0.87
    assert ratios.adjust_splits(_two_years()) == _two_years()


# --- forecasts and the US receipt ---------------------------------------------------

def test_forward_pe_and_peg():
    f = ratios.Figures(_two_years())           # figures to 31 Dec 2026
    e = {"eps_now": 14, "eps_next": 16.8, "currency": "USD"}
    got = f.forward("2026-12-31", 168, e, today=date(2026, 12, 31))
    assert got["pe"] == 12 and got["growth"] == pytest.approx(.2)
    assert got["peg"] == pytest.approx(.6)
    # half way through the year: half of each
    got = f.forward("2026-12-31", 154, e, today=date(2027, 7, 2))
    assert got["pe"] == pytest.approx(154 / 15.4, rel=.01)
    assert f.forward("2026-12-31", 168, None)["problem"]
    # a forecast on another footing is refused, not shown
    got = f.forward("2026-12-31", 168, {**e, "eps_now": 1400,
                                        "eps_next": 1700})
    assert got["pe"] is None and "does not fit" in got["problem"]
    falling = f.forward("2026-12-31", 168, {**e, "eps_next": 13})
    assert falling["pe"] and falling["peg"] is None


@pytest.mark.parametrize("eps,currency", [
    ((17.0, 21.0), "USD"),                     # per receipt, dollars
    ((3.4, 4.2), "USD"),                       # per ordinary share, dollars
    ((112.4, 138.9), "TWD"),                   # per ordinary share, NT$
    ((562.1, 694.3), "TWD")])                  # per receipt, NT$
def test_tsmc_forecast_on_any_footing(eps, currency):
    fx = 33.06
    rows = [cf.row(n, p, 3, v) for p in (NOW, "2026-06-30", "2026-03-31",
                                         "2025-12-31")
            for n, v in (("revenue", 1400000), ("op_profit", 800000),
                         ("eps", 27.0), ("shares", 25928))]
    f = ratios.Figures(_of(rows))
    got = f.forward(NOW, 345.01, {"eps_now": eps[0], "eps_next": eps[1],
                                  "currency": currency}, 5, fx, today=TODAY)
    assert got["pe"] == pytest.approx(345.01 / 21, rel=.02)
    v = f.valuation(NOW, 345.01, 5, fx)
    assert v["pe"] == pytest.approx(345.01 * fx / 5 / 108)
    assert ratios.premium(345.01, 2065, fx, 5) == pytest.approx(.1047, abs=.001)


# --- the check, confirming, the pages -------------------------------------------------

class FigureSec(UnitSec):
    def get(self, url):
        folder, name = url.rsplit("/", 2)[-2:]
        if folder == "m1" and name.endswith("_htm.xml") and self.key:
            return gzip.decompress((REAL / "microsoft.xml.gz").read_bytes())
        return super().get(url)
    key = False


@pytest.fixture
def checked(book, monkeypatch):                       # noqa: F811
    from core import earnings_dates, estimates
    from importers import company_check, company_figures
    monkeypatch.setattr(earnings_dates, "fetch",
                        lambda symbol, today=None: YAHOO[symbol])
    asked = []

    def forecast(company, symbol):
        asked.append((company, symbol))
        return ({"eps_now": 19.5, "eps_next": 23.0, "analysts": 40,
                 "currency": "USD"}, []) if len(asked) == 1 else \
            ({}, ["Yahoo forecasts: down"])
    monkeypatch.setattr(estimates, "fetch", forecast)
    sec, lines = FigureSec(), []
    real = company_figures.read_new

    def figures_only(*args):
        sec.key = True
        try:
            return real(*args)
        finally:
            sec.key = False
    monkeypatch.setattr(company_figures, "read_new", figures_only)

    def run():
        return company_check.run(["microsoft"], say=lines.append, sec=sec,
                                 today=TODAY)
    run.sec, run.lines, run.asked = sec, lines, asked
    return run


def test_check_reads_figures_and_forecasts(checked):
    got = checked()
    assert "key figures from 3 reports to confirm" in got["message"]
    waiting = urepo.readings("microsoft", "waiting", urepo.FIGURES)
    assert [r["title"] for r in waiting] == ["10-Q FY27 Q1", "10-K FY26 Q4",
                                             "10-Q FY26 Q1"]
    assert waiting[0]["problems"] == []
    assert not [r for r in urepo.readings("microsoft", "waiting")
                if r["source"] == "figures"]           # kept apart from units
    assert urepo.estimates()["microsoft"]["eps_next"] == 23.0
    checked()                                          # Yahoo is down now
    assert urepo.estimates()["microsoft"]["eps_next"] == 23.0
    assert any("not refreshed" in ln for ln in checked.lines)
    assert "Yahoo forecasts" not in (repo.company("microsoft")["last_result"]
                                     or "")
    assert len(urepo.readings("microsoft", "waiting", urepo.FIGURES)) == 3


def test_revenue_must_match_the_confirmed_units(book):          # noqa: F811
    from importers import company_figures as reader
    c = repo.company("microsoft")
    rows = [{"grp": "segment", "structure": "A + B", "unit": u,
             "measure": REVENUE, "period_end": NOW, "months": 3, "value": v}
            for u, v in (("A", 50), ("B", 40), ("Group", 90))]
    urepo.add_reading("microsoft", "filing", "x", NOW, "2026-10-28", rows,
                      state="saved")
    got = reader._agrees(c, NOW, _real("microsoft"))
    assert got == ["revenue is 92,279 here and 90 in the business units"]
    assert reader._agrees(c, BEFORE, _real("microsoft")) == []


def _save_all():
    for c in repo.companies():
        got = _real(c["id"])
        urepo.add_reading(c["id"], "figures", "Q3 2026", NOW, "2026-10-30",
                          got["rows"], ref="x", structure=got["structure"],
                          state="saved")


def test_pages_and_typing(book):                                # noqa: F811
    from core import theme
    from pages import companies_compare as compare
    from pages import companies_figures as page
    from pages import companies_overview as overview
    assert page.render("microsoft") is not None
    _save_all()
    c = repo.company("alphabet")
    f = page.prices.figures(c)
    text = str(page.figure_table(c, f, False, "$"))
    assert "$127.6bn" in text and "$2.12" in text and "12,368m" in text
    assert "Four quarters" in str(page.figure_table(c, f, True, "$"))
    assert page._page("alphabet", "quarter", 0)[1] == {}
    assert len(page.charts(c, f, False, "$")) == 3
    # typing: a balance is stored as one, a slip is refused
    columns, rows = page._grid(f.book, None, c, "2026-12-31")
    assert columns[1]["name"] == "Q4 2026"
    edited = [dict(r) for r in rows]
    at = {r["id"]: r for r in edited}
    at["cash"][NOW], at["eps"][NOW] = 200000, "2.5"
    typed = page._changes(rows, edited, None)
    assert [(t["unit"], t["months"], t["value"]) for t in typed] == [
        ("eps", 3, 2.5), ("cash", 0, 200000.0)]
    assert page._slip(rows, typed, c) is None
    typed[1]["value"] = 26509800000.0
    assert "Nothing was saved" in page._slip(rows, typed, c)
    typed[1]["value"] = 200000.0
    urepo.save_typed("alphabet", typed, urepo.FIGURES)
    assert page.prices.figures(c).value("cash", NOW) == 200000
    assert urepo.values("alphabet") == []              # units untouched
    rows = compare.company_rows(TODAY)
    assert len(rows) == 9 and compare.render() is not None
    assert compare.company_table() is not None
    urepo.add_reading("alphabet", "figures", "10-K", NOW, "2026-10-30", [],
                      ref="y")
    button = overview._with_figures(overview.cui.chip("Up to date", theme.INK),
                                    c, {urepo.FIGURES: 1})
    assert "Key figures to confirm" in str(button)


def test_groups(book):                                          # noqa: F811
    from core import company_tables as ct
    from importers import company_units as reader
    from pages import companies_compare as compare
    from tests.test_company_tables import _page as table_page
    from tests.test_company_units import _read
    assert list(urepo.groups()) == ["Cloud", "AI demand"]
    size = compare._group("Cloud", 0)
    assert "Save the business units" in str(size[0])
    for h in reader.histories():
        s, rows = reader.history_rows(h)
        urepo.add_reading(h["company"], "history", "h", max(h["quarters"]),
                          h["filed"], rows, structure=s, state="saved")
    for cid in ("microsoft", "alphabet"):
        urepo.add_reading(cid, "filing", "f", NOW, "2026-10-28",
                          _read(cid)["rows"], state="saved")
    urepo.add_reading("tsmc", "filing", "f", NOW, "2026-11-13",
                      [*ct.tsmc(table_page("tsmc"))["rows"],
                       ct.usd_row(NOW, 46720.0)], state="saved")
    body, size, grown = compare._group("AI demand", 0)
    assert [t.name for t in size.data] == [
        "Azure (Microsoft)", "Google Cloud (Alphabet)",
        "High Performance Computing (TSMC)"]
    assert list(size.data[0].x)[-1] == "Q3 2026"       # calendar quarters
    assert [t.y[-1] for t in size.data] == [
        pytest.approx(33.165), pytest.approx(30.709),
        pytest.approx(31.703, abs=.001)]
    options = {o["value"] for o in compare.unit_options()}
    assert "microsoft|Azure" in options and "tsmc|3 nm" in options
    urepo.save_group("Mine", [("tsmc", "3 nm"), ("tsmc", "Gone")])
    body, size, _g = compare._group("Mine", 0)
    assert "Not found in the saved figures: Gone (TSMC)" in str(body)
    urepo.delete_group("Cloud")
    urepo.ensure_tables()
    assert list(urepo.groups()) == ["AI demand", "Mine"]


def test_small_things_on_the_screen():
    from pages.companies_figures import percent, times
    from pages.companies_units import quarter_axis
    assert percent(-0.0002) == "0.0%" and times(-0.04) == "0.0"
    assert percent(-0.031) == "-3.1%" and times(None) == "—"
    quarters = [f"Q{i}" for i in range(1, 13)]
    assert quarter_axis(quarters)["tickvals"] == quarters
    few = quarter_axis(quarters, 6)["tickvals"]
    assert len(few) == 6 and few[-1] == "Q12"
    assert quarter_axis([])["tickvals"] == []


def test_yahoo_answer_as_the_library_gives_it(book, monkeypatch):  # noqa: F811
    import importlib
    import types
    import yfinance as yf
    from yfinance.scrapers.analysis import Analysis
    from core import estimates
    estimates = importlib.reload(estimates)            # undo the mock
    trend = [{"period": p, "earningsEstimate": {
        "avg": {"raw": a, "fmt": str(a)}, "numberOfAnalysts": {"raw": 35},
        "low": {}, "earningsCurrency": "TWD"}}
        for p, a in (("0q", 29.9), ("+1q", 31.0), ("0y", 112.4),
                     ("+1y", 138.9))]
    broken = []

    class Ticker:
        def __init__(self, symbol):
            self.symbol = symbol

        @property
        def earnings_estimate(self):
            if broken:
                raise OSError("down")
            table = Analysis.__new__(Analysis)
            table._earnings_trend = trend
            return table._get_periodic_df("earningsEstimate",
                                          "earningsCurrency")

        @property
        def fast_info(self):
            return types.SimpleNamespace(
                last_price={"TWD=X": 33.06, "2330.TW": 2065.0}[self.symbol])
    monkeypatch.setattr(yf, "Ticker", Ticker)
    got, problems = estimates.fetch("tsmc", "TSM")
    assert problems == [] and got == {
        "eps_now": 112.4, "eps_next": 138.9, "analysts": 35,
        "currency": "TWD", "fx": 33.06, "local_price": 2065.0}
    urepo.save_estimate("tsmc", got)
    # forecasts fail, the exchange rate does not: the old forecasts stay
    broken.append(1)
    urepo.db.execute("UPDATE co_estimate SET taken_on = '2026-12-01', "
                     "fx = 30.0")
    from importers import company_check
    assert company_check.forecasts(repo.company("tsmc"), print) == [
        "Yahoo forecasts: down"]
    kept = urepo.estimates()["tsmc"]
    assert (kept["eps_next"], kept["currency"], kept["taken_on"]) == \
        (138.9, "TWD", "2026-12-01")
    assert kept["fx"] == 33.06 and kept["local_price"] == 2065.0
