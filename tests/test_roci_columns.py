"""P&L ROCI table layout: group dividers line up with the header groups."""
from pages import pnl_analysis as m


def test_group_starts_match_columns():
    starts, prev = [], None
    for c in m.TABLE_COLUMNS:
        group = c["name"][0]
        if group and group != prev:
            starts.append(c["id"])
        prev = group
    assert starts == m.GROUP_STARTS


def test_no_qty_and_current_after_peak():
    ids = [c["id"] for c in m.TABLE_COLUMNS]
    assert "qty" not in ids
    assert ids.index("current_capital") == ids.index("peak_capital") + 1


def test_header_tips_cover_real_columns():
    ids = {c["id"] for c in m.TABLE_COLUMNS}
    assert set(m.HEADER_TIPS) <= ids
