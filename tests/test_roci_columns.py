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


def test_column_order():
    ids = [c["id"] for c in m.TABLE_COLUMNS]
    assert "qty" not in ids
    assert ids[2:6] == ["days_deployed", "avg_value", "peak_value", "value"]
    assert ids[6:10] == ["fx_pnl", "total_pnl", "period_return", "xirr"]
    for gone in ("realised", "unrealised", "roce_total", "roce_annualised"):
        assert gone not in ids


def test_header_tips_cover_real_columns():
    ids = {c["id"] for c in m.TABLE_COLUMNS}
    assert set(m.HEADER_TIPS) <= ids
