"""
Companies: stakes in other companies - reading, valuing, confirming.

The files in fixtures/company_stakes hold the parts read of the reports for
Q3 2026, and nine lines of Alphabet's list of shares at 30 Sep 2026 (the
values of SpaceX and Planet Labs rounded).
"""

import gzip
from datetime import date
from pathlib import Path

import pytest

from core import company_stakes as stakes
from core import estimates
from core.repo import companies as repo
from core.repo import company_units as urepo
from importers import company_check, company_stakes
from tests.test_companies import book  # noqa: F401

HERE = Path(__file__).parent / "fixtures" / "company_stakes"
NOW, BEFORE = "2026-09-30", "2026-06-30"
ANT = stakes.PROSPECTUSES[0]


def _file(name: str) -> bytes:
    return gzip.decompress((HERE / name).read_bytes())


def _as(got: dict) -> dict:
    return {(r["unit"], r["measure"]): r["value"] for r in got["rows"]}


def _stored(rows: list, filed: str = "2026-11-06", n: int = 1) -> list:
    return [{**r, "filed": filed, "reading": n} for r in rows]


def _prices(**symbols) -> dict:
    return {s: {"price": p, "taken_on": "2026-12-24"}
            for s, p in symbols.items()}


def _alphabet() -> list:
    return _stored(stakes.read_list(_file("list.xml.gz"), NOW)["rows"]) \
        + _stored(stakes.read_tagged(_file("alphabet.xml.gz"),
                                     "alphabet")["rows"], "2026-10-28", 2)


# --- reading --------------------------------------------------------------

def test_list_adds_up_lines_of_one_company():
    got = _as(stakes.read_list(_file("list.xml.gz"), NOW))
    assert got["Freshworks", "shares"] == pytest.approx(14.336643)
    assert got["Freshworks", "market"] == pytest.approx(183.365664)
    assert got["SpaceX", "shares"] == pytest.approx(555.04356)
    assert ("Beam Therapeutics", "market") in got


def test_list_leaves_out_options_and_bonds():
    line = ("<infoTable><nameOfIssuer>X</nameOfIssuer><value>5</value>"
            "<sshPrnamt>5</sshPrnamt><sshPrnamtType>{}</sshPrnamtType>{}"
            "</infoTable>")
    xml = "<t>" + line.format("PRN", "") + line.format(
        "SH", "<putCall>Put</putCall>") + "</t>"
    got = stakes.read_list(xml.encode(), NOW)
    assert got["rows"] == [] and got["problems"]


def test_tagged_reports():
    def read(cid):
        got = stakes.read_tagged(_file(f"{cid}.xml.gz"), cid)
        assert {r["period_end"] for r in got["rows"]} == {NOW}
        return _as(got)
    assert read("alphabet") == {
        ("SpaceX", "book"): 75200, (stakes.PRIVATE, "book"): 128169,
        ("Equity method and other", "book"): 7061}
    assert read("microsoft") == {
        ("OpenAI", "owned"): 0.24, (stakes.PRIVATE, "book"): 12400,
        ("Equity method stakes, with OpenAI", "book"): 12400}
    # not Nevada Gold Mines, which is Newmont's own business
    assert read("newmont") == {
        ("Lundin Gold", "owned"): 0.32, ("Lundin Gold", "book"): 572,
        ("Lundin Gold", "market"): 4726}
    assert read("sp-global") == {("Affiliates, not named", "book"): 624}


def test_tsmc_associates():
    got = stakes.tsmc(_file("tsmc.html.gz").decode())
    assert {r["period_end"] for r in got["rows"]} == {NOW}
    assert _as(got) == {
        ("SSMC", "book"): 12016.805, ("SSMC", "owned"): 0.39,
        ("Xintec", "book"): 4781.22, ("Xintec", "owned"): 0.41,
        ("GUC", "book"): 1806.303, ("GUC", "owned"): 0.35,
        ("Xintec", "market"): 50577.634, ("GUC", "market"): 375370.386}
    assert stakes.tsmc("<html></html>")["rows"] == []


# --- valuing --------------------------------------------------------------

