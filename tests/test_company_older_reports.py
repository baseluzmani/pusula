"""
AstraZeneca's reports of Q1 and Q4 2024: the periods stand in a small table
of their own above the figures. Real rows, layout rebuilt from the filings.
Also: reading a report again once its reader has learned the layout.

    python -m pytest tests/test_company_older_reports.py -q
"""
from datetime import date

import pytest

from core import company_figures as cf
from core import company_tables as ct
from core.repo import companies as repo
from core.repo import company_units as urepo
from core.unit_history import REVENUE, TOTAL, Book
from importers import company_figures as figure_reader
from importers import company_unit_tables as finder
from tests.test_companies import book  # noqa: F401
from tests.test_company_tables import _filing, _html

Q1, Q4 = "2024-03-31", "2024-12-31"
Q1_AREAS = """Oncology 5,108 40 23 26
Biopharmaceuticals 5,178 41 14 16
CVRM 3,060 24 20 23
R&I 1,886 15 15 17
V&I 232 2 (35) (34)
Rare Disease 2,096 17 12 16
Other Medicines 297 2 (7) -
Total 12,679 100 17 19"""
Q1_MEDICINES = """Oncology 5,108 40 23 26
- Tagrisso 1,595 13 12 15
- Imfinzi 1,113 9 29 33
- Calquence 718 6 35 35
- Lynparza 705 6 8 11
- Enhertu 461 4 79 79
- Zoladex 285 2 21 28
- Imjudo 62 - 66 70
- Truqap 50 - n/m n/m
- Orpathys 12 - 43 49
- Other Oncology 107 1 (24) (19)
BioPharmaceuticals: CVRM 3,060 24 20 23
- Farxiga 1,892 15 43 45
- Brilinta 323 3 (3) (1)
- Crestor 297 2 (3) 2
- Seloken/Toprol-XL 165 1 (8) (2)
- Lokelma 114 1 16 19
- roxadustat 77 1 24 28
- Andexxa 47 - 6 6
- Wainua 5 - n/m n/m
- Other CVRM 141 1 (33) (31)
BioPharmaceuticals: R&I 1,886 15 15 17
- Symbicort 769 6 12 14
- Fasenra 358 3 6 6
- Pulmicort 224 2 1 5
- Breztri 219 2 52 54
- Tezspire 120 1 >2x >2x
- Saphnelo 91 1 94 95
- Airsupra 7 - n/m n/m
- Other R&I 98 1 (30) (29)
BioPharmaceuticals: V&I 232 2 (35) (34)
- Synagis 171 1 (13) (13)
- Beyfortus 46 - n/m n/m
- FluMist 7 - >2x >2x
- COVID-19 mAbs 2 - (99) (99)
- Other V&I 6 - (79) (80)
Rare Disease 2,096 17 12 16
- Ultomiris 859 7 32 34
- Soliris 739 6 (11) (8)
- Strensiq 313 2 20 21
- Koselugo 132 1 68 82
- Kanuma 53 - 32 35
Other Medicines 297 2 (7) -
- Nexium 243 2 (2) 7
- Others 54 - (25) (23)
Total Medicines 12,679 100 17 19"""
Q4_AREAS = """Oncology 22,353 41 21 24 6,344 43 27 29
Biopharmaceuticals 21,855 40 19 21 5,916 40 23 24
CVRM 12,517 23 18 20 3,138 21 16 17
R&I 7,876 15 23 25 2,127 14 27 28
V&I 1,462 3 8 8 651 4 58 55
Rare Disease 8,768 16 13 16 2,377 16 21 22
Other Medicines 1,097 2 (9) (5) 254 2 (7) (6)
Total 54,073 100 18 21 14,891 100 24 25"""
Q4_MEDICINES = """Oncology 22,353 41 21 24 6,344 43 27 29
- Tagrisso 6,580 12 13 16 1,703 11 20 21
- Imfinzi 4,717 9 17 21 1,254 8 16 18
- Calquence 3,129 6 24 25 808 5 20 20
- Lynparza 3,672 7 20 22 1,444 10 46 47
- Enhertu 1,982 4 54 58 540 4 48 54
- Zoladex 1,097 2 11 17 252 2 (4) (1)
- Imjudo 281 1 29 31 73 - 27 28
- Truqap 430 1 >10x >10x 163 1 >10x >10x
- Orpathys 46 - - 2 10 - (15) (16)
- Other Oncology 419 1 (19) (14) 97 1 (25) (22)
BioPharmaceuticals: CVRM 12,517 23 18 20 3,138 21 16 17
- Farxiga 7,717 14 29 31 1,938 13 21 22
- Brilinta 1,333 2 1 2 341 2 4 4
- Crestor 1,155 2 4 8 261 2 5 6
- Lokelma 542 1 32 34 150 1 35 35
- Seloken/Toprol-XL 606 1 (5) - 140 1 (3) 1
- roxadustat 336 1 22 23 75 1 17 14
- Andexxa 219 - 20 22 59 - 11 11
- Wainua 85 - n/m n/m 42 - n/m n/m
- Other CVRM 524 1 (24) (22) 132 1 (9) (7)
BioPharmaceuticals: R&I 7,876 15 23 25 2,127 14 27 28
- Symbicort 2,879 5 22 25 684 5 31 33
- Fasenra 1,689 3 9 9 471 3 12 12
- Breztri 978 2 44 46 257 2 29 29
- Pulmicort 682 1 (4) (1) 164 1 (25) (23)
- Tezspire 684 1 98 99 213 1 86 85
- Saphnelo 474 1 69 70 147 1 65 65
- Airsupra 66 - >10x >10x 25 - >10x >10x
- Other R&I 424 1 (10) (9) 166 1 50 50
BioPharmaceuticals: V&I 1,462 3 8 8 651 4 58 55
- Beyfortus 722 1 >2x >2x 403 3 >3x >3x
- Synagis 447 1 (18) (14) 101 1 (38) (36)
- COVID-19 mAbs 31 - (90) (90) - - (96) (93)
- FluMist 258 - 14 10 149 1 7 3
- Other V&I 4 - (68) (68) (2) - (86) (88)
Rare Disease 8,768 16 13 16 2,377 16 21 22
- Ultomiris 3,924 7 32 34 1,089 7 32 33
- Soliris 2,588 5 (18) (14) 543 4 (24) (22)
- Strensiq 1,416 3 23 24 420 3 38 37
- Koselugo 631 1 91 96 265 2 >3x >3x
- Kanuma 209 - 22 24 60 - 47 48
Other Medicines 1,097 2 (9) (5) 254 2 (7) (6)
- Nexium 886 2 (8) (2) 201 1 (6) (4)
- Others 211 - (16) (14) 53 - (13) (13)
Total 54,073 100 18 21 14,891 100 24 25"""


