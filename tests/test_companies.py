"""
Companies: quarters, earnings dates, what a filing is, the check against a
simulated SEC, the saved files and how they are opened. Nothing here goes to
the internet; the filing names and shapes follow a real access test (23 Dec
2026).

    python -m pytest tests/test_companies.py -q
"""
import base64
import io
import json
import sqlite3
from datetime import date, timedelta

import dash
import flask
import pytest

from core import companies as co
from core import company_files as files
from core import company_text, config, earnings_dates, edgar
from core.repo import companies as repo
from importers import company_check

TODAY = date(2026, 12, 24)


@pytest.fixture
def book(tmp_path, monkeypatch):
    from core import company_tables, estimates
    monkeypatch.setattr(estimates, "last_prices", lambda symbols: ({}, []))
    monkeypatch.setattr(estimates, "fetch", lambda company, symbol: ({}, []))
    monkeypatch.setattr(company_tables, "CHANGED", "2000")
    path = tmp_path / "funds.db"
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE instruments (fund_id TEXT PRIMARY KEY, name TEXT,
            asset_type TEXT, currency TEXT, price_unit TEXT, category TEXT,
            vehicle TEXT);
        CREATE TABLE prices (fund_id TEXT, date TEXT, close REAL);
        CREATE TABLE portfolio_holdings (fund_id TEXT PRIMARY KEY, units REAL);
        CREATE TABLE app_settings (key TEXT PRIMARY KEY, value TEXT,
            value_type TEXT, description TEXT);
        INSERT INTO instruments (fund_id, name, currency, price_unit, vehicle)
        VALUES ('YF:MSFT', 'Microsoft Corporation (MSFT)', 'USD', 'dollar',
                'Stock'),
               ('YF:GOOG', 'Alphabet Inc.', 'USD', 'dollar', 'Stock'),
               ('YF:SHEL.L', 'Shell plc', 'GBP', 'pence', 'Stock'),
               ('YF:TSM', 'TSMC', 'USD', 'dollar', 'Stock'),
               ('YF:NVDA', 'NVIDIA Corporation', 'USD', 'dollar', 'Stock'),
               ('YF:SEMI.L', 'Semis ETF', 'USD', 'dollar', 'ETF'),
               ('YF:GBPUSD=X', 'GBP/USD', 'USD', 'dollar', NULL);
        INSERT INTO portfolio_holdings VALUES ('YF:MSFT', 10), ('YF:NVDA', 5),
               ('YF:SEMI.L', 100), ('YF:SHEL.L', 0);
        INSERT INTO prices VALUES ('YF:GBPUSD=X', '2026-12-23', 1.25);
    """)
    con.commit()
    con.close()
    monkeypatch.setattr(config, "DB_PATH", path)
    monkeypatch.setattr(config, "COMPANY_DIR", tmp_path / "reports")
    return path


# --- quarters -------------------------------------------------------------

def test_periods_and_labels():
    assert co.period_of("2026-10-28", 6) == "2026-09-30"
    assert co.period_of("2026-09-30") == "2026-06-30"        # not over yet
    assert co.period_of("2027-02-04") == "2026-12-31"
    assert co.period_label("2026-09-30") == "Q3 2026"
    assert co.period_label("2025-12-31") == "Q4 2025"
    assert co.period_label("2026-09-30", 6) == "FY27 Q1"
    assert co.period_label("2026-06-30", 6) == "FY26 Q4"
    assert co.period_label("2026-10-31", 1) == "FY27 Q3"     # NVIDIA's year
    assert co.snap_period("2026-09-26", 9) == "2026-09-30"   # last Saturday
    assert co.snap_period("2026-10-02") == "2026-09-30"
    got = co.recent_periods("2026-12-24", 12, "2025-12-31")
    assert got == ["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31"]


def test_us_results_leave_out_updates():
    def f(day, items="2.02,9.01", form="8-K"):
        return {"form": form, "filingDate": day, "items": items}
    # Freeport's shape: an update two days after the quarter, another later
    found = [f("2026-10-27"), f("2026-10-02"), f("2026-07-23"),
             f("2026-08-20"), f("2026-10-05", "8.01"), f("2020-01-20")]
    got, out = co.us_results(found, ["2026-10-27", "2026-07-23"],
                             "2023-11-10")
    assert {p: x["filingDate"] for p, x in got.items()} == {
        "2026-09-30": "2026-10-27", "2026-06-30": "2026-07-23"}
    assert sorted(x["filingDate"] for x in out) == ["2026-08-20", "2026-10-02"]
    got, _ = co.us_results(found, [], "2023-11-10")      # Yahoo down
    assert got["2026-06-30"]["filingDate"] == "2026-07-23"


def test_foreign_results_use_the_filing_date():
    f = [{"form": "6-K", "filingDate": d} for d in
         ("2026-10-29", "2026-10-29", "2026-10-30", "2026-07-31")]
    got = co.foreign_results(f, ["2026-10-29", "2026-07-30", "2026-05-07"],
                             "2023-11-10")
    assert got["2026-09-30"][0] == "2026-10-29"
    assert len(got["2026-09-30"][1]) == 3
    assert got["2026-06-30"][0] == "2026-07-31"          # filed the day after
    assert got["2026-03-31"] == ("2026-05-07", [])       # nothing filed


# --- Yahoo ----------------------------------------------------------------

def test_yahoo_stamps():
    p = earnings_dates.parse_stamp
    assert p("October 28, 2026 at 4 PM EDT") == ("2026-10-28", "after")
    assert p("October 27, 2026 at 7 AM EDT") == ("2026-10-27", "before")
    assert p("April 15, 2026 at 8 PM EDT") == ("2026-04-16", "before")  # TSMC
    assert p("October 15, 2026 at 12 PM EDT") == ("2026-10-15", "during")
    assert p("October 15, 2026 at 12:30 AM EDT") == ("2026-10-15", "before")
    assert p("January 27, 2027") == ("2027-01-27", None)
    assert p("MSFT") is None and p("Foo 99, 2026") is None


def test_yahoo_fetch(monkeypatch):
    html = "<table><tr><td>MSFT</td><td>{}</td></tr><tr><td>{}</td></tr>" \
           "</table>".format("January 27, 2027 at 4 PM EST",
                             "October 28, 2026 at 4 PM EDT")

    class Ticker:
        def __init__(self, symbol):
            self._data = self
            self.calendar = {"Earnings Date": [date(2027, 1, 27)]}

        def cache_get(self, url):
            return type("R", (), {"text": html})
    import yfinance
    monkeypatch.setattr(yfinance, "Ticker", Ticker)
    got = earnings_dates.fetch("MSFT", TODAY)
    assert got == {"past": {"2026-10-28": "after"},
                   "next": ("2027-01-27", "after"), "problems": []}
    html = "<p>nothing</p>"
    got = earnings_dates.fetch("MSFT", TODAY)
    assert got["next"] == ("2027-01-27", None) and len(got["problems"]) == 1


# --- price move -----------------------------------------------------------

def test_price_move():
    px = [("2026-10-26", 99.0), ("2026-10-27", 100.0), ("2026-10-28", 102.0),
          ("2026-10-29", 110.0), ("2026-10-30", 108.0), ("2026-11-02", 107.0),
          ("2026-11-03", 106.0), ("2026-11-04", 120.0)]
    one, five = co.price_move(px, "2026-10-28", "before")
    assert one == pytest.approx(0.02) and five == pytest.approx(0.06)
    one, five = co.price_move(px, "2026-10-28", "after")
    assert one == pytest.approx(110 / 102 - 1)
    assert five == pytest.approx(120 / 102 - 1)
    assert co.price_move(px, "2026-11-03", "before")[1] is None   # too recent
    assert co.price_move(px, "2026-11-04", "after") == (None, None)
    assert co.price_move(px, "2026-10-20", "before") == (None, None)
    assert co.price_move(px, "2026-10-28", None) == (None, None)
    hole = [("2026-09-01", 50.0), ("2026-10-29", 60.0)]
    assert co.price_move(hole, "2026-10-28", "after") == (None, None)


# --- what a page is ---------------------------------------------------------

RESULT = "revenue rose this quarter and net income " * 60


@pytest.mark.parametrize("name,head,text,size,pics,foreign,want", [
    ("msft-ex99_1.htm", "Exhibit 99.1 Microsoft Announces First Quarter "
     "Results", RESULT, 583_000, 1, False, "Release"),
    ("newmontq32026earningsrelea.htm", "NYSE: NEM, ASX: NEM", RESULT * 40,
     2_400_000, 6, False, "Release"),
    ("fcx3q26cc_final.htm", "All Operating Sites fcx.com FCX Conference Call",
     "3rd quarter " * 50, 49_000, 40, False, "Slides"),
    ("a3q26presentatione.htm", "Unleash Innovation", "revenue", 9_000, 18,
     True, "Slides"),
    ("quarterlyexhibit992-q32026.htm", "Exhibit 99.2 Shell plc 3rd quarter "
     "2026 unaudited results", RESULT * 30, 1_700_000, 1, True, "Report"),
    ("a0835b.htm", "FORM 6-K", RESULT * 30, 1_600_000, 2, True, "Report"),
    ("a3q26e_withguidancexfinal.htm", "TSMC Reports Third Quarter EPS of "
     "NT$29.43", RESULT, 27_000, 0, True, "Release"),
    ("exh_991.htm", "Shell plc publishes third quarter 2026 press release",
     "text", 18_000, 0, True, "Release"),
    ("exh_992.htm", "Shell announces commencement of a share buyback "
     "programme", "text", 16_000, 0, True, None),
    ("exh_993.htm", "SHELL PLC 2027 INTERIM DIVIDEND TIMETABLE", "text",
     18_000, 0, True, None),
    ("f6k_102926.htm", "FORM 6-K UNITED STATES SECURITIES AND EXCHANGE",
     "text", 7_000, 0, True, None),
])
def test_classify(name, head, text, size, pics, foreign, want):
    assert co.classify(name, head, text, size, pics, foreign) == want


# --- a simulated SEC --------------------------------------------------------

def _wrap(kind, name, body):
    return (f"<DOCUMENT>\n<TYPE>{kind}\n<FILENAME>{name}\n<TEXT>\n<html><body>"
            f"{body}</body></html>\n</TEXT>\n</DOCUMENT>").encode()


PNG = b"\x89PNG\r\n\x1a\nxx"


class FakeSec:
    """Microsoft (US, June year end), Shell and TSMC (foreign)."""

    def __init__(self):
        self.asked = []
        base = "https://www.sec.gov/Archives/edgar/data/"
        self.records = {
            789019: ("MICROSOFT CORP", "0630", [
                ("10-Q", "2026-10-28", "2026-09-30", "m1", "q1.htm", "", 9),
                ("8-K", "2026-10-28", "2026-10-28", "m2", "body.htm",
                 "2.02,9.01", 9),
                ("8-K", "2026-07-29", "2026-07-29", "m3", "body.htm",
                 "2.02,9.01", 9),
                ("10-K", "2026-07-29", "2026-06-30", "m4", "k.htm", "", 9),
                ("10-Q", "2025-10-29", "2025-09-30", "m5", "old.htm", "", 9)]),
            1306965: ("Shell plc", "1231", [
                ("6-K", "2026-10-30", "", "s4", "daily.htm", "", 5),
                ("6-K", "2026-10-29", "", "s1", "shellq3.htm", "", 90),
                ("6-K", "2026-10-29", "", "s2", "f6k.htm", "", 8),
                ("20-F", "2026-03-12", "2025-12-31", "s3", "ar.htm", "",
                 99)]),
            1046179: ("TAIWAN SEMICONDUCTOR", "1231", [
                ("6-K", "2026-11-13", "", "t2", "t2.htm", "", 5000),
                ("6-K", "2026-11-10", "", "t3", "t3.htm", "", 70),
                ("6-K", "2026-10-15", "", "t1", "t1.htm", "", 900),
                ("20-F", "2026-04-16", "2025-12-31", "t4", "tar.htm", "",
                 99)]),
        }
        big = RESULT * 200                                   # ~500 KB
        self.pages = {
            "m1/q1.htm": _wrap("10-Q", "q1.htm", "Quarterly report"),
            "m2/body.htm": _wrap("8-K", "body.htm", "cover"),
            "m2/msft-ex99_1.htm": _wrap(
                "EX-99.1", "x", "Microsoft Announces First Quarter Results "
                '<img src="logo.jpg"><a href="#toc">t</a>'
                '<a href="other.htm">o</a>' + RESULT),
            "m3/body.htm": _wrap("8-K", "body.htm", "cover"),
            "m3/ex99.htm": _wrap("EX-99.1", "x", "Fourth Quarter Results"),
            "m4/k.htm": _wrap("10-K", "k.htm", "Annual report"),
            "m5/old.htm": _wrap("10-Q", "old.htm", "Quarterly report"),
            "s1/shellq3.htm": _wrap("6-K", "x", "FORM 6-K"),
            "s1/quarterlyexhibit992-q32026.htm": _wrap(
                "EX-99.2", "x", "3rd quarter 2026 unaudited results " + big),
            "s2/f6k.htm": _wrap("6-K", "x", "FORM 6-K"),
            "s2/exh_991.htm": _wrap("EX-99.1", "x", "Shell plc publishes "
                                    "third quarter 2026 press release"),
            "s2/exh_992.htm": _wrap("EX-99.2", "x", "Share buyback programme"),
            "s4/daily.htm": _wrap("6-K", "x", "Transaction in own shares"),
            "s3/ar.htm": _wrap("20-F", "x", "Annual report"),
            "t1/t1.htm": _wrap("6-K", "x", "FORM 6-K"),
            "t1/a3q26e_withguidance.htm": _wrap(
                "EX-99.1", "x", "TSMC Reports Third Quarter EPS " + RESULT),
            "t1/a3q26presentatione.htm": _wrap(
                "EX-99.2", "x", '<img src="p1.jpg"><img src="p2.jpg">'),
            "t2/t2.htm": _wrap("6-K", "x", "cover"),
            "t2/fs.htm": _wrap("EX-99.1", "x", "Consolidated Financial "
                               "Statements for the Nine Months Ended " + big),
            "t3/t3.htm": _wrap("6-K", "x", "monthly revenue"),
            "t4/tar.htm": _wrap("20-F", "x", "Annual report"),
        }
        self.base = base

    def get(self, url):
        self.asked.append(url)
        if "submissions/CIK" in url:
            name, end, found = self.records[int(url[-15:-5])]
            keys = ["form", "filingDate", "reportDate", "accessionNumber",
                    "primaryDocument", "items", "size"]
            return json.dumps({"name": name, "fiscalYearEnd": end, "filings": {
                "files": [], "recent": {k: [f[i] for f in found]
                                        for i, k in enumerate(keys)}}}).encode()
        if url.endswith("company_tickers.json"):
            return json.dumps({"0": {"cik_str": 1045810,
                                     "ticker": "NVDA"}}).encode()
        folder, name = url.rsplit("/", 2)[1:]
        if name == "x_htm.xml":
            return b"<xbrl/>"           # tagged data: test_company_units.py
        if name == "index.json":
            names = [p.split("/")[1] for p in self.pages
                     if p.startswith(folder + "/")]
            return json.dumps({"directory": {"item": [
                {"name": n} for n in [*names, "R1.htm", "x-index.htm",
                                      "x_htm.xml"]]}}).encode()
        if name == "logo.jpg" or name == "p1.jpg":
            return PNG
        if f"{folder}/{name}" not in self.pages:
            raise edgar.SecError(f"HTTP 404 for {name}")
        return self.pages[f"{folder}/{name}"]

    def json(self, url):
        return json.loads(self.get(url))


YAHOO = {
    "MSFT": {"past": {"2026-10-28": "after", "2026-07-29": "after"},
             "next": ("2027-01-27", "after"), "problems": []},
    "SHEL.L": {"past": {"2026-10-29": "before", "2026-02-05": "before"},
               "next": ("2027-02-04", None), "problems": []},
    "TSM": {"past": {"2026-10-15": "before"}, "next": None, "problems": []},
}


@pytest.fixture
def checked(book, monkeypatch):
    monkeypatch.setattr(earnings_dates, "fetch",
                        lambda symbol, today=None: json.loads(
                            json.dumps(YAHOO[symbol])) | {
                            "next": YAHOO[symbol]["next"]})
    sec, lines = FakeSec(), []

    def go(only=("microsoft", "shell", "tsmc"), today=TODAY):
        sec.asked.clear()
        return company_check.run(list(only), say=lines.append, today=today,
                                 sec=sec)
    go.sec, go.lines = sec, lines
    return go


def _docs(company):
    return sorted((d["period_end"], d["doc_type"], d["title"])
                  for d in repo.documents(company))


def test_seeds_once_and_links_holdings(book):
    got = {c["id"]: c for c in repo.companies()}
    assert len(got) == 9 and got["microsoft"]["year_end_month"] == 6
    assert got["alphabet"]["fund_id"] == "YF:GOOG"       # the class held
    assert got["netflix"]["fund_id"] is None
    repo.update_company("netflix", active=0)
    repo._READY.clear()
    repo.ensure_tables()
    assert len(repo.companies()) == 8                    # not seeded again
    assert [o["value"] for o in repo.stock_options()] == ["YF:NVDA"]


def test_first_check(checked):
    got = checked()
    assert got["failed"] == [], checked.lines
    assert _docs("microsoft") == [
        ("2026-06-30", "Release", "Results release"),
        ("2026-06-30", "Report", "10-K"),
        ("2026-09-30", "Release", "Results release"),
        ("2026-09-30", "Report", "10-Q")]            # FY26 Q1 is too old
    assert _docs("shell") == [
        ("2025-12-31", "Report", "20-F"),
        ("2026-09-30", "Release", "Results release"),
        ("2026-09-30", "Report", "Full results")]
    assert _docs("tsmc") == [
        ("2025-12-31", "Report", "20-F"),
        ("2026-09-30", "Release", "Results release"),
        ("2026-09-30", "Report", "Quarterly financial report"),
        ("2026-09-30", "Slides", "Slides")]
    assert all(d["seen"] for d in repo.documents())      # nothing "new" yet
    assert any("1 picture(s) missing" in ln for ln in checked.lines)
    ev = {e["period_end"]: e for e in repo.events("microsoft")}
    assert ev["2026-09-30"]["status"] == "reported"
    assert (ev["2026-12-31"]["status"], ev["2026-12-31"]["timing"]) == \
        ("estimated", "after")
    shell = {e["period_end"]: e for e in repo.events("shell")}
    assert shell["2025-12-31"]["source"] == "yahoo"      # no filing that day


def test_second_check_downloads_nothing(checked):
    checked()
    got = checked()
    assert got["saved"] == 0
    pages = [u for u in checked.sec.asked if u.endswith((".htm", ".jpg"))]
    assert pages == []


def test_new_quarter_deleted_files_and_failures(checked):
    checked()
    old = next(d for d in repo.documents("microsoft") if d["title"] == "10-Q")
    path = files.file_path(old)
    assert files.delete(old["id"]) and not path.exists()
    checked.sec.records[789019][2].insert(
        0, ("8-K", "2027-01-27", "2027-01-27", "m9", "body.htm", "2.02", 9))
    checked.sec.pages["m9/body.htm"] = _wrap("8-K", "x", "cover")
    checked.sec.pages["m9/ex.htm"] = _wrap("EX-99.1", "x",
                                           "Second Quarter Results")
    checked.sec.records.pop(1306965)                     # Shell breaks
    got = checked(today=date(2027, 1, 28))
    assert got["failed"] == ["Shell"] and got["saved"] == 1
    assert repo.company("shell")["last_result"]
    assert repo.company("microsoft")["last_result"] is None
    new = [d for d in repo.documents("microsoft") if not d["seen"]]
    assert [(d["period_end"], d["doc_type"]) for d in new] == [
        ("2026-12-31", "Release")]
    assert "10-Q" not in [d["title"] for d in repo.documents("microsoft")]
    ev = {e["period_end"]: e["status"] for e in repo.events("microsoft")}
    assert ev["2026-12-31"] == "reported"
    assert repo.forget_hidden("microsoft") == 1
    checked(only=["microsoft"], today=date(2027, 1, 28))
    assert "10-Q" in [d["title"] for d in repo.documents("microsoft")]


def test_confirmed_date_survives_checks(checked):
    checked()
    repo.save_confirmed("microsoft", "2026-12-31", "2027-01-26", "after")
    checked()
    ev = {e["period_end"]: e for e in repo.events("microsoft")}["2026-12-31"]
    assert (ev["event_date"], ev["status"]) == ("2027-01-26", "confirmed")
    assert repo.unconfirm("microsoft", "2026-12-31") == 1
    checked()
    ev = {e["period_end"]: e for e in repo.events("microsoft")}["2026-12-31"]
    assert (ev["event_date"], ev["status"]) == ("2027-01-27", "estimated")
    repo.save_confirmed("microsoft", "2026-09-30", "2026-12-30", None)
    ev = {e["period_end"]: e for e in repo.events("microsoft")}["2026-09-30"]
    assert ev["status"] == "reported"                    # never undone


def test_foreign_results_on_the_day(checked, monkeypatch):
    """Yahoo still lists today as the next date: found once a filing is
    there, left as an estimate before that."""
    day = date(2027, 2, 4)
    monkeypatch.setitem(YAHOO, "SHEL.L", {
        "past": {"2026-10-29": "before"}, "next": ("2027-02-04", "before"),
        "problems": []})
    checked(only=["shell"], today=day)
    state = {e["period_end"]: e["status"] for e in repo.events("shell")}
    assert state["2026-12-31"] == "estimated"
    checked.sec.records[1306965][2].insert(
        0, ("6-K", "2027-02-04", "", "s9", "a.htm", "", 90))
    checked.sec.pages["s9/a.htm"] = _wrap("6-K", "x", "FORM 6-K")
    checked.sec.pages["s9/r.htm"] = _wrap(
        "EX-99.2", "x", "4th quarter 2026 unaudited results " + RESULT * 200)
    checked(only=["shell"], today=day)
    state = {e["period_end"]: e["status"] for e in repo.events("shell")}
    assert state["2026-12-31"] == "reported"
    assert ("2026-12-31", "Report", "Full results") in _docs("shell")


def test_added_company_looks_up_its_number(checked, monkeypatch):
    monkeypatch.setitem(YAHOO, "NVDA", {"past": {}, "next": None,
                                        "problems": ["past dates: down"]})
    checked.sec.records[1045810] = ("NVIDIA CORP", "0131", [
        ("10-Q", "2026-11-19", "2026-10-25", "n1", "q.htm", "", 9)])
    checked.sec.pages["n1/q.htm"] = _wrap("10-Q", "x", "Quarterly report")
    cid = repo.add_company("NVIDIA", "YF:NVDA", None, "NVDA")
    with pytest.raises(ValueError):
        repo.add_company("NVIDIA", "YF:NVDA", None, "NVDA")
    got = checked(only=[cid])
    c = repo.company(cid)
    assert (c["sec_cik"], c["year_end_month"]) == (1045810, 1)
    assert _docs(cid) == [("2026-10-31", "Report", "10-Q")]
    assert got["failed"] == [] and "Yahoo" in c["last_result"]


def test_contact_is_required():
    with pytest.raises(edgar.SecError, match="SEC_CONTACT"):
        edgar.Sec("")


def test_refusal_stops_the_run(monkeypatch):
    sec, calls = edgar.Sec("me@home.org", pause=0), []

    class Reply:
        status_code = 403

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(sec.session, "get",
                        lambda *a, **k: calls.append(1) or Reply())
    for _ in range(3):
        with pytest.raises(edgar.SecError):
            sec.get("https://www.sec.gov/x")
    assert len(calls) == 1


# --- saved files ------------------------------------------------------------

def test_sec_page_is_self_contained(checked):
    checked(only=["microsoft"])
    d = next(d for d in repo.documents("microsoft")
             if d["doc_type"] == "Release" and d["period_end"] == "2026-09-30")
    page = files.file_path(d).read_text()
    assert page.startswith("<html>") and page.endswith("</html>")
    assert "data:image/jpeg;base64," + base64.b64encode(PNG).decode() in page
    assert 'href="#toc"' in page                         # jumps still work
    assert "/m2/other.htm" in page and page.count("https://www.sec.gov") == 1


def _client():
    app = flask.Flask("t")
    files.register(app)
    return app.test_client()


def test_opening_files(checked):
    checked(only=["microsoft"])
    pdf = files.add_upload("microsoft", "2026-09-30", "Slides", "Deck Q1.pdf",
                           b"%PDF-1.7 test")
    d = repo.documents("microsoft")[-1]
    con = sqlite3.connect(config.DB_PATH)
    con.execute("UPDATE co_document SET seen = 0")
    con.commit()
    web = _client()
    r = web.get(files.link(d["id"]))
    assert r.status_code == 200 and r.mimetype == "text/html"
    policy = r.headers["Content-Security-Policy"]
    assert "sandbox" in policy and "allow-scripts" not in policy
    assert repo.document(d["id"])["seen"] == 1
    r = web.get(files.link(pdf))
    assert r.mimetype == "application/pdf"
    assert "Content-Security-Policy" not in r.headers    # breaks PDF viewers
    assert r.headers["Content-Disposition"].startswith("inline")
    assert web.get("/company-file/999").status_code == 404
    assert web.get("/company-file/../../etc/passwd").status_code == 404
    con.execute("UPDATE co_document SET path = '../funds.db' WHERE id = ?",
                (pdf,))
    con.commit()
    assert web.get(files.link(pdf)).status_code == 404   # outside the folder


def test_uploads(book):
    def up(name, data, kind="Slides"):
        return files.add_upload("shell", "2026-09-30", kind, name, data)
    a = up("Q3 slides.pdf", b"%PDF-1.7 a")
    b = up("Q3 slides copy.pdf", b"%PDF-1.7 a")
    path = files.file_path(repo.document(a))
    assert path == files.file_path(repo.document(b))
    files.delete(a)
    assert path.exists()                                 # still used by b
    files.delete(b)
    assert not path.exists() and repo.documents("shell") == []
    assert repo.documents("shell", hidden=True) == []    # uploads really go
    for name, data in [("x.zip", b"PK\x03\x04zz"), ("x.exe", b"MZ\x00\x01"),
                       ("x.csv", b"\x00\x01")]:
        with pytest.raises(ValueError):
            up(name, data)
    with pytest.raises(ValueError):
        files.add_upload("../x", "2026-09-30", "Slides", "a.pdf", b"%PDF")
    with pytest.raises(ValueError):
        files.add_upload("shell", "../..", "Slides", "a.pdf", b"%PDF")


def test_links(book, monkeypatch):
    replies = {}

    def get(url, **kw):
        code, body = replies[url]

        class R:
            status_code = code

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def iter_content(self, n):
                yield body
        return R()
    monkeypatch.setattr(files.requests, "get", get)

    def add(url):
        return files.add_link("shell", "2026-09-30", "Data pack", url)
    ok = "https://s1.example.com/files/Quarterly%20Databook.xlsx?x=1"
    replies[ok] = (200, b"PK\x03\x04zz")
    d = repo.document(add(ok))
    assert (d["title"], d["added_by"]) == ("Quarterly Databook.xlsx", "link")
    with pytest.raises(ValueError, match="already saved"):
        add(ok)
    replies["https://a.com/x.pdf"] = (403, b"")
    with pytest.raises(ValueError, match="refused"):
        add("https://a.com/x.pdf")
    replies["https://a.com/page"] = (200, b"<!DOCTYPE html><html>")
    with pytest.raises(ValueError, match="web page"):
        add("https://a.com/page")
    for bad in ("", "ftp://a.com/x.pdf", "http://localhost/x.pdf",
                "http://192.168.68.1/x.pdf", "file:///etc/passwd"):
        with pytest.raises(ValueError, match="full web link"):
            add(bad)


# --- text for Claude ----------------------------------------------------------

def test_html_text():
    got = company_text.html_text("""
      <html><head><title>t</title></head><body><script>bad()</script>
      <div style="display:none">hidden <b>x</b></div>
      <table><tr><td><p>Layout frame</p>
        <table><tr><td>Revenue</td><td></td><td>$</td><td>92,279</td>
          <td></td><td>19</td><td>%</td></tr>
          <tr><td>Loss</td><td>(1,799</td><td>)</td></tr></table>
      </td></tr></table><p>One.</p><p>Two</p></body></html>""")
    assert got.splitlines() == ["Layout frame", "", "Revenue | $92,279 | 19%",
                                "Loss | (1,799)", "", "One.", "", "Two"] or \
        [ln for ln in got.splitlines() if ln] == [
            "Layout frame", "Revenue | $92,279 | 19%", "Loss | (1,799)",
            "One.", "Two"]
    assert "hidden" not in got and "bad" not in got


def test_text_is_saved_once(checked):
    checked(only=["microsoft"])
    from scripts import company_text as script
    d = repo.documents("microsoft")[0]
    assert company_text.saved_text(d) is None
    assert script.main([str(d["id"])]) == 0
    text = company_text.saved_text(d)
    assert text.startswith("# Microsoft FY27 Q1 - ") and d["source_url"] in text
    assert script.main(["999"]) == 1


def test_excel_text():
    from openpyxl import Workbook
    book, out = Workbook(), io.BytesIO()
    book.active.append(["Integrated Gas", None, 3037, 0.123456789])
    book.active.title = "Segments"
    book.save(out)
    assert company_text.excel_text(out.getvalue()) == \
        "--- sheet Segments ---\n\nIntegrated Gas | 3037 | 0.123457"


# --- the pages ----------------------------------------------------------------

@pytest.fixture
def pages(checked):
    checked()
    con = sqlite3.connect(config.DB_PATH)
    day, px = date(2026, 10, 1), 500.0
    while day <= date(2026, 12, 23):
        if day.weekday() < 5:
            px *= 1.10 if day == date(2026, 10, 29) else 1
            con.execute("INSERT INTO prices VALUES ('YF:MSFT', ?, ?)",
                        (day.isoformat(), px))
        day += timedelta(days=1)
    con.commit()
    con.close()
    dash.Dash("t", use_pages=False)
    from pages import (companies_calendar, companies_documents,
                       companies_overview)
    return companies_overview, companies_calendar, companies_documents


def test_overview_rows(pages):
    got = {r["company"]["id"]: r for r in pages[0].rows(TODAY)}
    m = got["microsoft"]
    assert m["value"] == pytest.approx(10 * 550 / 1.25)
    assert m["last"]["period_end"] == "2026-09-30"
    assert m["next"]["event_date"] == "2027-01-27"
    assert (m["files"], m["new"]) == (4, 0)
    assert got["shell"]["value"] is None                 # sold
    assert got["netflix"]["last"] is None
    body, note = pages[0]._list(0)
    text = str(body)
    assert "FY27 Q1" in text and "Not held - archive?" in text
    assert "Last checked" in note


def test_calendar(pages):
    past = pages[1].past_rows("microsoft")
    assert past[0]["one"] == pytest.approx(0.10)         # after the close
    assert [d["doc_type"] for d in past[0]["docs"]] == ["Report", "Release"]
    assert "Estimated" in str(pages[1]._upcoming(0))
    assert "/company-file/" in str(pages[1]._past(None, 0))


def test_documents_page(pages):
    grid, listing, options, value = pages[2]._show("shell", 0, None)
    text = str(grid)
    assert "Full results" in text and "20-F" in text and "Q3 2026" in text
    assert "from the SEC" in str(listing)
    assert options[0]["label"].startswith("Q") and value == options[0]["value"]
    assert pages[2]._show(None, 0, None)[2] == []


def test_registry_has_the_check():
    from importers import registry
    assert registry.by_id("company_check").run is not None
