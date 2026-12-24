"""
Business units read from tables: Freeport, Shell, AstraZeneca and TSMC. Real
tables of the Q3 2026 documents, and the layouts of earlier years rebuilt
with their real figures. Nothing goes to the internet.

    python -m pytest tests/test_company_tables.py -q
"""
import gzip
from datetime import date
from pathlib import Path

import pytest

from core import company_tables as ct
from core import company_units as cu
from core.repo import companies as repo
from core.repo import company_units as urepo
from core.unit_history import PROFIT, REVENUE, TOTAL, Book
from importers import company_unit_tables as finder
from tests.test_companies import book  # noqa: F401

REAL = Path(__file__).parent / "fixtures" / "company_units"
NOW, BEFORE = "2026-09-30", "2025-09-30"


def _page(company):
    return gzip.decompress((REAL / f"{company}.html.gz").read_bytes()).decode()


def _book_of(*readings):
    return Book([{**r, "filed": filed, "reading": i + 1}
                 for i, (filed, rows) in enumerate(readings) for r in rows])


def _html(rows, spans=False):
    """A table; a None cell is blank."""
    return "<table>" + "".join("<tr>" + "".join(
        f"<td>{'' if c is None else c}</td>" for c in r) + "</tr>"
        for r in rows) + "</table>"


# --- the real documents of Q3 2026 -----------------------------------------------

def test_freeport():
    got = ct.freeport(_page("freeport"))
    assert got["problems"] == []
    b = _book_of(("2026-10-22", got["rows"]))
    s = b.structures()[0]
    v = {u: (b.value(s, u, REVENUE, NOW), b.value(s, u, PROFIT, NOW))
         for u in [*b.units(s), TOTAL]}
    assert v["US copper mines"] == (50 + 2487, 869)
    assert v["Indonesia"] == (1476, 616) and v["South America"] == (2003, 1014)
    assert v[TOTAL] == (7546, 2353) and len(v) == 7
    rest = next(r for r in b.table(s, NOW) if r["unit"] == "Not allocated")
    assert (rest["revenue"], rest["profit"]) == (767 - 3092, -223)
    assert b.value(s, "Indonesia", REVENUE, BEFORE) == 2675


def test_shell():
    got = ct.shell(_page("shell"))
    assert got["problems"] == []
    b = _book_of(("2026-10-29", got["rows"]))
    s = b.structures()[0]
    assert b.periods(s) == [NOW, "2026-06-30", "2026-03-31", BEFORE]
    earned = {u: b.value(s, u, PROFIT, NOW) for u in b.units(s)}
    assert earned == {"Integrated Gas": 3037, "Upstream": 3189,
                      "Marketing": 1164, "Chemicals and Products": 3855,
                      "Renewables and Energy Solutions": 289}
    assert b.value(s, "Upstream", REVENUE, NOW) == 1665 + 11784
    assert b.value(s, TOTAL, REVENUE, NOW) == 92848
    assert b.value(s, TOTAL, PROFIT, NOW) == 10814


def test_astrazeneca():
    got = ct.astrazeneca(_page("astrazeneca"))
    assert got["problems"] == [] and got["notes"] == []
    b = _book_of(("2026-10-30", got["rows"]))
    s = b.structures()[0]
    assert b.value(s, "Oncology", REVENUE, NOW) == 7765
    assert b.value(s, "Cardiovascular, Renal & Metabolism", ct.CER,
                   NOW) == -0.18
    assert b.value(s, TOTAL, REVENUE, NOW) == 16209
    lines = b.structures(s)
    assert lines == ["Therapy areas | Medicines, product revenue"]
    assert b.value(lines[0], "Tagrisso", REVENUE, NOW) == 2087
    assert b.value(lines[0], TOTAL, REVENUE, NOW) == 16173
    assert b.value(lines[0], "Datroway", ct.CER, NOW) is None        # ">3x"
    assert len(b.units(lines[0])) == 37


def test_tsmc_and_dollars():
    got = ct.tsmc(_page("tsmc"))
    assert got["problems"] == []
    b = _book_of(("2026-11-13", [*got["rows"], ct.usd_row(NOW, 46720.0)]))
    s = b.structures()[0]
    assert round(b.value(s, TOTAL, REVENUE, NOW)) == 1494243
    lines = b.structures(s)[0]
    assert round(b.value(lines, "2 nm", REVENUE, NOW)) == 103130
    assert round(b.value(lines, "90 nm and older", REVENUE, NOW)) == 49232
    usd = b.in_dollars(s, ct.USD)
    assert usd.periods(s) == [NOW]                 # no rate for a year before
    assert usd.value(s, TOTAL, REVENUE, NOW) == pytest.approx(46720)
    assert usd.value(s, "High Performance Computing", REVENUE,
                     NOW) == pytest.approx(31703, abs=1)
    assert ct.usd_revenue("<p>In US dollars, third quarter\n revenue was "
                          "$46.72 billion, which</p>") == 46720
    assert ct.usd_revenue("<p>nothing</p>") is None