def _lines(text, n):
    """The lines as table rows: a name, a blank cell, ``n`` figures."""
    out = []
    for line in text.splitlines():
        words = line.split()
        out.append([" ".join(words[:-n]), None, *words[-n:]])
    return out


def _units_page(areas, medicines, periods):
    n = 4 * len(periods)
    head = [None, None] + ["$m", "% Total", "Actual", "CER"] * len(periods)
    strip = _html([[None, None, *periods]]) + \
        _html([[None, None, None] + ["% Change"] * len(periods)])
    other = _html([["Region", *periods], ["US", "5,124"]])
    return "<div>".join([
        other, strip, _html([["Total Revenue", *head[1:]],
                             *_lines(medicines, n)]),
        strip, _html([head, *_lines(areas, n)])])


def _quarter(page, period):
    got = ct.astrazeneca(page)
    assert got["problems"] == [] and got["notes"] == []
    b = Book([{**r, "filed": "2025-02-06", "reading": 1}
              for r in got["rows"]])
    s = b.structures()[0]
    return b, s, {u: b.value(s, u, REVENUE, period) for u in b.units(s)}


def test_units_with_the_period_above_the_table():
    page = _units_page(Q1_AREAS, Q1_MEDICINES, ["Q1 2024"])
    b, s, units = _quarter(page, Q1)
    assert units == {
        "Oncology": 5108, "Cardiovascular, Renal & Metabolism": 3060,
        "Respiratory & Immunology": 1886, "Infectious Disease": 232,
        "Rare Disease": 2096, "Other Medicines": 297}
    assert b.value(s, TOTAL, REVENUE, Q1) == 12679 == sum(units.values())
    assert b.value(s, "Oncology", ct.CER, Q1) == .26
    lines = b.structures(s)[0]
    assert b.value(lines, "Farxiga", REVENUE, Q1) == 1892    # Total Medicines

    page = _units_page(Q4_AREAS, Q4_MEDICINES, ["FY 2024", "Q4 2024"])
    b, s, units = _quarter(page, Q4)
    assert sum(units.values()) == 14891 == b.value(s, TOTAL, REVENUE, Q4)
    assert units["Infectious Disease"] == 651
    assert b.value(s, TOTAL, ct.CER, Q4) == .25
    assert b.structures(s) == [lines]                 # one unbroken series
    assert b.value(lines, "Tagrisso", REVENUE, Q4) == 1703


