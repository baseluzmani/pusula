"""
Business units: reading real filings (Q3 2026, cut down to the figures the
reader looks at), quarters worked out, restated figures, a change of units,
review before saving, and typed figures. Nothing goes to the internet.

    python -m pytest tests/test_company_units.py -q
"""
import gzip
from datetime import date
from pathlib import Path

import pytest

from core import company_units as cu
from core import edgar
from core.repo import companies as repo
from core.repo import company_units as urepo
from core.unit_history import PROFIT, REVENUE, TOTAL, Book
from importers import company_units as reader
from tests.test_companies import book, FakeSec, YAHOO  # noqa: F401

REAL = Path(__file__).parent / "fixtures" / "company_units"
NOW, BEFORE = "2026-09-30", "2025-09-30"


def _real(company):
    return gzip.decompress((REAL / f"{company}.xml.gz").read_bytes())


def _read(company):
    return cu.read(_real(company), cu.LAYOUTS[company],
                   6 if company == "microsoft" else 12)


def _book_of(*readings, month=12):
    rows = [{**r, "filed": filed, "reading": i + 1}
            for i, (filed, got) in enumerate(readings) for r in got]
    return Book(rows, month)


# --- real filings -------------------------------------------------------------

@pytest.mark.parametrize("company,units,revenue,profit", [
    ("microsoft", {"Agents and Infra": (76795, 40558),
                   "Devices and Consumer": (15484, 5357)}, 92279, 45915),
    ("alphabet", {"Google Services": (96302, 39157),
                  "Google Cloud": (30709, 11121),
                  "Other Bets": (372, -2047)}, 127577, 40576),
    ("sp-global", {"Ratings": (1271, 834), "Market Intelligence": (1263, 301),
                   "Energy": (645, 469), "Indices": (554, 388)}, 3678, 1956),
    ("netflix", {"US and Canada": (5628, None), "EMEA": (4107, None),
                 "Latin America": (1603, None),
                 "Asia Pacific": (1537, None)}, 12874, None),
])
def test_real_filings(company, units, revenue, profit):
    got = _read(company)
    assert got["problems"] == [] and got["notes"] == []
    b = _book_of(("2026-10-28", got["rows"]),
                 month=6 if company == "microsoft" else 12)
    s = b.structures()[0]
    assert set(b.units(s)) == set(units)
    for unit, (r, p) in units.items():
        assert round(b.value(s, unit, REVENUE, NOW)) == r
        assert b.value(s, unit, PROFIT, NOW) == p
    assert round(b.value(s, TOTAL, REVENUE, NOW)) == revenue
    assert b.value(s, TOTAL, PROFIT, NOW) == profit


def test_newmont_mines():
    got = _read("newmont")
    assert got["problems"] == []
    b = _book_of(("2026-10-29", got["rows"]))
    rows = {r["unit"]: r for r in b.table("All units", NOW)}
    assert len(rows) == 15                    # 13 mines, unallocated, group
    assert rows["Nevada Gold Mines"]["revenue"] == 1056
    assert rows["Not allocated"]["profit"] == -194
    assert rows[TOTAL]["profit"] == 3210
    # mines sold in 2025 are in last year's nine months
    sold = {r["unit"]: r["value"] for r in got["rows"]
            if r["months"] == 9 and r["period_end"] == BEFORE
            and r["measure"] == REVENUE}
    assert sold["Akyem"] == 131 and sold["CC&V"] == 88
    assert sum(v for u, v in sold.items() if u != TOTAL) == sold[TOTAL]


def test_real_product_lines():
    b = _book_of(("2026-10-28", _read("microsoft")["rows"]), month=6)
    lines = b.structures(b.structures()[0])[0]
    rows = {r["unit"]: r for r in b.table(lines, NOW)}
    assert (rows["Azure"]["revenue"], len(rows)) == (33165, 9)
    assert rows["Azure"]["growth"] == pytest.approx(33165 / 22384 - 1)
    b = _book_of(("2026-10-28", _read("alphabet")["rows"]))
    lines = b.structures(b.structures()[0])[0]
    rows = b.table(lines, NOW)
    assert rows[0]["unit"] == "Search and other" and rows[0]["revenue"] == 63350
    assert rows[-1]["revenue"] == 96302       # adds up to Google Services


