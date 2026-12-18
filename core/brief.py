"""
Portfolio brief: the portfolio as compact Markdown, to paste into Claude.
Tools -> Portfolio brief draws it; this module only builds the text. No Dash.

Sections (pick any; SECTIONS order is the order in the brief):

    summary        investments, cash, property, net worth; latest day move;
                   change against the snapshots nearest 1 week, 1 month and
                   the end of last year
    holdings       every holding: type, category, account, weight, value,
                   latest day move, 1M / YTD return, P&L and XIRR
    allocation     by asset type and by account
    transactions   the last TXN_DAYS days of trades and dividends
    market         indices, VIX, Fear & Greed, US and UK 10-year yields,
                   GBP/USD, dollar index, gold, Brent

Figures come from the same code as the screens: values as the Portfolio tab
(core.valuation), returns as the P&L tab (core.finance.returns_map, in each
instrument's own currency), day moves as the Heatmap's day-move map
(core.daymove), P&L as the P&L tab (core.finance.position_pnl), XIRR as
P&L ROCI (core.roce). Weights are
of investments - holdings and cash, not the house or the mortgage - which
the summary shows on their own lines.

Markdown tables because they are compact and read reliably; numbers are
rounded for reading, not for reconciling (the CSV exports do that).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd

from core import daymove, finance as fin, roce, valuation as val
from core.repo import macro
from core.repo import portfolio as repo

SECTIONS = [
    ("summary", "Summary"),
    ("holdings", "Holdings"),
    ("allocation", "Allocation"),
    ("transactions", "Recent transactions"),
    ("market", "Market context"),
]
DEFAULT = ["summary", "holdings"]
TXN_DAYS = 30
PROPERTY = ("ASSET:", "LIABILITY:")
FX_IDS = {"YF:GBPUSD=X", "YF:GBPTRY=X"}

# (series id, label, kind). kind: price -> % changes; level -> point changes;
# rate -> changes in basis points.
MARKET = [
    ("YF:^GSPC", "S&P 500", "price"),
    ("YF:^IXIC", "Nasdaq Composite", "price"),
    ("YF:^FTSE", "FTSE 100", "price"),
    ("YF:^VIX", "VIX", "level"),
    ("CNNFG", "CNN Fear & Greed (0-100)", "level"),
    ("DGS10", "US 10Y Treasury yield %", "rate"),
    ("GBP10Y", "UK 10Y gilt yield %", "rate"),
    ("YF:GBPUSD=X", "GBP/USD", "price"),
    ("YF:DX-Y.NYB", "US dollar index", "price"),
    ("YF:GC=F", "Gold $/oz", "price"),
    ("YF:BZ=F", "Brent $/bbl", "price"),
]


# --- formatting ---------------------------------------------------------------

def _gbp(v, dp=0):
    if v is None or pd.isna(v):
        return "—"
    s = f"£{abs(v):,.{dp}f}"
    return f"-{s}" if v < 0 else s


def _pct(v, dp=1, sign=True):
    """v already in percent."""
    if v is None or pd.isna(v):
        return "—"
    return f"{v:+.{dp}f}%" if sign else f"{v:.{dp}f}%"


def _num(v, dp=2):
    if v is None or pd.isna(v):
        return "—"
    return f"{v:,.{dp}f}"


def _cell(v) -> str:
    return str(v).replace("|", "/").replace("\n", " ")


def table(headers: list[str], rows: list[list], right: set[int] = ()) -> str:
    """A Markdown table; columns whose index is in ``right`` align right."""
    if not rows:
        return "_None._"
    align = ["---:" if i in right else "---" for i in range(len(headers))]
    out = ["| " + " | ".join(headers) + " |", "| " + " | ".join(align) + " |"]
    out += ["| " + " | ".join(_cell(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


# --- the book: everything the sections read, loaded once -----------------------

def _since() -> str:
    """Price history far enough back for 1M and YTD (with weekends)."""
    ytd = pd.Timestamp(fin.ytd_date())
    month = pd.Timestamp(date.today()) - pd.Timedelta(days=40)
    return (min(ytd, month) - pd.Timedelta(days=7)).strftime("%Y-%m-%d")


def load() -> dict:
    instruments = repo.instruments()
    holdings = repo.holdings()
    fids = list(holdings["fund_id"]) if not holdings.empty else []

    latest = repo.latest_prices()
    rates = fin.fx_rates(latest)
    price_map = fin.latest_price_map(latest)
    valued = val.value_holdings(holdings, instruments, price_map,
                                rates["USD"], rates,
                                val.composite_definitions())

    history = repo.prices(since=_since(), fund_ids=set(fids) | FX_IDS)
    returns = fin.returns_map(history, fids) if not history.empty else {}
    moves = daymove.latest_moves(history[history["fund_id"].isin(fids)]
                                 if not history.empty else history)
    return {"instruments": instruments, "valued": valued, "rates": rates,
            "price_map": price_map, "returns": returns, "moves": moves,
            "cash": val.cash_total_gbp(repo.cash_accounts(), rates),
            "as_of": (history["date"].max() if not history.empty else None)}


def _split(valued: pd.DataFrame):
    """(investments, property) rows of the valued holdings."""
    if valued is None or valued.empty:
        return valued, valued
    prop = valued["fund_id"].str.startswith(PROPERTY)
    return valued[~prop], valued[prop]


def _accounts_by_fund() -> dict:
    out = {}
    for r in repo.account_positions().itertuples():
        out.setdefault(r.fund_id, set()).add(str(r.account or "Unassigned"))
    return {k: ", ".join(sorted(v)) for k, v in out.items()}


def _pnl(book) -> dict:
    """{fund_id: position_pnl result} for held funds, as the P&L tab does."""
    txns = repo.transactions()
    if txns.empty:
        return {}
    inst, rates = book["instruments"], book["rates"]
    out = {}
    for fid, g in txns.groupby("fund_id", sort=False):
        if fid.startswith(PROPERTY) or fid.startswith("CASH:"):
            continue
        meta = inst.get(fid, {})
        cur = fin.to_gbp(book["price_map"].get(fid),
                         meta.get("price_unit", "pound"),
                         meta.get("currency", "GBP"), rates["USD"], rates)
        res = fin.position_pnl(g, cur)
        if res.get("qty", 0) > 0:
            out[fid] = res
    return out


def _snapshot_on_or_before(target: date) -> str | None:
    for opt in repo.snapshot_options():
        d = opt["value"]
        if d != "none" and pd.Timestamp(d).date() <= target:
            return d                       # options are newest first
    return None


# --- sections -------------------------------------------------------------------

def _investments_total(book) -> float:
    inv, _ = _split(book["valued"])
    held = val.total(inv["value"]) if inv is not None and not inv.empty else 0
    return held + (book["cash"] or 0)


def summary(book) -> str:
    inv, prop = _split(book["valued"])
    total_inv = _investments_total(book)
    prop_total = val.total(prop["value"]) if prop is not None \
        and not prop.empty else 0.0
    lines = [
        f"- Investments: {_gbp(total_inv)} (of which cash "
        f"{_gbp(book['cash'])})",
    ]
    if prop is not None and not prop.empty:
        parts = ", ".join(f"{r.name} {_gbp(r.value)}"
                          for r in prop.itertuples())
        lines.append(f"- Property: {_gbp(prop_total)} net ({parts})")
        lines.append(f"- Net worth: {_gbp(total_inv + prop_total)}")

    tiles = daymove.leaves(inv, book["moves"])
    if not tiles.empty:
        s = daymove.summary(tiles)
        stale = int(tiles["stale"].sum())
        note = (f"; {stale} holding(s) not yet priced today use their last "
                "move" if stale else "")
        lines.append(f"- Latest day move: {_pct(s['move'], 2)} "
                     f"({_gbp(s['change'])}){note}")

    rows = []
    today = date.today()
    for label, target in [("1 week", today - timedelta(days=7)),
                          ("1 month", today - timedelta(days=30)),
                          ("Year to date", date(today.year - 1, 12, 31))]:
        snap = _snapshot_on_or_before(target)
        if not snap or any(r[1] == pd.Timestamp(snap).strftime("%d %b %Y")
                           for r in rows):
            continue                       # no snapshot, or the same one again
        then = sum(v for f, v in repo.snapshot_values(snap).items()
                   if v and not str(f).startswith(PROPERTY))
        if not then:
            continue
        rows.append([label, pd.Timestamp(snap).strftime("%d %b %Y"),
                     _gbp(then), _gbp(total_inv - then),
                     _pct((total_inv / then - 1) * 100)])
    out = "## Summary\n\n" + "\n".join(lines)
    if rows:
        out += ("\n\nInvestments against past snapshots (changes include "
                "money added or taken out, so they are not returns):\n\n"
                + table(["Period", "Snapshot", "Then", "Change", "Change %"],
                        rows, {2, 3, 4}))
    return out


def holdings(book) -> str:
    inv, _ = _split(book["valued"])
    total = _investments_total(book)
    if inv is None or inv.empty:
        return "## Holdings\n\n_No holdings._"
    accounts = _accounts_by_fund()
    pnl = _pnl(book)
    try:
        rates = {k: v.xirr for k, v in roce.roce_map().items()}
    except Exception:                                   # noqa: BLE001
        rates = {}                                      # brief still builds
    moves = (book["moves"].set_index("fund_id")
             if not book["moves"].empty else pd.DataFrame())
    rows, stale_any = [], False
    for r in inv.sort_values("value", ascending=False,
                             na_position="last").itertuples():
        ret = book["returns"].get(r.fund_id, {})
        day = "—"
        if r.fund_id in moves.index:
            m = moves.loc[r.fund_id]
            if m["move_date"] is not None and not pd.isna(m["move_date"]):
                day = _pct(m["move"], 2)
                if m["stale"]:
                    day += f" ({pd.Timestamp(m['move_date']):%d %b})"
                    stale_any = True
        p = pnl.get(r.fund_id) or {}
        rate = rates.get(r.fund_id)
        rows.append([
            r.name, r.fund_id, r.asset_type, r.category,
            accounts.get(r.fund_id, "—"),
            _pct(r.value / total * 100 if total and r.value else None,
                 1, sign=False),
            _gbp(r.value), day, _pct(ret.get("1M")), _pct(ret.get("YTD")),
            _gbp(p.get("pnl")),
            _pct(rate * 100 if rate is not None else None),
        ])
    if book["cash"]:
        rows.append(["Cash", "CASH", "Cash", "Cash", "—",
                     _pct(book["cash"] / total * 100, 1, sign=False),
                     _gbp(book["cash"]), "—", "—", "—", "—", "—"])
    notes = ["Weight is of investments (holdings plus cash).",
             "1M and YTD are price returns in each instrument's own "
             "currency.",
             "P&L is in GBP: value today plus money taken out (sales, "
             "dividends), less money put in. XIRR is the yearly "
             "money-weighted return on those cash flows; under 180 days "
             "held it is not reliable."]
    if stale_any:
        notes.append("A date after a day move means the holding has not "
                      "been priced today (funds priced after the close); "
                      "the move shown is its latest.")
    return ("## Holdings\n\n" + table(
        ["Holding", "ID", "Type", "Category", "Account", "Weight", "Value",
         "Day", "1M", "YTD", "P&L", "XIRR"], rows,
        {5, 6, 7, 8, 9, 10, 11}) + "\n\n" + " ".join(notes))


def allocation(book) -> str:
    inv, _ = _split(book["valued"])
    total = _investments_total(book)
    if not total:
        return "## Allocation\n\n_No holdings._"
    by_type = {}
    for r in inv.itertuples():
        if r.value:
            by_type[r.asset_type] = by_type.get(r.asset_type, 0) + r.value
    if book["cash"]:
        by_type["Cash"] = by_type.get("Cash", 0) + book["cash"]
    t_rows = [[k, _gbp(v), _pct(v / total * 100, 1, sign=False)]
              for k, v in sorted(by_type.items(), key=lambda kv: -kv[1])]

    inst, pm, rates = book["instruments"], book["price_map"], book["rates"]
    by_acc = {}
    for r in repo.account_positions().itertuples():
        if str(r.fund_id).startswith(PROPERTY):
            continue
        price = val.holding_price_gbp(r.fund_id, inst, pm, rates["USD"],
                                      rates)
        if price is None or pd.isna(price):
            continue
        name = r.account or "Unassigned"
        by_acc[name] = by_acc.get(name, 0.0) + price * float(r.units)
    for acc in repo.cash_accounts().to_dict("records"):
        v = val.cash_to_gbp(float(acc.get("amount") or 0),
                            acc.get("currency") or "GBP", rates)
        by_acc[acc.get("name")] = by_acc.get(acc.get("name"), 0.0) + v
    acc_total = sum(by_acc.values()) or 1
    a_rows = [[k, _gbp(v), _pct(v / acc_total * 100, 1, sign=False)]
              for k, v in sorted(by_acc.items(), key=lambda kv: -kv[1])]
    return ("## Allocation\n\nBy asset type:\n\n"
            + table(["Asset type", "Value", "Weight"], t_rows, {1, 2})
            + "\n\nBy account (holdings and cash in each):\n\n"
            + table(["Account", "Value", "Weight"], a_rows, {1, 2}))


def transactions(book, days: int = TXN_DAYS) -> str:
    since = (date.today() - timedelta(days=days)).isoformat()
    df = repo.transactions_filtered(date_from=since)
    head = f"## Recent transactions (last {days} days)\n\n"
    if df.empty:
        return head + "_None._"
    rows = []
    for r in df.itertuples():
        if str(r.fund_id).startswith(PROPERTY):
            continue
        unit = r.price_unit or "pound"
        if r.type == "DIVIDEND":
            gbp = fin.txn_price_to_gbp(r.quantity, r.currency, r.fx_rate)
            qty, price = "—", "—"
        else:
            gbp = float(r.quantity) * fin.txn_price_to_gbp(
                r.price, r.currency, r.fx_rate, unit)
            qty = _num(r.quantity, 4).rstrip("0").rstrip(".")
            shown = _num(r.price, 4).rstrip("0").rstrip(".")
            price = (f"{shown}p" if unit == "pence"
                     else f"{shown} {r.currency or ''}")
        rows.append([pd.Timestamp(r.trade_date).strftime("%d %b %Y"), r.type,
                     r.name or r.fund_id, r.account or "—", qty,
                     price.strip(), _gbp(gbp)])
    return head + table(["Date", "Type", "Holding", "Account", "Quantity",
                         "Price", "GBP"], rows, {4, 5, 6})


def _history(series_id: str, since: str) -> pd.Series:
    if series_id.startswith("YF:"):
        df = repo.price_series(series_id, since)
        if df.empty:
            return pd.Series(dtype=float)
        return pd.Series(df["close"].to_numpy(dtype=float),
                         index=pd.to_datetime(df["date"]))
    df = macro.observations(series_id, since)
    if df.empty:
        return pd.Series(dtype=float)
    return df["value"].astype(float)


def _at_or_before(s: pd.Series, when) -> float | None:
    prior = s[s.index <= when]
    return float(prior.iloc[-1]) if not prior.empty else None


def _change(now, then, kind):
    if now is None or then is None:
        return "—"
    if kind == "price":
        return _pct((now / then - 1) * 100) if then else "—"
    if kind == "rate":
        return f"{(now - then) * 100:+.0f}bp"
    return f"{now - then:+.1f}"


def market(book=None) -> str:
    since = (date.today() - timedelta(days=380)).isoformat()
    ytd = pd.Timestamp(fin.ytd_date())
    rows = []
    for sid, label, kind in MARKET:
        try:
            s = _history(sid, since).dropna()
        except Exception:
            continue
        if s.empty:
            continue
        last_day, now = s.index[-1], float(s.iloc[-1])
        prev = float(s.iloc[-2]) if len(s) > 1 else None
        year = s[s.index >= last_day - pd.Timedelta(days=365)]
        dp = 0 if kind == "level" and abs(now) >= 100 else 2
        rows.append([
            label, _num(now, dp), last_day.strftime("%d %b"),
            _change(now, prev, kind),
            _change(now, _at_or_before(s, last_day - pd.Timedelta(days=30)),
                    kind),
            _change(now, _at_or_before(s, ytd), kind),
            f"{_num(year.min(), dp)} – {_num(year.max(), dp)}",
        ])
    return ("## Market context\n\n"
            + table(["Indicator", "Latest", "As of", "1D", "1M", "YTD",
                     "1Y range"], rows, {1, 3, 4, 5, 6})
            + "\n\nIndices, FX and commodities change in %, VIX and Fear & "
              "Greed in points, yields in basis points.")


BUILDERS = {"summary": summary, "holdings": holdings,
            "allocation": allocation, "transactions": transactions,
            "market": market}


def build(sections=None, now: datetime | None = None) -> str:
    """The brief, with the chosen sections in SECTIONS order."""
    chosen = [k for k, _ in SECTIONS if k in set(sections or DEFAULT)]
    now = now or datetime.now()
    book = load() if set(chosen) - {"market"} else {}
    head = [f"# Portfolio brief - {now:%d %b %Y %H:%M}", ""]
    if book.get("as_of") is not None:
        head.append(f"From Pusula. Values in GBP; prices up to "
                    f"{pd.Timestamp(book['as_of']):%d %b %Y}.")
    else:
        head.append("From Pusula. Values in GBP.")
    parts = ["\n".join(head)]
    for key in chosen:
        try:
            parts.append(BUILDERS[key](book))
        except Exception as err:        # one broken section must not cost the rest
            title = dict(SECTIONS)[key]
            parts.append(f"## {title}\n\n_Could not build this section: "
                         f"{type(err).__name__}: {err}_")
    return "\n\n".join(parts) + "\n"