# --- earlier layouts, with the figures of the time -----------------------------------

def _shell_2024():
    """Q3 2024: periods across, names in the middle, a % column."""
    head = [["Quarters", None, None, None, "$ million", None, "Nine months"],
            ["Q3 2024", "Q2 2024", "Q3 2023", None, None, None, "2024",
             "2023"]]
    outside = {"Integrated Gas": (9748, 9052, 8338, 27996, 27208),
               "Upstream": (1605, 1590, 1617, 4954, 5212),
               "Marketing": (30519, 32005, 35236, 92564, 98799),
               "Chemicals and Products": (22608, 24583, 22119, 70926, 72121),
               "Renewables and Energy Solutions": (6599, 7222, 9032, 21558,
                                                   34517),
               "Corporate": (10, 11, 7, 33, 31)}
    inside = {"Integrated Gas": (2131, 2157, 2472, 6691, 8946),
              "Upstream": (9618, 10102, 10277, 30008, 30282),
              "Marketing": (1235, 1363, 1456, 3953, 4056),
              "Chemicals and Products": (9564, 9849, 11942, 29725, 32653),
              "Renewables and Energy Solutions": (1131, 957, 894, 3093, 3140),
              "Corporate": ("—",) * 5}

    def row(name, v, pct=None):
        f = [x if isinstance(x, str) else f"({-x:,})" if x < 0 else f"{x:,}"
             for x in v]
        return [*f[:3], pct, name, "A", *f[3:]]
    rows = [*head, [None] * 4 + ["Third-party revenue"],
            *[row(k, v) for k, v in outside.items()],
            row("Total third-party revenue1",
                (71089, 74463, 76350, 218031, 237888)),
            [None] * 4 + ["Inter-segment revenue"],
            *[row(k, v) for k, v in inside.items()],
            [None] * 4 + ["CCS earnings"], row("Integrated Gas",
                                               (1, 1, 1, 1, 1))]
    earned = {"INTEGRATED GAS": (2871, 2675, 2528, 9225, 7441),
              "UPSTREAM": (2443, 2336, 2221, 6712, 6727),
              "MARKETING": (1182, 1082, 718, 3046, 2500),
              "CHEMICALS AND PRODUCTS": (463, 1085, 1463, 3163, 3695),
              "RENEWABLES AND ENERGY SOLUTIONS": (-162, -187, -51, -186, 583),
              "CORPORATE": (-643, -576, -519, -1588, -2266)}
    total = tuple(sum(v[i] for v in earned.values()) - 40 for i in range(5))
    tables = [_html([[title], *head, row("Segment earnings", (9,) * 5, "-8"),
                     row("Adjusted Earnings", v, "-22")])
              for title, v in earned.items()]
    tables.append(_html([["SUMMARY OF UNAUDITED RESULTS"], *head,
                         row("Adjusted Earnings", total, "-4")]))
    return "<div>".join([_html(rows), *tables]), total


def test_shell_before_2025():
    page, total = _shell_2024()
    got = ct.shell(page)
    assert got["problems"] == []
    b = _book_of(("2024-10-31", got["rows"]))
    s = b.structures()[0]
    assert b.periods(s) == ["2024-09-30", "2024-06-30", "2024-03-31",
                            "2023-09-30"]            # Q1 2024 worked out
    assert b.value(s, "Marketing", REVENUE, "2024-09-30") == 30519 + 1235
    assert b.value(s, "Renewables and Energy Solutions", PROFIT,
                   "2024-09-30") == -162
    assert b.value(s, TOTAL, REVENUE, "2023-09-30") == 76350
    assert b.value(s, TOTAL, PROFIT, "2024-06-30") == total[1]
    assert b.value(s, "Upstream", REVENUE, "2024-03-31") == \
        4954 + 30008 - (1605 + 9618) - (1590 + 10102)
    # the same units as in the newest report, so one unbroken series
    assert s == _book_of(("x", ct.shell(_page("shell"))["rows"])
                         ).structures()[0]