def test_bundled_history_adds_up_and_matches_the_filings():
    for h in reader.histories():
        structure, rows = reader.history_rows(h)
        b = _book_of((h["filed"], rows), month=6
                     if h["company"] == "microsoft" else 12)
        assert structure == _read(h["company"])["structure"]
        for p in h["quarters"]:
            total = b.value(structure, TOTAL, REVENUE, p)
            gap = sum(b.value(structure, u, REVENUE, p)
                      for u in b.units(structure)) - total
            assert gap == 0 if h["company"] == "microsoft" else 48 <= gap <= 53
            for lines in b.structures(structure):
                assert sum(b.value(lines, u, REVENUE, p)
                           for u in b.units(lines)) == total
        # the quarter that both the history and the newest filing give
        filed = _book_of(("2026-10-28", _read(h["company"])["rows"]), month=6
                         if h["company"] == "microsoft" else 12)
        for s in [structure, *filed.structures(structure)]:
            if s not in [structure, *b.structures(structure)]:
                continue
            for u in filed.units(s):
                assert abs(b.value(s, u, REVENUE, BEFORE)
                           - filed.value(s, u, REVENUE, BEFORE)) <= 1


# --- a made-up filing -----------------------------------------------------------

def filing(units, end, months=3, start=None, total=None, tag="Revenues"):
    """The tagged data of a small report: {unit member: millions}."""
    e = date.fromisoformat(end)
    first = start or date(e.year + (e.month - months) // 12,
                          (e.month - months) % 12 + 1, 1).isoformat()
    ctx, facts = [], []
    for i, (member, value) in enumerate([*units.items(),
                                         (None, total or sum(units.values()))]):
        seg = "" if member is None else (
            "<entity><segment><explicitMember dimension='us-gaap:Statement"
            f"BusinessSegmentsAxis'>x:{member}Member</explicitMember>"
            "</segment></entity>")
        cid = f"c{end}{months}{i}"
        ctx.append(f"<context id='{cid}'>{seg}<period><startDate>{first}"
                   f"</startDate><endDate>{end}</endDate></period></context>")
        facts.append(f"<{tag} contextRef='{cid}'>{value * 1e6:.0f}</{tag}>")
    return "".join(ctx + facts)


def report(*parts):
    return f"<xbrl>{''.join(parts)}</xbrl>".encode()


PLAIN = cu.Layout(cu.Group("Segments", "StatementBusinessSegments"))


def _rows(*parts, month=12):
    return cu.read(report(*parts), PLAIN, month)["rows"]


def test_fourth_quarter_and_missing_quarters_are_worked_out():
    b = _book_of(
        ("2025-10-28", _rows(filing({"A": 30, "B": 10}, "2025-09-30"),
                             filing({"A": 80, "B": 28}, "2025-09-30", 9))),
        ("2026-02-04", _rows(filing({"A": 120, "B": 40}, "2025-12-31", 12))),
        ("2025-04-28", _rows(filing({"A": 24, "B": 9}, "2025-03-31"))))
    s = b.structures()[0]
    assert b.value(s, "A", REVENUE, "2025-12-31") == 40
    assert b.value(s, "A", REVENUE, "2025-06-30") == 26
    assert b.cell(s, "A", REVENUE, "2025-12-31").status == "calculated"
    assert b.cell(s, "A", REVENUE, "2025-09-30").status == "reported"
    assert b.year(s, TOTAL, REVENUE, "2025-12-31") == 160
    assert b.year(s, TOTAL, REVENUE, "2025-09-30") is None
    assert b.periods(s)[0] == "2025-12-31"


def test_june_year_end():
    b = _book_of(("2026-07-29", _rows(filing({"A": 100, "B": 50},
                                             "2026-06-30", 12), month=6)),
                 ("2026-04-28", _rows(filing({"A": 70, "B": 38},
                                             "2026-03-31", 9), month=6)),
                 month=6)
    s = b.structures()[0]
    assert b.value(s, "A", REVENUE, "2026-06-30") == 30
    assert b.year_before("2026-06-30") == "2025-06-30"