def test_no_heading_is_made_up():
    page = _units_page(Q1_AREAS, Q1_MEDICINES, ["Q1 2024"])
    # no strip, or one that holds figures: the period stays unknown
    bare = page.replace("Q1 2024", "")
    assert ct.astrazeneca(bare)["rows"] == []
    table = _html([["x", None, "$m"], ["Oncology", None, "5"]])
    figures = _html([["Q1 2024"], ["US", "5,124"]])
    assert ct.grids(figures + table, "Oncology", strips=True) == \
        ct.grids(table, "Oncology")


INCOME = """Total Revenue 12,679 10,879
Operating profit 3,115 2,549
Finance income 111 78
Finance expense (413) (365)
Profit before tax 2,800 2,262
Taxation (620) (458)
Profit for the period 2,180 1,804"""
CASH = """Profit before tax 2,800 2,262
Depreciation, amortisation and impairment 1,255 1,502
Net cash inflow from operating activities 2,486 3,133
Purchase of property, plant and equipment (417) (247)
Dividends paid (3,033) (3,047)"""


@pytest.mark.parametrize("words,months,wide", [
    ("quarter ended 31 March", 3, False), ("quarter ended 31 March", 3, True),
    ("twelve months ended 31 March", 12, False)])
def test_statements_with_the_period_above_the_table(words, months, wide):
    head = [[f"For the {words}", None, "2024", "2023"],
            [None, None, "$m", "$m"]]
    strip = _html(head)
    if wide:                        # the strip's cells do not line up
        strip = strip.replace("<td>2024", "<td></td><td></td><td>2024")
    income = _html([*head, *_lines(INCOME, 2), ["Profit attributable to:"],
                    ["Owners of the Parent", None, "2,179", "1,803"],
                    ["Diluted earnings per $0.25 Ordinary Share", None,
                     "$1.40", "$1.16"]])
    cash = _html([["Cash flows from operating activities"],
                  *_lines(CASH, 2)])
    got = {(r["unit"], r["period_end"]): (r["months"], r["value"])
           for r in cf.astrazeneca(income + strip + cash)["rows"]}
    want = {"revenue": 12679, "op_profit": 3115, "interest": 413, "tax": 620,
            "net_income": 2179, "eps": 1.40, "op_cash": 2486, "capex": 417,
            "da": 1255, "dividends": 3033}
    for name, value in want.items():
        assert got[(name, Q1)] == (months, value), name
    assert got[("op_cash", "2023-03-31")] == (months, 3133)


class Sec:
    """One results filing with one page."""

    def __init__(self, page):
        self.page, self.asked = page.encode() + b" " * 200_000, 0

    def get(self, _url):
        self.asked += 1
        return self.page

    def json(self, _url):
        return {"directory": {"item": [
            {"name": "a9413l.htm", "size": str(len(self.page))}]}}


def test_a_report_is_read_again_when_the_reader_has_learned(
        book, monkeypatch):                                    # noqa: F811
    c, results = repo.company("astrazeneca"), {Q1: [_filing(
        "a1", "2024-04-25")]}

    def check(page):
        sec = Sec(page)
        finder.read_new(sec, c, 901832, [], results, lambda _t: None,
                        date(2026, 12, 24))
        return sec.asked
    page = _units_page(Q1_AREAS, Q1_MEDICINES, ["Q1 2024"])
    monkeypatch.setattr(ct, "CHANGED", "2000-01-01T00:00:00")
    assert check(page.replace("Q1 2024", "")) == 1
    old = urepo.readings(c["id"], "waiting")[0]
    assert old["problems"] == ["no unit table recognised"]
    assert old["url"].endswith("a9413l.htm")          # it can be opened
    from pages.companies_review import UNITS, _option
    assert old["url"] in str(_option(old, UNITS))
    assert check(page) == 0                           # nothing learned
    monkeypatch.setattr(ct, "CHANGED", "2099-01-01T00:00:00")
    assert check(page) == 1
    got = urepo.readings(c["id"], "waiting")
    assert len(got) == 1 and got[0]["problems"] == []
    assert check(page) == 0                           # right now, so kept
    # figures go the same way; what was discarded is left alone
    cash = _html([["none"]])
    for ref, state in (("figures x", "waiting"), ("figures y", "discarded"),
                       ("figures z", "saved")):
        urepo.add_reading(c["id"], "figures", "t", Q1, "2024-04-25", [],
                          ref=ref, problems=["not found"], state=state)
    assert urepo.to_read_again(c["id"], "2099") == {"figures x", "figures z"}
    figure_reader._keep(c, cf.astrazeneca(cash), "t", Q1, "2024-04-25",
                        "figures x", None)
    assert len(urepo.readings(c["id"], "waiting", urepo.FIGURES)) == 1