def test_astrazeneca_before_2025():
    """Q3 2024: V&I, medicines under their area, 'Total Revenue' basis."""
    head = [[None, "9M 2024", None, "% Change", None, "Q3 2024", None,
             "% Change", None],
            ["Total Revenue", "$m", "% Total", "Actual", "CER", "$m",
             "% Total", "Actual", "CER"]]
    areas = [("Oncology", 16009, 5569), ("BioPharmaceuticals: CVRM", 9379,
                                         3159),
             ("BioPharmaceuticals: R&I", 5750, 1959),
             ("BioPharmaceuticals: V&I", 811, 460),
             ("Rare Disease", 6391, 2148), ("Other Medicines", 843, 270)]

    def row(n, ytd, q, act="19", cer="22"):
        return [n, f"{ytd:,}", "41", act, cer, f"{q:,}", "41", act, cer]
    short = [*head[:1], [None, *head[1][1:]],
             *[row(n.split(": ")[-1], a, b) for n, a, b in areas],
             row("Total", 39182, 13565, "16", "(19)")]
    long = list(head)
    for n, a, b in areas:
        long.append(row(n, a, b))
        names = {"Oncology": ["Tagrisso", "Imfinzi", "Lynparza"],
                 "BioPharmaceuticals: CVRM": ["Farxiga", "Brilinta", "Crestor"],
                 "BioPharmaceuticals: V&I": ["Beyfortus", "Synagis",
                                             "Other V&I"]}.get(
            n, [f"{n[-4:]} {x}" for x in "abc"])
        for i, m in enumerate(names):
            long.append(row(f"-{m}", a - 300 if i == 0 else 150,
                            b - 80 if i == 0 else 40, "n/m", "n/m"))
    long.append(row("Total Revenue", 39182, 13565))
    got = ct.astrazeneca(_html(long) + _html(short))
    assert got["problems"] == [] and got["notes"] == []
    b = _book_of(("2024-11-12", got["rows"]))
    s = b.structures()[0]
    assert b.value(s, "Infectious Disease", REVENUE, "2024-09-30") == 460
    assert b.value(s, TOTAL, ct.CER, "2024-09-30") == -0.19
    lines = b.structures(s)[0]
    assert lines.endswith("total revenue")          # not joined with today's
    assert b.value(lines, "Farxiga", REVENUE, "2024-09-30") == 3079
    assert "Other infectious disease" in b.units(lines)


def test_tsmc_annual_report_in_millions():
    page = _html([["Years Ended December 31"], ["2023", "2024", "2025"],
                  ["Platform", "(In Millions)"],
                  ["High Performance Computing", "$ 934,768.6",
                   "$ 1,476,890.6", "$ 2,192,931.0"],
                  ["Smartphone", "814,914.3", "1,005,130.5", "1,110,816.4"],
                  ["Internet of Things", "161,916.5", "165,516.2",
                   "191,046.8"],
                  ["Automotive", "133,654.3", "139,323.1", "186,667.0"],
                  ["Digital Consumer Electronics", "46,999.8", "47,960.4",
                   "47,996.5"],
                  ["Others", "69,482.3", "59,486.9", "79,596.6"],
                  [None, "$ 2,161,735.8", "$ 2,894,307.7", "$ 3,809,054.3"]])
    year = ct.tsmc(page)
    assert year["problems"] == []
    nine = ct.tsmc(_page("tsmc"))["rows"]          # gives nine months of 2025
    b = _book_of(("2026-02-26", year["rows"]), ("2026-11-13", nine))
    s = b.structures()[0]
    cell = b.cell(s, "High Performance Computing", REVENUE, "2025-12-31")
    assert round(cell.value) == 2192931 - 1612971
    assert cell.status == "calculated"


def test_units_that_do_not_add_up_or_are_missing():
    page = _page("freeport").replace("7,546", "9,999")
    got = ct.freeport(page)
    assert any("against 9,999" in p for p in got["problems"])
    for name, read in ct.READERS.items():
        got = read("<html><table><tr><td>Nothing</td></tr></table></html>")
        assert got["rows"] == [] and got["problems"], name
    # medicines are an extra: wrong ones are left out, the areas stay
    page = _page("astrazeneca").replace("2,087", "9,087")
    got = ct.astrazeneca(page)
    assert got["problems"] == [] and "medicines" in got["notes"][0]
    assert not [r for r in got["rows"] if r["grp"] == "line"
                and r["period_end"] == NOW and r["months"] == 3]


def test_numbers_and_periods():
    assert ct.number("( 3,142 )") == -3142 and ct.number("$ 19") == 19
    assert ct.number("—") == 0 and ct.number("n/m") is None
    assert ct.number("+22") is None and ct.number("50%") is None
    assert ct._period("Nine Months Ended September 30, 2026") == (NOW, 9)
    assert ct._period("Year Ended December 31, 2025") == ("2025-12-31", 12)
    assert ct._period("Full year 2025") == ("2025-12-31", 12)
    assert ct._period("H1 2024") == ("2024-06-30", 6)
    assert ct._period("Third-party revenue") is None


# --- finding the documents -----------------------------------------------------------