def test_restated_and_changed_units():
    old = _rows(filing({"A": 30, "B": 10}, BEFORE))
    new = _rows(filing({"A": 33, "B": 11}, NOW), filing({"A": 25, "B": 15},
                                                        BEFORE))
    b = _book_of(("2025-10-28", old), ("2026-10-28", new))
    s = b.structures()[0]
    cell = b.cell(s, "A", REVENUE, BEFORE)
    assert (cell.value, cell.restated_from) == (25, 30)
    notes = cu.compare_with(_book_of(("2025-10-28", old)), new, 12)
    assert notes == ["Q3 2025 A revenue restated from 30 to 25",
                     "Q3 2025 B revenue restated from 10 to 15"]

    changed = _rows(filing({"New": 20, "B": 24}, NOW))
    b = _book_of(("2025-10-28", old), ("2026-10-28", changed))
    assert b.structures() == ["B + New", "A + B"]        # never joined
    assert b.periods("A + B") == [BEFORE]
    assert "units have changed" in cu.compare_with(
        _book_of(("2025-10-28", old)), changed, 12)[0]


def test_units_that_do_not_add_up_are_a_problem():
    got = cu.read(report(filing({"A": 30, "B": 10}, NOW, total=60)), PLAIN, 12)
    assert got["problems"] == ["Q3 2026 revenue: units add up to 40 "
                               "against 60"]
    got = cu.read(report(filing({"A": 30}, NOW)), PLAIN, 12)
    assert got["problems"] == ["no units recognised in this filing"]


def test_costs_outside_the_units_are_a_note_and_a_missing_unit_is_named():
    got = cu.read(report(filing({"A": 80, "B": 30}, NOW, total=100)), PLAIN,
                  12)
    assert got["problems"] == []
    assert got["notes"] == ["Q3 2026 revenue: -10 not allocated to a unit"]
    # B is in last year's figures only as a blank: named, not a bare sum
    got = cu.read(report(filing({"A": 80, "B": 30}, NOW),
                         filing({"A": 60, "C": 1}, BEFORE, total=95)), PLAIN,
                  12)
    assert got["problems"] == ["Q3 2025 revenue: no figure for B"]


def test_alphabet_unit_tagged_differently_is_found():
    """As in the 2024 annual report: Other Bets without the usual second
    breakdown."""
    page = _real("alphabet").decode()
    plain = cu.read(page.encode(), cu.LAYOUTS["alphabet"], 12)
    import re
    ctx = {m[1] for m in re.finditer(r'contextRef="([^"]+)"[^>]*>-2047000000<',
                                     page)}
    assert len(ctx) == 1
    whole = re.search(rf'<[^>]*context id="{ctx.pop()}".*?context>', page,
                      re.S)[0]
    member = re.search(r'<(\S*explicitMember) dimension="srt:Consolidation'
                       r'Items\w*">[^<]*</\1>', whole)
    assert member                              # tagged like the other units
    other = page.replace(whole, whole.replace(member[0], ""))
    got = cu.read(other.encode(), cu.LAYOUTS["alphabet"], 12)
    assert got["problems"] == []
    key = [r for r in got["rows"] if r["unit"] == "Other Bets"
           and r["measure"] == PROFIT and r["period_end"] == NOW]
    assert key and key[0] in plain["rows"]


def test_growth_needs_something_to_compare():
    from core.unit_history import growth
    assert growth(5, None) is None and growth(5, -1) is None
    assert growth(5, 0) is None and growth(6, 5) == pytest.approx(0.2)


# --- the check ------------------------------------------------------------------

