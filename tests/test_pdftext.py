"""
PDF to text (core/pdftext.py, scripts/pdf_to_text.py) on a small committed
sample: tests/fixtures/factsheet_sample.pdf, four pages with a header and a
footer on each and a three-column table on page 2.

    python -m pytest tests/test_pdftext.py -q
"""
from pathlib import Path

import pytest

from core import pdftext as pt

SAMPLE = Path(__file__).parent / "fixtures" / "factsheet_sample.pdf"


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(pt.config, "PDF_TEXT_DIR", tmp_path)
    monkeypatch.setattr(pt, "keep_days", lambda: 7)
    return tmp_path


def test_convert_pages_tables_and_edges():
    got = pt.convert(SAMPLE)
    text = got["text"]
    assert got["pages_total"] == 4 and got["pages"] == [1, 2, 3, 4]
    assert got["tables"] == 1 and not got["scanned"]
    for n in range(1, 5):
        assert f"--- page {n} ---" in text
    assert ("| Holding | Country | Weight % |\n| --- | --- | --- |\n"
            "| NVIDIA Corp | US | 6.1 |") in text
    assert text.count("NVIDIA Corp") == 1          # table text not repeated
    assert "Factsheet November 2026" not in text   # header on every page
    assert "For professional investors only" not in text   # footer
    assert text.index("Top holdings") < text.index("| Holding") \
        < text.index("Holdings can change")        # reading order kept


def test_page_range_and_short_documents():
    got = pt.convert(SAMPLE, "2")
    assert got["pages"] == [2]
    assert "pages 2" not in got["text"]
    assert "page 2 of 4" in got["text"]
    assert "--- page 1 ---" not in got["text"]


def test_parse_pages():
    assert pt.parse_pages("", 4) == [1, 2, 3, 4]
    assert pt.parse_pages("1-2, 4", 4) == [1, 2, 4]
    assert pt.parse_pages("3-", 5) == [3, 4, 5]
    assert pt.parse_pages("3-1", 5) == [1, 2, 3]
    assert pt.parse_pages("2 2 9", 4) == [2]
    for bad in ("a", "1-3x", "9"):
        with pytest.raises(ValueError):
            pt.parse_pages(bad, 4)


def test_check_pages():
    for ok in ("", "  ", "1", "1-3, 7", "5-", "1,2,3", "1 2"):
        pt.check_pages(ok)
    for bad in ("a", "1-3x", "-3", "1;2"):
        with pytest.raises(ValueError):
            pt.check_pages(bad)


def test_ranges_text():
    assert pt._ranges([1, 2, 3, 7, 9, 10]) == "1-3, 7, 9-10"
    assert pt._ranges([4]) == "4"


def test_table_markdown():
    assert pt.table_markdown([["A", None, "B"], ["1", None, "x\ny"],
                              [None, None, None]]) == \
        "| A | B |\n| --- | --- |\n| 1 | x y |"
    assert pt.table_markdown([["only", "one row"]]) is None
    assert pt.table_markdown([["a"], ["b"]]) is None
    assert pt.table_markdown([]) is None


def test_stash_rejects_non_pdfs(store):
    with pytest.raises(ValueError):
        pt.stash("notes.txt", b"hello")
    pid = pt.stash("f.pdf", SAMPLE.read_bytes())
    assert pid == pt.pdf_id(SAMPLE.read_bytes())
    assert pt.waiting(pid) == (store / "incoming" / f"{pid}.pdf", "f.pdf")
    pt.discard(pid)
    assert pt.waiting(pid) is None
    assert pt.waiting("../../etc") is None


def test_convert_and_save_then_list(store):
    pid = pt.stash("Fund factsheet.pdf", SAMPLE.read_bytes())
    meta = pt.convert_and_save(pid, "2-3")
    assert meta["title"] == "Fund factsheet.pdf"
    assert meta["pages"] == "2-3" and meta["pages_total"] == 4
    assert meta["tables"] == 1 and meta["words"] > 10
    assert pt.waiting(pid) is None                 # the PDF is gone
    assert [m["id"] for m in pt.saved()] == [pid]
    assert pt.load_text(pid).startswith("# Fund factsheet.pdf")
    assert pt.delete(pid) and pt.saved() == []


def test_script_from_files(store, capsys, tmp_path):
    import scripts.pdf_to_text as mod
    other = tmp_path / "x.pdf"
    other.write_bytes(b"not really a pdf")
    assert mod.main([str(SAMPLE), str(other), "--pages", "1-2"]) == 1
    out = capsys.readouterr().out
    assert "factsheet_sample.pdf: saved pages 1-2 of 4, 1 table(s)" in out
    assert "is not a PDF" in out
    assert out.strip().splitlines()[-1] == "== finished failed"
    assert len(pt.saved()) == 1


def test_script_by_id(store, capsys):
    import scripts.pdf_to_text as mod
    pid = pt.stash("a.pdf", SAMPLE.read_bytes())
    assert mod.main([pid]) == 0
    assert capsys.readouterr().out.strip().endswith("== finished ok")
    assert pt.exists(pid)


def test_scan_is_reported(store, monkeypatch):
    monkeypatch.setattr(pt, "_page_items", lambda page: [])
    got = pt.convert(SAMPLE)
    assert got["scanned"]
    assert "little or no text layer" in got["text"]
    assert got["text"].count("_(no text)_") == 4


def test_purge_drops_stale_uploads(store):
    import os
    import time
    pid = pt.stash("old.pdf", SAMPLE.read_bytes())
    old = time.time() - 9 * 86400
    for f in (store / "incoming").iterdir():
        os.utime(f, (old, old))
    pt.purge(7)
    assert pt.waiting(pid) is None