class PageSec:
    """One TSMC quarter: the release on the day, the report a month later."""

    def __init__(self, report=True):
        self.asked, self.report = [], report
        self.files = {"r1": {"release.htm": b"<p>In US dollars, third quarter "
                             b"revenue was $46.72 billion, which</p>",
                             "slides.htm": b"x" * 500_000},
                      "r2": {"cover.htm": b"cover", "report.htm":
                             _page("tsmc").encode() + b" " * 200_000}}

    def get(self, url):
        self.asked.append(url)
        folder, name = url.rsplit("/", 2)[-2:]
        return self.files[folder][name]

    def json(self, url):
        self.asked.append(url)
        folder = url.rsplit("/", 2)[-2]
        return {"directory": {"item": [
            {"name": n, "size": str(len(d))}
            for n, d in self.files[folder].items()]}}


def _filing(acc, day, size=9):
    return {"form": "6-K", "filingDate": day, "accessionNumber": acc,
            "reportDate": "", "primaryDocument": "x.htm", "size": size}


def test_tsmc_waits_for_its_report(book):                       # noqa: F811
    c, day = repo.company("tsmc"), "2026-10-15"
    release, report = _filing("r1", day), _filing("r2", "2026-11-13", 5000)
    results, said = {NOW: [release]}, []
    sec = PageSec()
    args = (sec, c, 1046179)
    n, problems = finder.read_new(*args, [release], results, said.append,
                                  date(2026, 10, 20))
    assert (n, problems) == (0, []) and "not out yet" in said[-1]
    n, _ = finder.read_new(*args, [report, release], results, said.append,
                           date(2026, 11, 20))
    assert n == 1
    got = urepo.readings("tsmc", "waiting")[0]
    assert got["title"] == "Financial report Q3 2026"
    assert got["problems"] == [] and got["url"].endswith("r2/report.htm")
    assert not any(u.endswith("slides.htm") for u in sec.asked)
    b = Book(urepo.values("tsmc", [got["id"]]))
    assert b.value("Platforms", TOTAL, ct.USD, NOW) == 46720
    asked = len(sec.asked)
    assert finder.read_new(*args, [report, release], results, said.append,
                           date(2026, 11, 21)) == (0, [])
    assert len(sec.asked) == asked                               # done once


def test_saved_document_is_used_and_connection_trouble(book):   # noqa: F811
    from core import company_files as files
    c = repo.company("shell")
    files.save("shell", NOW, "Report", "Full results",
               _page("shell").encode(), "html", "sec",
               source_url="https://www.sec.gov/x/q3.htm",
               published="2026-10-29", accession="s1")

    class Broken(PageSec):
        def json(self, url):
            raise OSError("no route")
    results = {NOW: [_filing("s1", "2026-10-29")],
               BEFORE: [_filing("s0", "2025-10-30")]}
    n, problems = finder.read_new(Broken(), c, 1306965, [], results,
                                  lambda _t: None, date(2026, 12, 24))
    assert n == 1 and len(problems) == 1 and "Q3 2025" in problems[0]
    got = urepo.readings("shell", "waiting")[0]
    assert got["url"] == "https://www.sec.gov/x/q3.htm"
    assert finder.read_new(Broken(), repo.company("microsoft"), 1, [], results,
                           print, date(2026, 12, 24)) == (0, [])


def test_pages(book):                                           # noqa: F811
    from pages import companies_units as page
    rows = [*ct.tsmc(_page("tsmc"))["rows"], ct.usd_row(NOW, 46720.0)]
    urepo.add_reading("tsmc", "filing", "Financial report Q3 2026", NOW,
                      "2026-11-13", rows, state="saved")
    text = str(page._table(NOW, "quarter", "Platforms", 0, "usd", "tsmc"))
    assert "$31.7bn" in text and "NT$" not in text
    text = str(page._table(NOW, "quarter", "Platforms", 0, "own", "tsmc"))
    assert "NT$1,014.0bn" in text and "Wafer revenue" in text
    text = str(page._table(BEFORE, "quarter", "Platforms", 0, "usd", "tsmc"))
    assert "No US dollar figure" in text
    urepo.add_reading("astrazeneca", "filing", "Results Q3 2026", NOW,
                      "2026-10-30", ct.astrazeneca(_page("astrazeneca"))
                      ["rows"], state="saved")
    text = str(page._table(NOW, "quarter", "Therapy areas", 0, "usd",
                           "astrazeneca"))
    assert "Constant currency" in text and "Other (22)" in text
    assert "Etcamah" not in text and "All medicines" in text
    assert set(cu.LAYOUTS) == {c["id"] for c in repo.companies()}
    # a picker on the newest quarter moves on when a newer one is saved
    old = [{"label": "", "value": BEFORE}]
    assert page._periods("Platforms", 1, "tsmc", BEFORE, old)[1] == NOW
    old.insert(0, {"label": "", "value": NOW})
    assert page._periods("Platforms", 1, "tsmc", BEFORE, old)[1] == BEFORE