class UnitSec(FakeSec):
    """The simulated SEC, with the tagged data of Microsoft's reports."""

    def __init__(self):
        super().__init__()
        old = {"IntelligentCloud": 30, "MorePersonalComputing": 10}
        self.data = {
            "m1": ("msft-20260930_htm.xml", _real("microsoft")),
            "m4": ("msft-20260630_htm.xml", report(
                filing(old, "2026-06-30", 12, total=99))),
            "m5": ("msft-20250930_htm.xml", report(filing(old, BEFORE)))}
        self.pages["m5/old.htm"] = b"<html>old</html>"
        self.refuse = None

    def get(self, url):
        folder, name = url.rsplit("/", 2)[-2:]
        if name.endswith("_htm.xml"):
            self.asked.append(url)
            if folder == self.refuse:
                raise edgar.SecError("HTTP 500")
            return self.data[folder][1]
        return super().get(url)

    def json(self, url):
        got = super().json(url)
        folder = url.rsplit("/", 2)[-2]
        if url.endswith("index.json") and folder in self.data:
            got["directory"]["item"].append({"name": self.data[folder][0]})
        return got


@pytest.fixture
def checked(book, monkeypatch):                       # noqa: F811
    from core import earnings_dates
    from importers import company_check
    from core import estimates
    monkeypatch.setattr(estimates, "fetch", lambda c, s: ({}, []))
    monkeypatch.setattr(earnings_dates, "fetch",
                        lambda symbol, today=None: YAHOO[symbol])
    sec, lines = UnitSec(), []

    def run():
        return company_check.run(["microsoft"], say=lines.append, sec=sec,
                                 today=date(2026, 12, 24))
    run.sec, run.lines = sec, lines
    return run


def test_check_reads_units_once_and_waits(checked):
    checked.sec.refuse = "m4"
    got = checked()
    assert "to confirm" in got["message"] and got["failed"] == []
    assert "10-K FY26 Q4: HTTP 500" in repo.company("microsoft")["last_result"]
    checked.sec.refuse = None
    checked()                                          # tries the 10-K again
    waiting = urepo.readings("microsoft", "waiting")
    assert [r["title"][:12] for r in waiting] == [
        "10-Q FY27 Q1", "8-K of 2 Sep", "10-K FY26 Q4", "10-Q FY26 Q1"]
    assert [bool(r["problems"]) for r in waiting] == [False, False, True,
                                                      False]
    assert urepo.values("microsoft") == []             # nothing used yet
    assert urepo.waiting_counts() == {"microsoft": 4}
    before = len(checked.sec.asked)
    checked()
    assert not [u for u in checked.sec.asked[before:] if u.endswith(".xml")]
    assert len(urepo.readings("microsoft", "waiting")) == 4


def test_save_discard_and_type(checked):
    from pages import companies_review as review
    checked()
    waiting = urepo.readings("microsoft", "waiting")
    good = [r["id"] for r in waiting if not r["problems"]]
    bad = [r["id"] for r in waiting if r["problems"]]
    assert urepo.decide("microsoft", bad, "discarded") == 1
    assert urepo.decide("microsoft", good, "saved") == 3
    assert urepo.decide("microsoft", good, "discarded") == 0  # only waiting
    c = repo.company("microsoft")
    b = Book(urepo.values("microsoft"), 6)
    now = b.structures()[0]
    assert len(b.periods(now)) == 9                    # nine quarters unbroken
    assert b.year(now, "Agents and Infra", REVENUE, "2026-06-30") == 268127
    assert b.structures()[1:] == ["Intelligent Cloud + "
                                  "More Personal Computing"]
    # typing: only changed cells are stored, and the newest wins
    columns, rows = review.grid(b, now, c, "2026-12-31")
    lines = [r for r in rows if r["unit"] == review.DIFFERENCE]
    assert [r[NOW] for r in lines] == [0, 0]
    assert lines[0]["2026-12-31"] is None              # nothing to compare
    slipped = [dict(r) for r in rows]
    slipped[0][NOW] = "76000"
    again = review.with_difference(slipped)
    assert next(r for r in again if r["unit"] == review.DIFFERENCE)[NOW] == 795
    assert [t["unit"] for t in review.changes(rows, again, now)] == [
        "Agents and Infra"]                            # the line is not stored
    assert columns[2]["name"] == "FY27 Q2"
    edited = [dict(r) for r in rows]
    edited[0]["2026-12-31"], edited[1][NOW] = "80000", 15000
    edited[2][NOW] = ""                                # cleared: ignored
    typed = review.changes(rows, edited, now)
    assert [(t["unit"], t["period_end"], t["value"]) for t in typed] == [
        ("Agents and Infra", "2026-12-31", 80000.0),
        ("Devices and Consumer", NOW, 15000.0)]
    assert review.slip(rows, typed, c) is None
    typed[0]["value"] = 7679576000.0
    assert "Nothing was saved" in review.slip(rows, typed, c)
    typed[0]["value"] = 80000.0
    urepo.save_typed("microsoft", typed)
    b = Book(urepo.values("microsoft"), 6)
    cell = b.cell(now, "Devices and Consumer", REVENUE, NOW)
    assert (cell.value, cell.status) == (15000, "typed")
    assert "+484 not allocated" in review._gaps(b, typed, c)
    # read again brings back the discarded one only
    assert urepo.forget("microsoft") == 1
    checked()
    assert [r["title"] for r in urepo.readings("microsoft", "waiting")] == [
        "10-K FY26 Q4"]


