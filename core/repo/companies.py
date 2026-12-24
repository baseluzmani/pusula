"""
Companies section: the companies followed, their saved documents and their
earnings dates. All SQL for the co_ tables is here.

co_company    one row per company; active = 0 is archived
co_document   one row per saved file. path is relative to config.COMPANY_DIR.
              hidden = 1: deleted by hand, kept so that the next check does
              not download it again
co_event      one earnings date per company and quarter:
              estimated (Yahoo) -> confirmed (by hand) -> reported (filed)

Business units are in core/repo/company_units.py.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from core import companies as co
from core import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS co_company (
    id             TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    fund_id        TEXT,
    sec_cik        INTEGER,
    yahoo_symbol   TEXT,
    year_end_month INTEGER NOT NULL DEFAULT 12,
    active         INTEGER NOT NULL DEFAULT 1,
    sort_order     INTEGER NOT NULL DEFAULT 0,
    last_checked   TEXT,
    last_result    TEXT                -- NULL or what went wrong last time
);
CREATE TABLE IF NOT EXISTS co_document (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    company     TEXT NOT NULL REFERENCES co_company(id),
    period_end  TEXT NOT NULL,
    doc_type    TEXT NOT NULL,
    title       TEXT NOT NULL,
    published   TEXT,
    source_url  TEXT,
    accession   TEXT,
    path        TEXT,
    size        INTEGER,
    added_by    TEXT NOT NULL,         -- sec | link | upload
    added_at    TEXT NOT NULL,
    seen        INTEGER NOT NULL DEFAULT 0,
    hidden      INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_co_document_url
    ON co_document (company, source_url) WHERE source_url IS NOT NULL;
CREATE TABLE IF NOT EXISTS co_event (
    company     TEXT NOT NULL REFERENCES co_company(id),
    period_end  TEXT NOT NULL,
    event_date  TEXT NOT NULL,
    timing      TEXT,                  -- before | after | during | NULL
    status      TEXT NOT NULL,         -- estimated | confirmed | reported
    source      TEXT,                  -- yahoo | hand | sec
    PRIMARY KEY (company, period_end)
);
"""

DOCS_FROM_KEY = "COMPANY_DOCS_FROM"
DOCS_FROM = "2025-12-31"               # the 2025 annual reports onwards

_READY: set = set()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def ensure_tables() -> None:
    """Create the tables, and fill in the starting companies the first time.
    Once per database per process."""
    key = str(db.config.DB_PATH)
    if key in _READY:
        return
    with db.get_conn() as conn:
        new = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                           "AND name='co_company'").fetchone() is None
        conn.executescript(SCHEMA)
        if new:
            known = {r[0] for r in conn.execute(
                "SELECT fund_id FROM instruments")}
            conn.executemany(
                "INSERT OR IGNORE INTO co_company (id, name, fund_id, sec_cik,"
                " yahoo_symbol, year_end_month, sort_order) "
                "VALUES (?,?,?,?,?,?,?)",
                [(s.id, s.name, next((f for f in s.funds if f in known), None),
                  s.cik, s.symbol, s.year_end_month, i)
                 for i, s in enumerate(co.SEEDS)])
    from core.repo import settings
    settings.ensure(DOCS_FROM_KEY, DOCS_FROM, "date",
                    "Companies: save documents from this quarter end onwards")
    _READY.add(key)


def docs_from() -> str:
    from core.repo import settings
    value = str(settings.get(DOCS_FROM_KEY, DOCS_FROM))[:10]
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return DOCS_FROM
    return value


def _records(df: pd.DataFrame) -> list[dict]:
    """Rows as dicts with None, not NaN, for blanks."""
    return [{k: (None if pd.isna(v) else v) for k, v in r.items()}
            for r in df.to_dict("records")]


# --- companies ------------------------------------------------------------

def companies(active: bool | None = True) -> list[dict]:
    ensure_tables()
    where = "" if active is None else f"WHERE active = {1 if active else 0}"
    return _records(db.query(f"SELECT * FROM co_company {where} "
                             "ORDER BY sort_order, name"))


def company(company_id: str | None) -> dict | None:
    ensure_tables()
    got = _records(db.query("SELECT * FROM co_company WHERE id = ?",
                            (company_id or "",)))
    return got[0] if got else None