def test_values_and_private_companies_counted_once():
    rows = _alphabet()
    held = {h["name"]: h for h in stakes.holdings(rows, _prices(SPCX=160.0))}
    assert held["SpaceX"]["value"] == pytest.approx(555.04356 * 160)
    assert held["SpaceX"]["basis"] == "price"
    assert held["SpaceX"]["day"] == "2026-12-24"
    assert held["CME Group"]["basis"] == "report"
    assert held[stakes.PRIVATE]["counted"]               # no Anthropic yet

    rows += _stored(stakes.from_prospectus(ANT), ANT["day"], 3)
    held = {h["name"]: h for h in stakes.holdings(rows, {})}
    assert not held["Anthropic"]["counted"]              # no price: unknown
    assert held[stakes.PRIVATE]["counted"]
    got = stakes.holdings(rows, _prices(ANT=150.0))
    held = {h["name"]: h for h in got}
    assert held["Anthropic"]["value"] == pytest.approx(1774.959745 * 150)
    assert held["Anthropic"]["owned"] == 0.134
    assert not held[stakes.PRIVATE]["counted"]
    assert stakes.total(got) == pytest.approx(sum(
        h["value"] for n, h in held.items() if n != stakes.PRIVATE))


def test_prospectus_gives_way_to_the_list():
    rows = _alphabet() + _stored(stakes.from_prospectus(ANT), ANT["day"], 3)
    rows += _stored([stakes.row(stakes.LIST, "Anthropic", "shares",
                                "2026-12-31", 1700.0),
                     stakes.row(stakes.LIST, "Anthropic", "market",
                                "2026-12-31", 263500.0)], "2027-02-10", 4)
    held = [h for h in stakes.holdings(rows, _prices(ANT=150.0))
            if h["name"] == "Anthropic"]
    assert [h["shares"] for h in held] == [1700.0] and held[0]["new"]


def test_change_since_the_list_before():
    rows = _alphabet() + _stored([
        stakes.row(stakes.LIST, "SpaceX", "shares", BEFORE, 551.1895),
        stakes.row(stakes.LIST, "Arm", "shares", BEFORE, 1.960784)],
        "2026-08-10", 4)
    held = {h["name"]: h for h in stakes.holdings(rows, {})}
    assert held["SpaceX"]["change"] == pytest.approx(0.00699, abs=1e-4)
    assert held["Arm"]["change"] == pytest.approx(0)
    assert held["CME Group"]["new"] and not held["SpaceX"]["new"]


def test_a_price_that_cannot_be_right_is_not_used():
    held = {h["name"]: h for h in stakes.holdings(
        _alphabet(), _prices(SPCX=5.0))}
    assert held["SpaceX"]["basis"] == "report"


def test_shares_already_counted_as_cash():
    rows = _alphabet()
    listed = sum(r["value"] for r in rows if r["measure"] == "market"
                 and r["unit"] != "SpaceX")
    # SpaceX at its value in the books, the others at market value
    assert stakes.in_cash(rows, NOW) == pytest.approx(75200 + listed)
    assert stakes.in_cash(rows, "2026-12-31") == stakes.in_cash(rows, NOW)
    assert stakes.in_cash(rows, BEFORE) == 0


# --- Check for new, the page ----------------------------------------------

class Sec:
    def __init__(self):
        self.asked, self.broken = [], False

    def json(self, url):
        return {"directory": {"item": [
            {"name": "primary_doc.xml", "size": "1"},
            {"name": "information_table.xml", "size": "9"}]}}

    def get(self, url):
        self.asked.append(url)
        if self.broken:
            raise OSError("no connection")
        return _file("list.xml.gz" if "table" in url else "alphabet.xml.gz")


FOUND = [{"form": "13F-HR", "reportDate": NOW, "filingDate": "2026-11-06",
          "accessionNumber": "1-26-86", "primaryDocument": "x.xml"},
         {"form": "10-Q", "reportDate": NOW, "filingDate": "2026-10-28",
          "accessionNumber": "1-26-80", "primaryDocument": "goog.htm"}]


@pytest.fixture
def read(book, monkeypatch):  # noqa: F811
    from core import edgar
    repo.ensure_tables()
    monkeypatch.setattr(edgar, "data_file", lambda *a: "goog_htm.xml")
    sec = Sec()

    def go():
        return company_stakes.read_new(
            sec, repo.company("alphabet"), 1652044, FOUND, {},
            lambda t: None, date(2026, 12, 24))
    go.sec = sec
    return go


