"""
Data for the ETF -> Day estimate tab: which funds are estimated, what they
hold, and the prices that move them. No Dash, no arithmetic beyond shaping -
core/fundest.py does the estimating.

Two small tables, created on first use. SEMI and the HSBC composites are
seeded once, while the targets table is empty; the futures baskets in
BASKETS are added at start-up whenever their target row is missing, so a
basket added in a later release appears without touching existing rows. To
hide a basket, set active = 0 rather than deleting its row (a deleted row
comes back with the default weights).

    etf_est_targets   one row per estimated fund
        target            selection key, as funds.holdings_for takes it -
                          ETF:YF:SEMI.L, COMPOSITE:HSBC_SHARIA - or
                          BASKET:<name> for a fund priced from a basket
        label             shown on the page
        kind              'holdings' (look-through) or 'basket'
        actual_fund_id    the fund's own price series, for the backtest
        residual_fund_id  optional proxy for the weight the holdings do not
                          cover. Empty = the covered names are scaled up.
        hedged            1 = judge the fund before FX (a GBP-hedged class)
        sort_order, active

    etf_est_basket    target, fund_id, weight (percent), label, as_of
        Components of a 'basket' target: a swap-based commodity ETF/ETC with
        no holdings, estimated from Yahoo front-month futures.
        For a 'holdings' target the same rows are its index slices: the
        country / region split from the fund's factsheet, each priced with a
        live Yahoo index (fund_id CASH = a cash slice that does not move).
        A holdings target with slices is estimated from them (the index
        method); its holdings only explain the day. INDEX_SEEDS fills them
        once for a target that has none.
          UC14  UBS CMCI Composite, approximate sector weights
          AIGA  WisdomTree Agriculture = Bloomberg Agriculture Subindex,
                WisdomTree's published benchmark weights
        Edit the weights here; the backtest on the page shows how well each
        basket tracks the product's own price.
"""

from __future__ import annotations

import pandas as pd

from core import db
from core.repo import funds as funds_repo

# UBS CMCI Composite, approximated with Yahoo front-month futures. Sector
# targets: energy ~37, agriculture ~28, industrial metals ~25, precious ~6,
# livestock ~4. Copper stands in for the whole industrial-metals sector
# (aluminium, zinc, nickel and lead have no reliable Yahoo future).
UC14_BASKET = [
    ("YF:BZ=F", 13.0), ("YF:CL=F", 12.0), ("YF:NG=F", 6.0),
    ("YF:HO=F", 3.0), ("YF:RB=F", 3.0),
    ("YF:HG=F", 25.0),
    ("YF:GC=F", 5.0), ("YF:SI=F", 1.0),
    ("YF:ZS=F", 7.0), ("YF:ZC=F", 6.0), ("YF:ZW=F", 5.0), ("YF:SB=F", 3.0),
    ("YF:KC=F", 2.0), ("YF:CT=F", 2.0), ("YF:ZM=F", 1.5), ("YF:ZL=F", 1.5),
    ("YF:LE=F", 2.5), ("YF:HE=F", 1.5),
]

# WisdomTree Agriculture (AIGA.L / AGAP.L) tracks the Bloomberg Commodity
# Agriculture Subindex 4W TR. Weights are WisdomTree's benchmark composition
# as of 3 Jul 2026; BCOM resets to target weights each January and drifts
# with prices in between. Front-month futures stand in for BCOM's contracts.
AIGA_BASKET = [
    ("YF:ZS=F", 19.42), ("YF:ZC=F", 15.18), ("YF:ZL=F", 15.13),
    ("YF:ZM=F", 9.67), ("YF:KC=F", 9.46), ("YF:ZW=F", 9.06),
    ("YF:SB=F", 8.39), ("YF:KE=F", 6.14), ("YF:CT=F", 5.17),
    ("YF:CC=F", 2.37),
]

# Futures baskets: target -> (label, actual price series, sort order, rows).
BASKETS = {
    "BASKET:UC14": ("UC14 - UBS CMCI Composite (futures basket)",
                    "YF:UC14.L", 90, UC14_BASKET),
    "BASKET:AIGA": ("AIGA - WisdomTree Agriculture (futures basket)",
                    "YF:AIGA.L", 91, AIGA_BASKET),
}

