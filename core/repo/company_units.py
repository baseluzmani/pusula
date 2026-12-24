"""
Companies: figures read from reports. All SQL for these tables is here.

Three kinds share them, told apart by co_reading.source: business units
(filing, history, typed), key figures (figures, figures-typed) and stakes in
other companies (stakes). Every function takes ``kind``: UNITS, the default,
FIGURES or STAKES.

co_reading      one row per source read: a filing, a restated history, or
                figures typed by hand. state: waiting (for review) -> saved,
                or discarded (kept, so a check does not read it again)
co_unit_value   its figures, in millions. A later reading never overwrites an
                earlier one; core/unit_history.py picks which one counts
co_estimate     Yahoo's earnings forecasts, one row per company, replaced by
                each check
co_stake_price  Yahoo's last price of the listed shares held, by symbol
co_group        groups of business units on the Compare tab
"""

from __future__ import annotations

import json
from datetime import date, datetime

from core import db
from core.repo import companies

UNITS, FIGURES, STAKES = "units", "figures", "stakes"
_IS = {UNITS: "source IN ('filing', 'history', 'typed')",
       FIGURES: "source LIKE 'figures%'", STAKES: "source = 'stakes'"}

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
CREATE TABLE IF NOT EXISTS co_estimate (
    company     TEXT PRIMARY KEY REFERENCES co_company(id),
    taken_on    TEXT NOT NULL,
    currency    TEXT,
    eps_now     REAL,                  -- this financial year, average
    eps_next    REAL,                  -- the next one
    analysts    INTEGER,
    fx          REAL,                  -- reporting currency per US dollar
    local_price REAL                   -- price of the share at home (TSMC)
);
CREATE TABLE IF NOT EXISTS co_stake_price (
    symbol   TEXT PRIMARY KEY,
    price    REAL NOT NULL,            -- US dollars
    taken_on TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS co_group (
    name    TEXT NOT NULL,
    company TEXT NOT NULL,
    unit    TEXT NOT NULL,
    place   INTEGER NOT NULL,
    PRIMARY KEY (name, company, unit)
);
"""

# The starting groups, put in once when the table is empty.
GROUPS = {"Cloud": [("microsoft", "Azure"), ("alphabet", "Google Cloud")],
          "AI demand": [("microsoft", "Azure"), ("alphabet", "Google Cloud"),
                        ("tsmc", "High Performance Computing")]}

_READY: set = set()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def ensure_tables() -> None:
    companies.ensure_tables()
    key = str(db.config.DB_PATH)
    if key in _READY:
        return
    with db.get_conn() as conn:
        new = not conn.execute("SELECT 1 FROM sqlite_master WHERE "
                               "name = 'co_group'").fetchone()
        conn.executescript(SCHEMA)
        if new:
            conn.executemany("INSERT INTO co_group VALUES (?,?,?,?)", [
                (name, c, unit, i) for name, units in GROUPS.items()
                for i, (c, unit) in enumerate(units)])
    _READY.add(key)


def known_refs(company_id: str) -> set:
    """Filings and histories already read, whatever became of them."""
    ensure_tables()
    return set(db.query("SELECT ref FROM co_reading WHERE company = ? AND "
                        "ref IS NOT NULL", (company_id,))["ref"])


def to_read_again(company_id: str, changed: str) -> set:
    """Refs whose newest reading had something wrong and is older than
    ``changed``, when the readers last learned something. What was discarded
    stays so."""
    ensure_tables()
    df = db.query("""
        SELECT ref, state, problems, created_at FROM co_reading
        WHERE company = ? AND ref IS NOT NULL ORDER BY id
    """, (company_id,))
    last = {r["ref"]: r for r in df.to_dict("records")}
    return {ref for ref, r in last.items() if r["state"] != "discarded"
            and json.loads(r["problems"]) and r["created_at"] < changed}


def unchanged(company_id: str, ref: str, rows: list[dict]) -> bool:
    """Whether a report read again gives what was saved from it. Then there
    is nothing to confirm; it is noted as read now."""
    ensure_tables()
    old = db.query("""
        SELECT v.structure, v.unit, v.measure, v.period_end, v.months, v.value
        FROM co_unit_value v JOIN co_reading r ON r.id = v.reading
        WHERE r.company = ? AND r.ref = ? AND r.state = 'saved'
    """, (company_id, ref)).to_dict("records")

    def key(r):
        return (r["structure"], r["unit"], r["measure"], r["period_end"],
                int(r["months"]), round(float(r["value"]), 4))
    if not old or {key(r) for r in old} != {key(r) for r in rows}:
        return False
    db.execute("UPDATE co_reading SET created_at = ? WHERE company = ? AND "
               "ref = ?", (_now(), company_id, ref))
    return True


def make_room(company_id: str, ref: str) -> None:
    """Before a report is stored again: what waited goes. What was saved
    stays in use under another ref until the new reading is saved, which
    then counts first."""
    old = "SELECT id FROM co_reading WHERE company = ? AND ref = ? AND " \
          "state = 'waiting'"
    with db.get_conn() as conn:
        conn.execute(f"DELETE FROM co_unit_value WHERE reading IN ({old})",
                     (company_id, ref))
        conn.execute(f"DELETE FROM co_reading WHERE id IN ({old})",
                     (company_id, ref))
        conn.execute("UPDATE co_reading SET ref = ref || ' #' || id "
                     "WHERE company = ? AND ref = ?", (company_id, ref))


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


def readings(company_id: str, state: str | None = None,
             kind: str = UNITS) -> list[dict]:
    """Newest filing first; problems and notes as lists."""
    ensure_tables()
    sql, params = ("SELECT * FROM co_reading WHERE company = ? AND "
                   + _IS[kind]), [company_id]
    if state:
        sql += " AND state = ?"
        params.append(state)
    got = companies._records(db.query(sql + " ORDER BY filed DESC, id DESC",
                                      tuple(params)))
    for r in got:
        r["problems"], r["notes"] = json.loads(r["problems"]), \
            json.loads(r["notes"])
    return got


def values(company_id: str, include: list[int] | None = None,
           kind: str = UNITS) -> list[dict]:
    """Every saved figure of a company, plus those of the waiting readings
    in ``include``; rows as core.unit_history.Book takes them."""
    ensure_tables()
    ids = [int(i) for i in include or []]
    marks = ",".join("?" * len(ids)) or "NULL"
    df = db.query(f"""
        SELECT v.*, r.filed, r.source LIKE '%typed' AS typed
        FROM co_unit_value v JOIN co_reading r ON r.id = v.reading
        WHERE r.company = ? AND r.{_IS[kind]} AND (r.state = 'saved' OR
              (r.state = 'waiting' AND r.id IN ({marks})))
    """, (company_id, *ids))
    return df.to_dict("records")


def waiting_counts(kind: str = UNITS) -> dict:
    """{company: number of readings waiting for review}"""
    ensure_tables()
    df = db.query("SELECT company, COUNT(*) AS n FROM co_reading WHERE "
                  f"state = 'waiting' AND {_IS[kind]} GROUP BY company")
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


def save_typed(company_id: str, rows: list[dict], kind: str = UNITS) -> int:
    """Figures typed by hand, as a reading of today."""
    return add_reading(company_id, "typed" if kind == UNITS
                       else "figures-typed", "Typed by hand",
                       max(r["period_end"] for r in rows),
                       date.today().isoformat(), rows, state="saved")


def forget(company_id: str, everything: bool = False,
           kind: str = UNITS) -> int:
    """Drop discarded readings (or everything read from filings, but never
    typed figures), so the next check reads them again."""
    ensure_tables()
    where = f"company = ? AND {_IS[kind]} AND " + (
        "source NOT LIKE '%typed'" if everything else "state = 'discarded'")
    with db.get_conn() as conn:
        conn.execute("DELETE FROM co_unit_value WHERE reading IN "
                     f"(SELECT id FROM co_reading WHERE {where})",
                     (company_id,))
        return conn.execute(f"DELETE FROM co_reading WHERE {where}",
                            (company_id,)).rowcount


# --- forecasts and groups ----------------------------------------------------

def save_estimate(company_id: str, got: dict) -> None:
    """What Yahoo did not give this time stays as it was; forecasts keep
    their own date (taken_on)."""
    old = estimates().get(company_id) or {}
    fresh = got.get("eps_next") is not None
    ahead = {**got, "taken_on": date.today().isoformat()} \
        if fresh or not old else old
    beside = [got.get(k) if got.get(k) is not None else old.get(k)
              for k in ("fx", "local_price")]
    db.execute("INSERT OR REPLACE INTO co_estimate VALUES (?,?,?,?,?,?,?,?)",
               (company_id, ahead["taken_on"], ahead.get("currency"),
                ahead.get("eps_now"), ahead.get("eps_next"),
                ahead.get("analysts"), *beside))


def estimates() -> dict:
    """{company: row}"""
    ensure_tables()
    return {r["company"]: r for r in companies._records(
        db.query("SELECT * FROM co_estimate"))}


def save_stake_prices(prices: dict) -> None:
    ensure_tables()
    with db.get_conn() as conn:
        conn.executemany("INSERT OR REPLACE INTO co_stake_price VALUES "
                         "(?,?,?)", [(s, p, date.today().isoformat())
                                     for s, p in prices.items()])


def stake_prices() -> dict:
    """{symbol: {'price', 'taken_on'}}"""
    ensure_tables()
    return {r["symbol"]: r for r in db.query(
        "SELECT * FROM co_stake_price").to_dict("records")}


def groups() -> dict:
    """{name: [(company, unit)]}, in the order they were made."""
    ensure_tables()
    out: dict = {}
    for r in db.query("SELECT * FROM co_group ORDER BY rowid, place"
                      ).to_dict("records"):
        out.setdefault(r["name"], []).append((r["company"], r["unit"]))
    return out


def save_group(name: str, units: list[tuple]) -> None:
    ensure_tables()
    with db.get_conn() as conn:
        conn.execute("DELETE FROM co_group WHERE name = ?", (name,))
        conn.executemany("INSERT INTO co_group VALUES (?,?,?,?)",
                         [(name, c, u, i) for i, (c, u) in enumerate(units)])


def delete_group(name: str) -> int:
    ensure_tables()
    return db.execute("DELETE FROM co_group WHERE name = ?", (name,))