def test_read_once_and_kept_apart(read):
    assert read() == (3, [])
    asked = len(read.sec.asked)
    assert read() == (0, []) and len(read.sec.asked) == asked
    assert urepo.waiting_counts(urepo.STAKES) == {"alphabet": 3}
    assert urepo.waiting_counts() == {}
    assert urepo.waiting_counts(urepo.FIGURES) == {}
    ids = [r["id"] for r in urepo.readings("alphabet", "waiting",
                                           urepo.STAKES)]
    assert urepo.values("alphabet", ids) == []
    assert urepo.values("alphabet", ids, urepo.FIGURES) == []
    assert urepo.values("alphabet", ids, urepo.STAKES)


def test_no_connection_is_tried_again(read):
    read.sec.broken = True
    added, problems = read()
    assert added == 1 and len(problems) == 2             # the prospectus
    read.sec.broken = False
    assert read() == (2, [])


def test_prices_kept_when_yahoo_fails(read, monkeypatch):
    read()
    said = []
    monkeypatch.setattr(estimates, "last_prices",
                        lambda s: ({"ANT": 150.0, "SPCX": 160.0}, []))
    company_check.stake_prices(said.append)
    monkeypatch.setattr(estimates, "last_prices",
                        lambda s: ({}, [f"{x}: down" for x in s]))
    company_check.stake_prices(said.append)
    assert urepo.stake_prices()["ANT"]["price"] == 150.0
    assert any("not refreshed" in t for t in said)


def test_last_prices(monkeypatch):
    class Ticker:
        def __init__(self, symbol):
            if symbol == "BAD":
                raise OSError("down")
            price = float("nan") if symbol == "NONE" else 12.5
            self.fast_info = type("F", (), {"last_price": price})
    import yfinance
    monkeypatch.setattr(yfinance, "Ticker", Ticker)
    got, problems = estimates.last_prices(["ANT", "BAD", "NONE"])
    assert got == {"ANT": 12.5} and problems == ["BAD: down"]


def test_page_before_and_after_saving(read, monkeypatch):
    from pages import companies_stakes as page
    assert "Nothing read yet" in str(page._body(0))
    read()
    urepo.save_stake_prices({"ANT": 150.0, "SPCX": 160.0})
    text = str(page._body(0))
    assert "Save all" in text and "$266.2bn" in text
    assert "Not counted" in text and "Other listed shares" in text
    clicked = type("C", (), {"triggered_id": "cs-save"})
    monkeypatch.setattr(page, "ctx", clicked)
    assert page._decide(1, None, 0)[1] == 1
    text = str(page._body(1))
    assert "Save all" not in text and "$266.2bn" in text


def test_stakes_not_taken_off_twice(read):
    """What the stakes gained since the report comes off the business value;
    what was cash already does not."""
    from core import company_figures as cf
    from pages import companies_stakes as page
    read()
    urepo.save_stake_prices({"ANT": 150.0, "SPCX": 160.0})
    rows = [cf.row(n, p, 3, v) for p in
            ("2025-12-31", "2026-03-31", BEFORE, NOW)
            for n, v in (("revenue", 100_000), ("op_profit", 40_000))]
    rows += [cf.row("cash", NOW, 0, 265_098), cf.row("debt", NOW, 0, 60_000),
             cf.row("shares", NOW, 3, 12_000)]
    urepo.add_reading("alphabet", "figures", "x", NOW, "2026-10-28", rows,
                      ref="figures x", state="saved", structure=cf.STRUCTURE)
    from pages import companies_prices as prices
    price = prices.Market.price
    prices.Market.price = lambda self, c: 300.0
    try:
        got = page.company_stakes()[0]
    finally:
        prices.Market.price = price
    assert got["share"] == pytest.approx(got["total"] / 3_600_000)
    ids = [r["id"] for r in urepo.readings("alphabet", "waiting",
                                           urepo.STAKES)]
    cash = stakes.in_cash(urepo.values("alphabet", ids, urepo.STAKES), NOW)
    assert got["ev"] == pytest.approx((3_600_000 + 60_000 - 265_098) / 160_000)
    assert got["core"] == pytest.approx(
        got["ev"] - (got["total"] - cash) / 160_000)