# Index slices for the HSBC pension funds: country / region weights from the
# WTW factsheets as at 30 Sep 2026, each priced with a live Yahoo index.
# Slices a factsheet lists as "Other" are left out, so the rest share their
# weight. Re-pin from each quarter's factsheets (Data -> ETF targets).
#   EM: the factsheet gives regions only. Asia is split by MSCI EM's own
#   country weights (31 Aug 2026: Taiwan 27.44, Korea 20.84, China 20.62,
#   India 11.25), Latin America 2/3 Brazil, 1/3 Mexico, emerging Europe by
#   MSCI EM's Poland / Greece / Turkey weights.
#   Japan: 1306.T is the TOPIX ETF in Tokyo - TOPIX is cap-weighted like
#   FTSE Japan and trades live; ^N225 is price-weighted.
#   Sharia: SPUS tracks the S&P 500 Shariah (industry exclusions) live.
INDEX_AS_OF = "2026-09-30"
INDEX_SEEDS = {
    "COMPOSITE:HSBC_ASIA_PAC": [
        ("Korea", "YF:^KS11", 51.91), ("Australia", "YF:^AXJO", 30.49),
        ("Hong Kong", "YF:^HSI", 9.18), ("Singapore", "YF:^STI", 7.47),
        ("New Zealand", "YF:^NZ50", 0.95)],
    "COMPOSITE:HSBC_JAPAN": [
        ("Japan (TOPIX)", "YF:1306.T", 100.0)],
    "COMPOSITE:HSBC_EM": [
        ("Taiwan", "YF:^TWII", 26.26), ("Korea", "YF:^KS11", 19.95),
        ("China", "YF:^HSI", 19.74), ("India", "YF:^NSEI", 10.77),
        ("Brazil", "YF:^BVSP", 8.26), ("Mexico", "YF:^MXX", 4.13),
        ("Poland", "YF:WIG20.WA", 2.73), ("Greece", "YF:GD.AT", 1.49),
        ("Turkey", "YF:XU100.IS", 0.99),
        ("South Africa", "YF:^J203.JO", 3.50),
        ("Saudi Arabia", "YF:^TASI.SR", 1.00), ("Cash", "CASH", 1.19)],
    "COMPOSITE:HSBC_SHARIA": [
        ("North America (S&P 500 Shariah)", "YF:SPUS", 78.27),
        ("Asia Pacific ex Japan", "YF:^TWII", 6.39),
        ("Europe ex UK", "YF:^STOXX50E", 5.71),
        ("Japan (TOPIX)", "YF:1306.T", 3.68), ("UK", "YF:^FTSE", 2.20),
        ("Cash", "CASH", 0.58)],
    "COMPOSITE:HSBC_EUROPE": [
        ("France", "YF:^FCHI", 18.49), ("Switzerland", "YF:^SSMI", 18.31),
        ("Germany", "YF:^GDAXI", 17.18), ("Netherlands", "YF:^AEX", 11.24),
        ("Spain", "YF:^IBEX", 8.13), ("Italy", "YF:FTSEMIB.MI", 6.96),
        ("Sweden", "YF:^OMX", 6.60), ("Denmark", "YF:^OMXC25", 3.10),
        ("Finland", "YF:^OMXH25", 2.35)],
    "COMPOSITE:HSBC_UK_PASSIVE": [("UK (FTSE All-Share)", "YF:^FTAS", 100.0)],
    "COMPOSITE:HSBC_UK_ACTIVE": [("UK (FTSE All-Share)", "YF:^FTAS", 100.0)],
}

# Names for new futures rows. Yahoo's own carry the contract month
# ("Corn Futures,Dec-2026"), which is stale after the first roll.
FUTURE_NAMES = {
    "YF:BZ=F": "Brent crude (front month)", "YF:CL=F": "WTI crude (front month)",
    "YF:NG=F": "Natural gas (front month)", "YF:HO=F": "Heating oil (front month)",
    "YF:RB=F": "RBOB gasoline (front month)", "YF:HG=F": "Copper (front month)",
    "YF:GC=F": "Gold (front month)", "YF:SI=F": "Silver (front month)",
    "YF:ZS=F": "Soybeans (front month)", "YF:ZC=F": "Corn (front month)",
    "YF:ZW=F": "Wheat (front month)", "YF:SB=F": "Sugar No.11 (front month)",
    "YF:KC=F": "Coffee (front month)", "YF:CT=F": "Cotton (front month)",
    "YF:ZM=F": "Soybean meal (front month)", "YF:ZL=F": "Soybean oil (front month)",
    "YF:LE=F": "Live cattle (front month)", "YF:HE=F": "Lean hogs (front month)",
    "YF:KE=F": "KC HRW wheat (front month)", "YF:CC=F": "Cocoa (front month)",
}