# --- what the check of 24 December showed --------------------------------------

def test_a_saved_report_can_be_read_again(book, monkeypatch):      # noqa: F811
    """It stopped the check: 'UNIQUE constraint failed: co_reading.ref'."""
    c = repo.company("astrazeneca")
    page = _units_page(Q1_AREAS, Q1_MEDICINES, ["Q1 2024"])
    results = {Q1: [_filing("a1", "2024-04-25")]}
    said = []

    def check(text):
        for reader in (finder, figure_reader):
            _n, problems = reader.read_new(
                Sec(text), c, 901832, [], results, said.append,
                date(2026, 12, 24))
            assert problems == []

    def total():
        b = Book(urepo.values(c["id"]))
        return b.value(ct.AZN_STRUCTURE, TOTAL, REVENUE, Q1)
    rows = ct.astrazeneca(page)["rows"]
    for source, ref in (("filing", "results"), ("figures", "figures")):
        old = [{**r, "value": 1.0} for r in rows] if source == "filing" \
            else [cf.row("revenue", Q1, 3, 1.0)]
        urepo.add_reading(c["id"], source, "old", Q1, "2024-04-25", old,
                          ref=f"{ref} {Q1}", structure="x",
                          problems=["not found: x"], state="saved")
    monkeypatch.setattr(ct, "CHANGED", "2099")
    check(page)
    waiting = urepo.readings(c["id"], "waiting")
    assert len(waiting) == 1 and total() == 1.0       # the old one still counts
    urepo.decide(c["id"], [waiting[0]["id"]], "saved")
    assert total() == 12679                           # now the new one
    # read again without a change: nothing to confirm, and not a third time
    db = urepo.db
    db.execute("""UPDATE co_reading SET problems = '["x"]' WHERE ref = ?""",
               (f"results {Q1}",))
    said.clear()
    finder.read_new(Sec(page), c, 901832, [], results, said.append,
                    date(2026, 12, 24))
    assert any("as saved before" in s for s in said)
    assert urepo.readings(c["id"], "waiting") == []
    monkeypatch.setattr(ct, "CHANGED", "2026-12-24T00:00:00")
    assert urepo.to_read_again(c["id"], ct.CHANGED) == set()


SHELL_Q1 = {"SUMMARY OF UNAUDITED RESULTS": (5577, 3661, 7734),
            "PERFORMANCE BY SEGMENT INTEGRATED GAS": (2483, 2165, 3680),
            "UPSTREAM": (2337, 1682, 1933), "MARKETING": (900, 839, 781),
            "CHEMICALS AND PRODUCTS": (449, -229, 1615),
            "RENEWABLES AND ENERGY SOLUTIONS": (-42, -311, 163),
            "CORPORATE": (-457, -380, -368)}


def test_shell_with_the_segment_named_above_the_table():
    """Q1 2025: so profit by segment was missing in nine quarters."""
    head = [["Quarters", "", "", "", "$ million"],
            ["Q1 2025", "Q4 2024", "Q1 2024", "%¹", "", "Reference"]]
    page = ""
    for title, values in SHELL_Q1.items():
        cells = [f"({-v})" if v < 0 else f"{v:,}" for v in values]
        page += f"<div style='x'><span>{title}</span></div><div>" + _html([
            *head, ["9", "9", "9", "+1", "Income/(loss) for the period", ""],
            [*cells, "+7", "Adjusted Earnings", "A"],
            ["1", "1", "1", "", "Adjusted EBITDA", "A"]]) + "</div>" \
            "<div>Quarter analysis: Integrated Gas was higher.</div>"
    got = ct.shell(page)
    assert got["problems"] == ["no revenue by unit found in this document"]
    b = Book([{**r, "filed": "2025-05-02", "reading": 1}
              for r in got["rows"]])
    s = ct.SHELL_STRUCTURE
    for i, period in enumerate(("2025-03-31", "2024-12-31", Q1)):
        for unit, title in (("Integrated Gas", "PERFORMANCE BY SEGMENT "
                             "INTEGRATED GAS"), ("Upstream", "UPSTREAM"),
                            ("Chemicals and Products",
                             "CHEMICALS AND PRODUCTS"), (TOTAL, "SUMMARY OF "
                             "UNAUDITED RESULTS")):
            assert b.value(s, unit, "profit", period) == SHELL_Q1[title][i]