def add_company(name: str, fund_id: str | None, sec_cik: int | None,
                yahoo_symbol: str | None) -> str:
    """Returns the new id. ValueError if the company is already there."""
    ensure_tables()
    name = (name or "").strip()
    cid = co.slug(name)
    if not cid:
        raise ValueError("Give the company a name.")
    if company(cid):
        raise ValueError(f"{name} is already on the list.")
    db.execute("""
        INSERT INTO co_company (id, name, fund_id, sec_cik, yahoo_symbol,
                                sort_order)
        VALUES (?, ?, ?, ?, ?,
                (SELECT COALESCE(MAX(sort_order), 0) + 1 FROM co_company))
    """, (cid, name, fund_id or None, sec_cik, yahoo_symbol or None))
    return cid


_EDITABLE = {"name", "fund_id", "sec_cik", "yahoo_symbol", "year_end_month",
             "active", "last_checked", "last_result"}


def update_company(company_id: str, **values) -> int:
    ensure_tables()
    bad = set(values) - _EDITABLE
    if bad or not values:
        raise ValueError(f"cannot set {', '.join(sorted(bad)) or 'nothing'}")
    sets = ", ".join(f"{k} = ?" for k in values)
    return db.execute(f"UPDATE co_company SET {sets} WHERE id = ?",
                      (*values.values(), company_id))


def mark_checked(company_id: str, problem: str | None) -> None:
    update_company(company_id, last_checked=_now(), last_result=problem)


def stock_options() -> list[dict]:
    """Held single stocks not on the list yet, as dropdown options."""
    from core.repo import standing
    ensure_tables()
    standing.ensure_vehicle_column()
    df = db.query("""
        SELECT i.fund_id, i.name FROM instruments i
        JOIN portfolio_holdings h ON h.fund_id = i.fund_id AND h.units > 0
        WHERE i.vehicle = 'Stock' AND i.fund_id NOT IN
              (SELECT fund_id FROM co_company WHERE fund_id IS NOT NULL)
        ORDER BY i.name
    """)
    return [{"label": r.name or r.fund_id, "value": r.fund_id}
            for r in df.itertuples()]


def held_units() -> dict:
    df = db.query("SELECT fund_id, units FROM portfolio_holdings")
    return {r.fund_id: float(r.units or 0) for r in df.itertuples()}


# --- documents ------------------------------------------------------------

def documents(company_id: str | None = None, hidden: bool = False) -> list[dict]:
    ensure_tables()
    sql = "SELECT * FROM co_document WHERE hidden = ?"
    params: list = [1 if hidden else 0]
    if company_id:
        sql += " AND company = ?"
        params.append(company_id)
    return _records(db.query(sql + " ORDER BY period_end DESC, published DESC,"
                             " id DESC", tuple(params)))


def document(doc_id) -> dict | None:
    ensure_tables()
    try:
        got = _records(db.query("SELECT * FROM co_document WHERE id = ? "
                                "AND hidden = 0", (int(doc_id),)))
    except (TypeError, ValueError):
        return None
    return got[0] if got else None


def known_documents(company_id: str) -> tuple[set, set, set]:
    """What a check need not fetch again: (urls, accessions,
    {(period, type)} of SEC files). Files deleted by hand count as known."""
    ensure_tables()
    df = db.query("SELECT source_url, accession, period_end, doc_type, "
                  "added_by FROM co_document WHERE company = ?", (company_id,))
    sec = df[df["added_by"] == "sec"]
    return (set(df["source_url"].dropna()), set(df["accession"].dropna()),
            set(zip(sec["period_end"], sec["doc_type"])))


def add_document(company_id: str, period_end: str, doc_type: str, title: str,
                 path: str, size: int, added_by: str, published=None,
                 source_url=None, accession=None, seen: bool = False) -> int:
    ensure_tables()
    if doc_type not in co.DOC_TYPES:
        raise ValueError(f"unknown document type: {doc_type}")
    with db.get_conn() as conn:
        cur = conn.execute("""
            INSERT INTO co_document (company, period_end, doc_type, title,
                published, source_url, accession, path, size, added_by,
                added_at, seen)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """, (company_id, period_end, doc_type, title, published, source_url,
              accession, path, size, added_by, _now(), int(seen)))
        return cur.lastrowid