_DDL = """
CREATE TABLE IF NOT EXISTS etf_est_targets (
    target            TEXT PRIMARY KEY,
    label             TEXT NOT NULL,
    kind              TEXT NOT NULL DEFAULT 'holdings',
    actual_fund_id    TEXT,
    residual_fund_id  TEXT,
    hedged            INTEGER NOT NULL DEFAULT 0,
    sort_order        INTEGER NOT NULL DEFAULT 50,
    active            INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS etf_est_basket (
    target    TEXT NOT NULL,
    fund_id   TEXT NOT NULL,
    weight    REAL NOT NULL,
    PRIMARY KEY (target, fund_id)
);
"""

_ready = False
CASH = "CASH"


def ensure_tables() -> None:
    """Create the two tables, seed SEMI and the composites while the targets
    table is empty, and add any default basket whose target row is missing.
    Existing rows are never changed."""
    global _ready
    if _ready:
        return
    with db.get_conn() as conn:
        conn.executescript(_DDL)
        empty = conn.execute(
            "SELECT COUNT(*) FROM etf_est_targets").fetchone()[0] == 0
        if empty:
            _seed(conn)
        _migrate(conn)
        _add_missing_baskets(conn)
        _add_missing_index(conn)
    _ready = True


def _migrate(conn) -> None:
    """label and as_of on etf_est_basket (added with the index method)."""
    have = {r[1] for r in conn.execute("PRAGMA table_info(etf_est_basket)")}
    for col in ("label", "as_of"):
        if col not in have:
            conn.execute(f"ALTER TABLE etf_est_basket ADD COLUMN {col} TEXT")


def _add_missing_index(conn) -> None:
    """INDEX_SEEDS for each holdings target that exists and has no slices.
    Slices already there (edited by hand) are never touched."""
    have = {r[0] for r in conn.execute(
        "SELECT target FROM etf_est_targets WHERE kind = 'holdings'")}
    filled = {r[0] for r in conn.execute(
        "SELECT DISTINCT target FROM etf_est_basket")}
    for key, parts in INDEX_SEEDS.items():
        if key not in have or key in filled:
            continue
        conn.executemany(
            "INSERT INTO etf_est_basket (target, fund_id, weight, label, "
            "as_of) VALUES (?, ?, ?, ?, ?)",
            [(key, f, w, lbl, INDEX_AS_OF) for lbl, f, w in parts])


