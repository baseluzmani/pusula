"""
Companies: business unit figures. All SQL for these two tables is here.

co_reading      one row per source read: a filing, a restated history, or
                figures typed by hand. state: waiting (for review) -> saved,
                or discarded (kept, so a check does not read it again)
co_unit_value   its figures, in millions. A later reading never overwrites an
                earlier one; core/unit_history.py picks which one counts
"""

from __future__ import annotations

import json
from datetime import date, datetime

from core import db
from core.repo import companies

SCHEMA = """
CREATE TABLE IF NOT EXISTS co_reading (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    company    TEXT NOT NULL REFERENCES co_company(id),
    source     TEXT NOT NULL,          -- filing | history | typed
    ref        TEXT,                   -- accession number, or the history date
    title      TEXT NOT NULL,
    period_end TEXT NOT NULL,          -- newest quarter in it
    filed      TEXT NOT NULL,
    url        TEXT,
    structure  TEXT NOT NULL DEFAULT '',
    state      TEXT NOT NULL,          -- waiting | saved | discarded
    problems   TEXT NOT NULL DEFAULT '[]',
    notes      TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    saved_at   TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_co_reading_ref
    ON co_reading (company, ref) WHERE ref IS NOT NULL;
CREATE TABLE IF NOT EXISTS co_unit_value (
    reading    INTEGER NOT NULL REFERENCES co_reading(id),
    grp        TEXT NOT NULL,          -- segment | line
    structure  TEXT NOT NULL,
    unit       TEXT NOT NULL,          -- 'Group' is the company's own total
    measure    TEXT NOT NULL,          -- revenue | profit
    period_end TEXT NOT NULL,
    months     INTEGER NOT NULL,       -- 3, or 6 / 9 / 12 for year to date
    value      REAL NOT NULL,
    PRIMARY KEY (reading, structure, unit, measure, period_end, months)
);
"""

_READY: set = set()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def ensure_tables() -> None:
    companies.ensure_tables()
    key = str(db.config.DB_PATH)
    if key in _READY:
        return
    with db.get_conn() as conn:
        conn.executescript(SCHEMA)
    _READY.add(key)


def known_refs(company_id: str) -> set:
    """Filings and histories already read, whatever became of them."""
    ensure_tables()
    return set(db.query("SELECT ref FROM co_reading WHERE company = ? AND "
                        "ref IS NOT NULL", (company_id,))["ref"])


def add_reading(company_id: str, source: str, title: str, period_end: str,
                filed: str, rows: list[dict], ref: str | None = None,
                url: str | None = None, structure: str = "",
                problems: list[str] | None = None,
                notes: list[str] | None = None, state: str = "waiting") -> int:
    ensure_tables()
    now = _now()
    with db.get_conn() as conn:
        rid = conn.execute("""
            INSERT INTO co_reading (company, source, ref, title, period_end,
                filed, url, structure, state, problems, notes, created_at,
                saved_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (company_id, source, ref, title, period_end, filed, url,
              structure, state, json.dumps(problems or []),
              json.dumps(notes or []), now,
              now if state == "saved" else None)).lastrowid
        conn.executemany(
            "INSERT OR REPLACE INTO co_unit_value VALUES (?,?,?,?,?,?,?,?)",
            [(rid, r["grp"], r["structure"], r["unit"], r["measure"],
              r["period_end"], r["months"], r["value"]) for r in rows])
    return rid


def readings(company_id: str, state: str | None = None) -> list[dict]:
    """Newest filing first; problems and notes as lists."""
    ensure_tables()
    sql, params = "SELECT * FROM co_reading WHERE company = ?", [company_id]
    if state:
        sql += " AND state = ?"
        params.append(state)
    got = companies._records(db.query(sql + " ORDER BY filed DESC, id DESC",
                                      tuple(params)))
    for r in got:
        r["problems"], r["notes"] = json.loads(r["problems"]), \
            json.loads(r["notes"])
    return got


def values(company_id: str, include: list[int] | None = None) -> list[dict]:
    """Every saved figure of a company, plus those of the waiting readings
    in ``include``; rows as core.unit_history.Book takes them."""
    ensure_tables()
    ids = [int(i) for i in include or []]
    marks = ",".join("?" * len(ids)) or "NULL"
    df = db.query(f"""
        SELECT v.*, r.filed, r.source = 'typed' AS typed
        FROM co_unit_value v JOIN co_reading r ON r.id = v.reading
        WHERE r.company = ? AND (r.state = 'saved' OR
              (r.state = 'waiting' AND r.id IN ({marks})))
    """, (company_id, *ids))
    return df.to_dict("records")


def waiting_counts() -> dict:
    """{company: number of readings waiting for review}"""
    ensure_tables()
    df = db.query("SELECT company, COUNT(*) AS n FROM co_reading "
                  "WHERE state = 'waiting' GROUP BY company")
    return dict(zip(df["company"], df["n"].astype(int)))


def decide(company_id: str, ids: list[int], state: str) -> int:
    """Save or discard waiting readings. Returns how many."""
    if state not in ("saved", "discarded"):
        raise ValueError(state)
    ids = [int(i) for i in ids]
    if not ids:
        return 0
    return db.execute(
        f"UPDATE co_reading SET state = ?, saved_at = ? WHERE company = ? "
        f"AND state = 'waiting' AND id IN ({','.join('?' * len(ids))})",
        (state, _now(), company_id, *ids))


def save_typed(company_id: str, rows: list[dict]) -> int:
    """Figures typed by hand, as a reading of today."""
    return add_reading(company_id, "typed", "Typed by hand",
                       max(r["period_end"] for r in rows),
                       date.today().isoformat(), rows, state="saved")


def forget(company_id: str, everything: bool = False) -> int:
    """Drop discarded readings (or everything read from filings, but never
    typed figures), so the next check reads them again."""
    ensure_tables()
    where = "company = ? AND " + ("source <> 'typed'" if everything
                                  else "state = 'discarded'")
    with db.get_conn() as conn:
        conn.execute("DELETE FROM co_unit_value WHERE reading IN "
                     f"(SELECT id FROM co_reading WHERE {where})",
                     (company_id,))
        return conn.execute(f"DELETE FROM co_reading WHERE {where}",
                            (company_id,)).rowcount