def test_pages_build(checked):
    from pages import companies_units as page
    checked()
    ids = [r["id"] for r in urepo.readings("microsoft", "waiting")
           if not r["problems"]]
    urepo.decide("microsoft", ids, "saved")
    c = repo.company("microsoft")
    b = Book(urepo.values("microsoft"), 6)
    s = b.structures()[0]
    fig = page.size_chart(b, s, c)
    assert [t.name for t in fig.data] == ["Agents and Infra",
                                          "Devices and Consumer"]
    assert list(fig.data[0].x)[-1] == "FY27 Q1" and len(fig.data[0].x) == 9
    lines = b.structures(s)[0]
    assert len(page.size_chart(b, lines, c).data) == 8
    assert len(page.growth_chart(b, lines, c).data[0].y) == 5
    text = str(page._table(NOW, "quarter", s, 0, "usd", "microsoft"))
    assert "$33.2bn" in text and "Product lines" in text
    assert "10-Q FY27 Q1" in text                      # the source link
    text = str(page._table(NOW, "year", s, 0, "usd", "microsoft"))
    assert "Growth, 12 m" in text and "$283.2bn" in text
    assert page.money(-7655) == "-$7.7bn" and page.money(372) == "$372m"
    from pages import companies_review as review
    assert review.panel() is not None and review.typing() is not None
    # more units than colours: the rest is one Other bar
    many = _book_of(("2026-10-29", _read("newmont")["rows"]))
    fig = page.size_chart(many, "All units", repo.company("newmont"))
    assert fig.data[-1].name == "Other (6)" and len(fig.data) == 8


# --- PDF and scripts -------------------------------------------------------------

def test_scripts_are_removed_and_pdf_needs_chrome(book, monkeypatch):  # noqa: F811
    import flask
    from core import company_files as files
    from core import company_pdf
    page = (b"<html><head><script src='/x.js'></script></head><body>Hi"
            b"<SCRIPT>bad()</SCRIPT> there</body></html>")
    doc = files.save("microsoft", NOW, "Report", "10-Q", page, "html", "sec")
    server = flask.Flask("t")
    files.register(server)
    web = server.test_client()
    shown = web.get(files.link(doc))
    assert b"script" not in shown.data.lower() and b"there" in shown.data
    assert "attachment" in web.get(f"{files.link(doc)}/save").headers[
        "Content-Disposition"]
    assert web.get(f"{files.link(doc)}/pdf").status_code == 404
    monkeypatch.setattr(company_pdf, "browser", lambda: None)
    with pytest.raises(RuntimeError, match="needs Google Chrome"):
        company_pdf.make(repo.document(doc))

    def fake(cmd, **_):
        out = next(a.split("=", 1)[1] for a in cmd if "print-to-pdf=" in a)
        Path(out).write_bytes(b"%PDF" + b"x" * 2000)
        return type("R", (), {"stderr": ""})
    monkeypatch.setattr(company_pdf, "browser", lambda: "chrome")
    monkeypatch.setattr(company_pdf.subprocess, "run", fake)
    company_pdf.make(repo.document(doc))
    got = web.get(f"{files.link(doc)}/pdf")
    assert got.data.startswith(b"%PDF")
    assert "microsoft_2026-09-30_10-q.pdf" in got.headers[
        "Content-Disposition"]