def _seed(conn) -> None:
    rows = [("ETF:YF:SEMI.L", "SEMI - iShares Global Semiconductors",
             "holdings", "YF:SEMI.L", None, 0, 10)]
    comps = conn.execute(
        "SELECT fund_id, display_name FROM composites "
        "WHERE fund_id LIKE 'COMPOSITE:HSBC%' ORDER BY display_name"
    ).fetchall()
    for i, (fid, name) in enumerate(comps):
        rows.append((fid, name or fid, "holdings", fid, None, 0, 20 + i))
    conn.executemany("""
        INSERT OR IGNORE INTO etf_est_targets
            (target, label, kind, actual_fund_id, residual_fund_id, hedged,
             sort_order)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, rows)


def _add_missing_baskets(conn) -> None:
    have = {r[0] for r in conn.execute("SELECT target FROM etf_est_targets")}
    for key, (label, actual, order, parts) in BASKETS.items():
        if key in have:
            continue
        conn.execute("""
            INSERT INTO etf_est_targets
                (target, label, kind, actual_fund_id, sort_order)
            VALUES (?, ?, 'basket', ?, ?)
        """, (key, label, actual, order))
        conn.execute("DELETE FROM etf_est_basket WHERE target = ?", (key,))
        conn.executemany(
            "INSERT INTO etf_est_basket (target, fund_id, weight) "
            "VALUES (?, ?, ?)", [(key, f, w) for f, w in parts])


def targets() -> pd.DataFrame:
    """Active targets in page order."""
    ensure_tables()
    return db.query("""
        SELECT target, label, kind, actual_fund_id, residual_fund_id,
               COALESCE(hedged, 0) AS hedged
        FROM etf_est_targets
        WHERE COALESCE(active, 1) = 1
        ORDER BY sort_order, label
    """)


def target(key: str) -> dict | None:
    """One target by key, hidden (active = 0) ones included."""
    df = all_targets()
    hit = df[df["target"] == key]
    return hit.iloc[0].to_dict() if not hit.empty else None


def basket(key: str) -> pd.DataFrame:
    """A basket's futures, or a holdings target's index slices: fund_id,
    weight, label, as_of - largest first."""
    ensure_tables()
    return db.query("SELECT fund_id, weight, label, as_of "
                    "FROM etf_est_basket WHERE target = ? "
                    "ORDER BY weight DESC", (key,))


def index_slices(row: dict) -> pd.DataFrame:
    """The index slices of a holdings target (empty for a basket target or
    one estimated from its holdings)."""
    if not row or row.get("kind") == "basket":
        return pd.DataFrame(columns=["fund_id", "weight", "label", "as_of"])
    return basket(row["target"])


def constituents(row: dict, as_of: str | None = None
                 ) -> tuple[pd.DataFrame, str | None]:
    """
    What a target holds: name, fund_id (YF:<yahoo id>, None if there is no
    Yahoo symbol), weight_pct, and ticker - the ticker the holdings show
    (the FT ticker for a pension holding the map does not know), so a
    symbol that could not be built can be traced. And the holdings date.

    Look-through targets read the same holdings the Fund compare tab shows,
    so a fix made in the Ticker map reaches both.
    """
    cols = ["name", "fund_id", "weight_pct", "ticker"]
    if row["kind"] == "basket":
        b = basket(row["target"])[["fund_id", "weight"]]
        if b.empty:
            return pd.DataFrame(columns=cols), None
        names = instrument_meta(b["fund_id"].tolist())
        label = dict(zip(names["fund_id"], names["name"])) \
            if not names.empty else {}
        b["name"] = [label.get(f) or (f[3:] if f.startswith("YF:") else f)
                     for f in b["fund_id"]]
        b["ticker"] = b["fund_id"]
        return (b.rename(columns={"weight": "weight_pct"})[cols], None)

    df, _, date = funds_repo.holdings_for(row["target"], as_of)
    if df.empty and as_of:
        # Asked about a day before the first snapshot: the nearest weights
        # are a better answer than none.
        df, _, date = funds_repo.holdings_for(row["target"], None)
    if df.empty:
        return pd.DataFrame(columns=cols), date
    yahoo = df["yahoo_id"] if "yahoo_id" in df.columns \
        else pd.Series([None] * len(df))
    out = pd.DataFrame({
        "name": df["name"].astype(str),
        "fund_id": [yahoo_fund_id(y) for y in yahoo],
        "weight_pct": pd.to_numeric(df["weight_pct"], errors="coerce"),
        "ticker": [_text(t) or "" for t in df["ticker"]]
        if "ticker" in df.columns else "",
    })
    out = out[out["weight_pct"].fillna(0) > 0]
    # Two lines that resolve to the same Yahoo symbol (share classes the map
    # has not grouped) are one position for pricing purposes.
    priced = out[out["fund_id"].notna()]
    if priced["fund_id"].duplicated().any():
        merged = (priced.groupby("fund_id", sort=False)
                        .agg(name=("name", "first"),
                             weight_pct=("weight_pct", "sum"),
                             ticker=("ticker", "first"))
                        .reset_index())
        out = pd.concat([merged[cols], out[out["fund_id"].isna()][cols]],
                        ignore_index=True)
    return (out.sort_values("weight_pct", ascending=False)
               .reset_index(drop=True)[cols], date)


def instrument_meta(fund_ids: list[str]) -> pd.DataFrame:
    """fund_id, name, currency, price_unit for the ids that exist."""
    ids = sorted({f for f in fund_ids if f})
    if not ids:
        return pd.DataFrame(columns=["fund_id", "name", "currency",
                                     "price_unit"])
    marks = ",".join("?" * len(ids))
    return db.query(f"""
        SELECT fund_id, name, currency, price_unit FROM instruments
        WHERE fund_id IN ({marks})
    """, tuple(ids))


def closes(fund_ids: list[str], since: str) -> pd.DataFrame:
    """Long frame fund_id, date, close for dates on or after ``since``."""
    ids = sorted({f for f in fund_ids if f})
    if not ids:
        return pd.DataFrame(columns=["fund_id", "date", "close"])
    marks = ",".join("?" * len(ids))
    return db.query(f"""
        SELECT fund_id, date, close FROM prices
        WHERE fund_id IN ({marks}) AND date >= ? AND close > 0
        ORDER BY fund_id, date
    """, (*ids, since))


def yahoo_fund_id(yahoo_id) -> str | None:
    """The instruments fund_id for a ticker-map yahoo_id. The map stores it
    already prefixed ("YF:AMD", as importers/figi.py writes it); a bare
    "AMD" typed in by hand is accepted too."""
    text = _text(yahoo_id)
    if not text:
        return None
    return text if text.upper().startswith("YF:") else f"YF:{text}"


def _text(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text if text and text.lower() not in ("nan", "none") else None


# --- Markets: one estimated fund as a universe --------------------------------
#
# Markets -> Universe -> ETF lists a target's own price series and what it
# holds, with each holding's weight shown beside its returns. Weights are for
# display only; nothing is calculated from them there.

STATUS_FUND = "fund"
STATUS_OK = "priced"
STATUS_NO_PRICES = "no prices"
STATUS_MISSING = "not in instruments"
STATUS_UNMAPPED = "no Yahoo symbol"

_MEMBERS_CACHE: dict = {}
_MEMBERS_MAX = 20


def members(key: str) -> tuple[pd.DataFrame, dict]:
    """
    The fund and its holdings, for the Markets "ETF" universe and the
    Data -> ETF targets coverage view.

    Frame columns: fund_id (None for a holding with no Yahoo symbol), name,
    weight_pct (None on the fund row), ticker, status (STATUS_*), is_fund.
    The fund row comes first, then holdings by weight.

    info: target, label, kind, actual_fund_id, holdings_date, listed (sum of
    the weights on file), holdings (count), priced (count), priced_weight.

    Cached per target until the database changes (the same fingerprint the
    returns table uses), because every Markets tab asks for it.
    """
    from core.repo import market      # local: market is the heavier module

    stamp = market._db_stamp()
    hit = _MEMBERS_CACHE.get(key)
    if hit and hit[0] == stamp:
        return hit[1].copy(), dict(hit[2])

    cols = ["fund_id", "name", "weight_pct", "ticker", "status", "is_fund"]
    row = target(key)
    if row is None:
        return pd.DataFrame(columns=cols), {}

    hold, hdate = constituents(row)
    actual = _text(row.get("actual_fund_id"))
    ids = [f for f in hold["fund_id"].dropna()] if not hold.empty else []
    meta = instrument_meta(ids + ([actual] if actual else []))
    known = set(meta["fund_id"]) if not meta.empty else set()
    priced = _priced_ids(list(known))

    def status(fid):
        if not fid:
            return STATUS_UNMAPPED
        if fid not in known:
            return STATUS_MISSING
        return STATUS_OK if fid in priced else STATUS_NO_PRICES

    rows = []
    if actual:
        name = dict(zip(meta["fund_id"], meta["name"])).get(actual) \
            if not meta.empty else None
        rows.append({"fund_id": actual, "name": name or row["label"],
                     "weight_pct": None, "ticker": actual,
                     "status": STATUS_FUND if actual in known
                     else STATUS_MISSING, "is_fund": True})
    for h in hold.to_dict("records"):
        fid = h["fund_id"] if isinstance(h["fund_id"], str) else None
        if fid and fid == actual:
            continue
        rows.append({"fund_id": fid, "name": h["name"],
                     "weight_pct": float(h["weight_pct"]),
                     "ticker": h.get("ticker") or "", "status": status(fid),
                     "is_fund": False})
    df = pd.DataFrame(rows, columns=cols)

    held = df[~df["is_fund"]]
    ok = held[held["status"] == STATUS_OK]
    info = {"target": key, "label": row["label"], "kind": row["kind"],
            "actual_fund_id": actual, "holdings_date": hdate,
            "listed": float(held["weight_pct"].sum()) if not held.empty
            else 0.0,
            "holdings": int(len(held)), "priced": int(len(ok)),
            "priced_weight": float(ok["weight_pct"].sum()) if not ok.empty
            else 0.0}

    if len(_MEMBERS_CACHE) >= _MEMBERS_MAX:
        _MEMBERS_CACHE.pop(next(iter(_MEMBERS_CACHE)))
    _MEMBERS_CACHE[key] = (stamp, df, info)
    return df.copy(), dict(info)


def member_ids(key: str) -> list[str]:
    """The fund and every holding that has an instruments row, fund first -
    what the Markets tabs load for the "ETF" universe."""
    df, _ = members(key)
    if df.empty:
        return []
    keep = df[df["fund_id"].notna()
              & ~df["status"].isin([STATUS_MISSING, STATUS_UNMAPPED])]
    return list(dict.fromkeys(keep["fund_id"]))


def _priced_ids(fund_ids: list[str]) -> set:
    ids = sorted({f for f in fund_ids if f})
    if not ids:
        return set()
    marks = ",".join("?" * len(ids))
    df = db.query(f"SELECT DISTINCT fund_id FROM prices "
                  f"WHERE fund_id IN ({marks})", tuple(ids))
    return set(df["fund_id"]) if not df.empty else set()


# --- Data -> ETF targets: editing the targets from the page --------------------

TARGET_EDITABLE = ("label", "actual_fund_id", "residual_fund_id", "hedged",
                   "sort_order", "active")


def all_targets() -> pd.DataFrame:
    """Every target, hidden ones included, in page order."""
    ensure_tables()
    return db.query("""
        SELECT target, label, kind, actual_fund_id, residual_fund_id,
               COALESCE(hedged, 0) AS hedged, sort_order,
               COALESCE(active, 1) AS active
        FROM etf_est_targets
        ORDER BY sort_order, label
    """)


def save_targets(rows: list[dict]) -> int:
    """Write the editable fields of existing targets. The key and kind are
    never changed here. Returns the number of rows written."""
    ensure_tables()
    written = 0
    with db.get_conn() as conn:
        for r in rows or []:
            key = _text(r.get("target"))
            label = _text(r.get("label"))
            if not key or not label:
                continue
            conn.execute("""
                UPDATE etf_est_targets
                SET label = ?, actual_fund_id = ?, residual_fund_id = ?,
                    hedged = ?, sort_order = ?, active = ?
                WHERE target = ?
            """, (label, _text(r.get("actual_fund_id")),
                  _text(r.get("residual_fund_id")),
                  1 if _int(r.get("hedged"), 0) else 0,
                  _int(r.get("sort_order"), 50),
                  1 if _int(r.get("active"), 1) else 0, key))
            written += 1
    return written


def candidate_options() -> list[dict]:
    """Funds with holdings that are not a target yet: the composites, pension
    funds and ETFs of ETF -> Fund compare, with the same labels."""
    have = set(all_targets()["target"])
    return [o for o in funds_repo.options() if o["value"] not in have]


def suggested(selection: str) -> dict:
    """Label and own price series to pre-fill for a new holdings target."""
    kind, _, ident = str(selection or "").partition(":")
    label = next((o["label"].split(" - ", 1)[-1]
                  for o in funds_repo.options() if o["value"] == selection),
                 ident)
    actual = selection if kind == "COMPOSITE" else ident
    return {"label": label, "actual_fund_id": actual or None}


def basket_key(name: str) -> str | None:
    """BASKET:<NAME> from what was typed: upper case, letters, digits and _
    only."""
    text = "".join(ch for ch in str(name or "").upper().strip()
                   if ch.isalnum() or ch == "_")
    text = text.removeprefix("BASKET")
    return f"BASKET:{text}" if text else None


def add_target(selection: str, label: str | None = None,
               actual_fund_id: str | None = None, kind: str = "holdings"
               ) -> tuple[bool, str, str | None]:
    """
    Add a target. ``kind`` 'holdings' takes a Fund compare selection
    (COMPOSITE:..., FUND:..., ETF:...); 'basket' takes a name and starts with
    no components - add them in the weights editor.

    Returns (ok, message, target key).
    """
    ensure_tables()
    have = set(all_targets()["target"])
    if kind == "basket":
        key = basket_key(selection)
        if not key:
            return False, "Type a name for the basket, e.g. AIGA2.", None
    else:
        key = _text(selection)
        valid = {o["value"] for o in funds_repo.options()}
        if not key or key not in valid:
            return False, "Pick a fund from the list.", None
    if key in have:
        return False, f"{key} is already a target.", None

    hint = suggested(key) if kind != "basket" else {}
    label = _text(label) or hint.get("label") or key
    actual = _text(actual_fund_id) or hint.get("actual_fund_id")
    order = db.query("SELECT COALESCE(MAX(sort_order), 0) + 1 AS n "
                     "FROM etf_est_targets")["n"].iloc[0]
    db.execute("""
        INSERT INTO etf_est_targets
            (target, label, kind, actual_fund_id, sort_order, active)
        VALUES (?, ?, ?, ?, ?, 1)
    """, (key, label, "basket" if kind == "basket" else "holdings", actual,
          int(order)))
    if kind == "basket":
        return True, (f"Added {key}. Add its futures and weights below, then "
                      "Save weights."), key
    with db.get_conn() as conn:
        _add_missing_index(conn)
    hold, _ = constituents(target(key))
    return True, (f"Added {label}: {len(hold)} holdings on file."
                  if not hold.empty else
                  f"Added {label}, but it has no holdings on file yet."), key


def delete_target(key: str) -> tuple[bool, str]:
    """
    Remove a target and, for a basket, its components. Returns (deleted,
    message).

    The built-in baskets (BASKETS: UC14, AIGA) are re-added at start-up
    whenever their row is missing, so deleting one would not last: they are
    hidden instead (active = 0), and (False, message) says so.

    Nothing else is touched: instruments added for the holdings and their
    prices, the holdings data and Monitor levels all stay.
    """
    ensure_tables()
    row = target(key)
    if row is None:
        return False, f"{key} is not a target."
    if key in BASKETS:
        db.execute("UPDATE etf_est_targets SET active = 0 WHERE target = ?",
                   (key,))
        return False, (f"{row['label']} is a built-in basket and would come "
                       "back on the next restart, so it was hidden instead "
                       "(Active = 0).")
    with db.get_conn() as conn:
        conn.execute("DELETE FROM etf_est_basket WHERE target = ?", (key,))
        conn.execute("DELETE FROM etf_est_targets WHERE target = ?", (key,))
    _MEMBERS_CACHE.pop(key, None)
    return True, (f"Deleted {row['label']}. Its instruments and prices are "
                  "kept.")


def save_basket(key: str, rows: list[dict], as_of: str | None = None
                ) -> tuple[int, str]:
    """Replace a basket's components, or a holdings target's index slices,
    with ``rows`` (fund_id, weight, optional label). Symbols are stored
    YF:-prefixed, except CASH; blank rows and weights <= 0 are dropped.
    ``as_of`` dates the weights (the factsheet date). Returns (rows
    written, message)."""
    ensure_tables()
    clean, seen = [], set()
    stamp = _text(as_of)
    for r in rows or []:
        raw = _text(r.get("fund_id"))
        fid = CASH if raw and raw.upper() == CASH else yahoo_fund_id(raw)
        try:
            w = float(r.get("weight"))
        except (TypeError, ValueError):
            w = 0.0
        if not fid or w <= 0 or fid in seen:
            continue
        seen.add(fid)
        clean.append((key, fid, w, _text(r.get("label")), stamp))
    with db.get_conn() as conn:
        conn.execute("DELETE FROM etf_est_basket WHERE target = ?", (key,))
        conn.executemany("INSERT INTO etf_est_basket (target, fund_id, "
                         "weight, label, as_of) VALUES (?, ?, ?, ?, ?)",
                         clean)
    total = sum(c[2] for c in clean)
    return len(clean), f"Saved {len(clean)} rows, weights sum to " \
                       f"{total:.2f}%."


def _int(value, default: int) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default