def has_url(company_id: str, url: str) -> bool:
    ensure_tables()
    return not db.query("SELECT 1 FROM co_document WHERE company = ? AND "
                        "source_url = ? AND hidden = 0",
                        (company_id, url)).empty


def mark_seen(doc_id: int) -> None:
    db.execute("UPDATE co_document SET seen = 1 WHERE id = ? AND seen = 0",
               (doc_id,))


def remove_document(doc_id: int) -> None:
    """A filing's row is kept as hidden, so a check does not fetch it again;
    any other row goes."""
    db.execute("UPDATE co_document SET hidden = 1, path = NULL "
               "WHERE id = ? AND added_by = 'sec'", (doc_id,))
    db.execute("DELETE FROM co_document WHERE id = ? AND added_by <> 'sec'",
               (doc_id,))


def forget_hidden(company_id: str) -> int:
    """Let the next check download this company's deleted filings again."""
    return db.execute("DELETE FROM co_document WHERE company = ? "
                      "AND hidden = 1", (company_id,))


# --- earnings dates -------------------------------------------------------

def events(company_id: str | None = None) -> list[dict]:
    """Every date of the active companies (or one company), newest first."""
    ensure_tables()
    sql = ("SELECT e.*, c.name, c.fund_id, c.year_end_month FROM co_event e "
           "JOIN co_company c ON c.id = e.company WHERE ")
    if company_id:
        return _records(db.query(sql + "e.company = ? ORDER BY "
                                 "e.event_date DESC", (company_id,)))
    return _records(db.query(sql + "c.active = 1 ORDER BY e.event_date DESC, "
                             "c.sort_order"))


def save_reported(company_id: str, period_end: str, day: str,
                  timing: str | None, source: str) -> None:
    """The company has reported. Keeps a time of day already known if the
    new source has none."""
    db.execute("""
        INSERT INTO co_event (company, period_end, event_date, timing, status,
                              source)
        VALUES (?, ?, ?, ?, 'reported', ?)
        ON CONFLICT (company, period_end) DO UPDATE SET
            event_date = excluded.event_date,
            timing = COALESCE(excluded.timing, timing),
            status = 'reported', source = excluded.source
    """, (company_id, period_end, day, timing, source))


def save_estimate(company_id: str, period_end: str, day: str,
                  timing: str | None) -> None:
    """Yahoo's next date. Never touches a confirmed or reported one."""
    db.execute("""
        INSERT INTO co_event (company, period_end, event_date, timing, status,
                              source)
        VALUES (?, ?, ?, ?, 'estimated', 'yahoo')
        ON CONFLICT (company, period_end) DO UPDATE SET
            event_date = excluded.event_date,
            timing = COALESCE(excluded.timing, timing)
        WHERE status = 'estimated'
    """, (company_id, period_end, day, timing))


def save_confirmed(company_id: str, period_end: str, day: str,
                   timing: str | None) -> None:
    db.execute("""
        INSERT INTO co_event (company, period_end, event_date, timing, status,
                              source)
        VALUES (?, ?, ?, ?, 'confirmed', 'hand')
        ON CONFLICT (company, period_end) DO UPDATE SET
            event_date = excluded.event_date, timing = excluded.timing,
            status = 'confirmed', source = 'hand'
        WHERE status <> 'reported'
    """, (company_id, period_end, day, timing))


def unconfirm(company_id: str, period_end: str) -> int:
    """Back to an estimate, which the next check refreshes from Yahoo."""
    return db.execute("UPDATE co_event SET status = 'estimated', "
                      "source = 'yahoo' WHERE company = ? AND period_end = ? "
                      "AND status = 'confirmed'", (company_id, period_end))


def closes(fund_ids, since: str) -> dict:
    """{fund_id: [(date, close), ...]} oldest first, one row per day."""
    ids = [f for f in set(fund_ids) if f]
    if not ids:
        return {}
    df = db.query(f"SELECT fund_id, substr(date, 1, 10) AS day, close "
                  f"FROM prices WHERE fund_id IN ({','.join('?' * len(ids))}) "
                  "AND date >= ? AND close > 0 ORDER BY fund_id, date",
                  (*ids, since))
    df = df.drop_duplicates(["fund_id", "day"], keep="last")
    return {f: list(zip(g["day"], g["close"].astype(float)))
            for f, g in df.groupby("fund_id")}