def _figures(got):
    return {(r["unit"], r["period_end"], r["months"]): r["value"]
            for r in got["rows"]}


def test_astrazeneca_q1_2025_headings():
    head = [[None, "Q1 2025 $m", "Q1 2024 $m"]]
    income = _html([*head, ["Total Revenue", "13,588", "12,679"],
                    ["Operating profit", "3,674", "3,115"],
                    ["Finance expense", "(349)", "(413)"],
                    ["Profit before tax", "3,402", "2,800"],
                    ["Taxation", "(481)", "(620)"],
                    ["Profit attributable to:"],
                    ["Owners of the Parent", "2,916", "2,179"],
                    ["Diluted earnings per $0.25 Ordinary Share", "$1.87",
                     "$1.40"]])
    cash = _html([*head, ["Profit before tax", "3,402", "2,800"],
                  ["Depreciation, amortisation and impairment", "1,284",
                   "1,255"],
                  ["Net cash inflow from operating activities", "3,713",
                   "2,486"], ["Purchase of property, plant and equipment",
                              "(1)", "(417)"],
                  ["Dividends paid", "(1)", "(3,033)"]])
    v = _figures(cf.astrazeneca(income + cash))
    now = "2025-03-31"
    assert (v["revenue", now, 3], v["op_profit", now, 3],
            v["net_income", now, 3], v["eps", now, 3], v["op_cash", now, 3]) \
        == (13588, 3674, 2916, 1.87, 3713)
    assert v["revenue", Q1, 3] == 12679


def test_astrazeneca_equity_without_a_name():
    v = _figures(cf.astrazeneca(_html([
        [None, "At 31 Dec 2024", "At 31 Dec 2023"], [None, "$m", "$m"],
        ["Total assets", "104,035", "101,119"],
        ["Interest-bearing loans and borrowings", "(2,007)", "(5,129)"],
        ["Net assets", "40,871", "39,166"],
        ["Retained earnings", "3,160", "1,502"], [None, "40,786", "39,143"],
        ["Non-controlling interests", "85", "23"],
        ["Total equity", "40,871", "39,166"]])))
    assert v["equity", Q4, 0] == 40786 and v["minority", Q4, 0] == 85
    assert v["equity", "2023-12-31", 0] == 39143


def test_tsmc_year_end_report():
    """The statements say only '2025 | 2024'; the cover says it is a year."""
    head = [[None, "2025", None, "2024", None],
            [None, "Amount", "%", "Amount", "%"]]
    cover = "<p>Consolidated Financial Statements for the</p><p>Years Ended " \
            "December 31, 2025</p> and 2024"
    body = _html([*head, ["NET REVENUE (Notes 5, 21, 33 and 39)",
                          "$ 3,809,054,272", "100", "$ 2,894,307,699", "100"],
                  ["INCOME FROM OPERATIONS (Note 39)", "1,936,091,677", "51",
                   "1,322,053,050", "46"],
                  ["INCOME TAX EXPENSE", "1", "-", "1", "-"]]) + _html(
        [[None, "2025", "2024"], ["CASH FLOWS FROM OPERATING ACTIVITIES"],
         ["Depreciation expense", "679,683,958", "653,610,486"],
         ["Net cash generated by operating activities", "2,274,975,625",
          "1,826,177,068"]])
    v = _figures(cf.tsmc(cover + body))
    year = "2025-12-31"
    assert v["revenue", year, 12] == pytest.approx(3809054.272)
    assert v["op_profit", Q4, 12] == pytest.approx(1322053.05)
    assert v["op_cash", year, 12] == pytest.approx(2274975.625)
    quarterly = cover.replace("Years Ended December 31",
                              "Nine Months Ended September 30")
    assert cf.tsmc(quarterly + body)["rows"] == []     # no guess
