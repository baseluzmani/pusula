"""
core.roce
=========

Position engine for the P&L ROCI tab: P&L, market-value exposure and
money-weighted return (XIRR) per instrument and for a basket. Read-only;
writes nothing to the database. Nothing here knows about Dash.

The module name is historical: it began as a return-on-capital-employed
engine. ROCE was replaced by XIRR in Dec 2026, because ROCE divides by a
cost-based capital figure and reads oddly once profits have been taken out,
while XIRR works straight from the dated cash flows.


METRIC CONTRACT
---------------
    total_pnl        value today + everything taken out (sell proceeds,
                     dividends) - everything paid in (buys, commission)
    days_deployed    Count of calendar days with units held at the close.
    daily_value      Market value in GBP at each day's close, units held x
                     that day's GBP close (carried forward over weekends and
                     holidays). A held day with no close yet uses book cost
                     instead and is counted in value_gap_days.
    avg_value        mean of daily_value over the held days
    peak_value       max of daily_value
    value            market value today (0 once sold out)
    flows            dated GBP cash flows: buys negative, sells and dividends
                     positive, today's value added as a final inflow while
                     anything is held. Same-date flows are summed.
    xirr             the annual rate r that makes the present value of flows
                     zero:  sum(cf_i / (1 + r) ** (days_i / 365)) = 0
    period_return    (1 + xirr) ** (held_days / 365) - 1: the XIRR compounded
                     over the time money was actually in the position. A
                     stretch with nothing held (sold, bought back months
                     later) does not count, so it is not charged the rate.
                     held_days = days held at the close, less today's close
                     while still held (today has not run overnight yet).

Aggregation across instruments:

    basket daily_value   = SUMMED series; avg and peak are taken on the sum
    basket days          = days where the summed value > 0   (union, not sum)
    basket flows         = members' flows pooled by date, one XIRR solved
                           on them - never an average of member rates


COST METHOD
-----------
Weighted average cost is still walked, but only feeds the figures that need
a cost: book cost for days with no price, fx_pnl and net cost per unit.
Within a single date, buys are processed before sells. That is
deterministic and it avoids a transient short position on same-day round
trips (e.g. the 2026-06-25 buy 1,000 / sell 2,000 pair in wheat).

Dividends are cash in: a positive flow for XIRR and part of total_pnl.

The engine always runs over the FULL ledger. There is no date filter on this
page by design: a windowed return needs an opening value, which is a
separate problem.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from core import db
from core import finance as fin
from core import risk as risk_engine
from core import valuation
from core.repo import portfolio as repo

# --------------------------------------------------------------------------
# 1. DATA ACCESS
# --------------------------------------------------------------------------
# Built against the real schema:
#   transactions(id, fund_id, account, trade_date, type, quantity, price,
#                currency, fx_rate, commission)
#   instruments(fund_id, name, ..., currency, price_unit, category, active, ...)
#   prices(id, fund_id, date, open, high, low, close, volume)
#
# quantity is always positive; direction comes from `type`.
# price is in `currency` and in the unit given by instruments.price_unit, so
# pence-quoted lines (HSBC, BHP, Shell) divide by 100.
# fx_rate is units of `currency` per GBP: GBP cost = native / fx_rate.

# Reads go through core.db.query, which opens the file read-only (mode=ro),
# applies the lock timeout and guarantees the connection is closed. This module
# therefore has no connection handling of its own and no DB_PATH: both come
# from core.config via core.db, exactly like every other reader.

# Commission: GBP trades carry a flat 4.00, which is clearly sterling. On a
# USD trade it is ambiguous. True = treat it as trade currency and convert.
# Flip if your broker bills commission in GBP regardless.
COMMISSION_IN_TRADE_CCY = True

# price_unit values meaning "minor units" (pence, cents) rather than major.
# Listed explicitly so an unrecognised price_unit shows up as unconverted
# rather than silently wrong. "gbp" and "usd" are major units, not here.
MINOR_UNITS = {"gbx", "p", "pence", "gbp_pence", "usc", "cents"}

# Pseudo-instruments with no cost basis in the sense the engine assumes.
EXCLUDED = {"CASH:TOTAL", "ASSET:HOUSE", "LIABILITY:MORTGAGE"}


TRADES_SQL = """
    SELECT t.trade_date                          AS date,
           t.fund_id                             AS instrument,
           COALESCE(i.name, t.fund_id)           AS name,
           UPPER(t.type)                         AS type,
           t.quantity                            AS raw_qty,
           t.price                               AS price,
           UPPER(COALESCE(t.currency, 'GBP'))    AS currency,
           COALESCE(t.fx_rate, 1.0)              AS fx_rate,
           COALESCE(t.commission, 0.0)           AS commission,
           LOWER(COALESCE(i.price_unit, ''))     AS price_unit
    FROM transactions t
    LEFT JOIN instruments i ON i.fund_id = t.fund_id
    WHERE UPPER(t.type) IN ('BUY', 'SELL', 'DIVIDEND')
    ORDER BY t.trade_date, t.id
"""


def load_trades() -> pd.DataFrame:
    """Full ledger, with a signed GBP cash_flow including commission.

    Returns columns: date, instrument, name, type, qty (signed, always 0 for
    DIVIDEND), cash_flow (signed: negative on a buy, positive on a sell or a
    dividend), cash_flow_native, currency, px_native (fill price per unit in
    major units of the trade currency, before commission).

    DIVIDEND rows carry the cash amount in raw_qty with price pinned to 1.0
    by add_transaction - the same convention core.finance.position_pnl
    relies on. They never move qty; compute_position() applies them to book
    cost only, not the share count.
    """
    df = db.query(TRADES_SQL)

    df = df[~df["instrument"].isin(EXCLUDED)].copy()
    df["date"] = pd.to_datetime(df["date"])
    is_div = df["type"] == "DIVIDEND"

    df["qty"] = df["raw_qty"].where(df["type"] == "BUY", -df["raw_qty"])
    df.loc[is_div, "qty"] = 0.0

    # Pence/cents -> major units. A dividend's cash amount is always entered
    # in major units regardless of how the instrument itself is quoted, so
    # the pence conversion is skipped for DIVIDEND rows (mirrors
    # core.finance.position_pnl, which forces price_unit="pound" for these).
    unit = df["price_unit"].str.strip().isin(MINOR_UNITS).map({True: 100.0, False: 1.0})
    unit = unit.where(~is_div, 1.0)
    fx = df["fx_rate"].replace(0, 1.0).fillna(1.0)

    gross_gbp = df["raw_qty"].abs() * df["price"] / unit / fx
    comm_gbp = df["commission"] / (fx if COMMISSION_IN_TRADE_CCY else 1.0)

    # qty > 0 is a buy (cash out). DIVIDEND rows have qty == 0, so they fall
    # into the same branch as a sell: cash in, which is what a dividend is.
    df["cash_flow"] = (-(gross_gbp + comm_gbp)).where(df["qty"] > 0, gross_gbp - comm_gbp)

    # Same cash flow, but never divided by fx_rate - what the trade (or
    # dividend) actually cost/raised in its own currency. Used only for the
    # fx_pnl column: a second WAC walk over these, in compute_position,
    # isolates the local (currency-neutral) return so FX can be read off as
    # the residual against the GBP total_pnl above. Mirrors gross_gbp exactly
    # - raw_qty (not qty) so DIVIDEND rows, which have qty==0, still carry
    # their amount through; reuses the same is_div-adjusted `unit`.
    # gross_gbp/comm_gbp above are untouched.
    gross_native = df["raw_qty"].abs() * df["price"] / unit
    comm_native = df["commission"] if COMMISSION_IN_TRADE_CCY else df["commission"] * fx
    df["cash_flow_native"] = (-(gross_native + comm_native)).where(
        df["qty"] > 0, gross_native - comm_native
    )

    # The fill price itself, in major units of the trade currency and before
    # commission. Feeds the "since last buy / sell" returns only; nothing in
    # the P&L walk reads it. Blank on DIVIDEND rows, whose price is a 1.0
    # placeholder rather than a price.
    df["px_native"] = (df["price"] / unit).where(~is_div)

    return df[
        ["date", "instrument", "name", "type", "qty", "cash_flow",
         "cash_flow_native", "currency", "px_native"]
    ].dropna(subset=["qty", "cash_flow"])


def load_latest_prices() -> tuple[dict[str, float], list[str], list[str]]:
    """Latest mark per instrument, in GBP, from the same source as every
    other tab.

    This used to run its own SQL and convert non-GBP instruments using the FX
    rate stored on that instrument's most recent trade. That is a historical
    rate, so this page drifted from the P&L tab by however far sterling had
    moved since the last trade - 5.6% on SEMI.L, which turned a -1,750
    position into a -6,190 one.

    Marks now come from core.valuation.holding_price_gbp, which applies the
    live cross from YF:GBPUSD=X, so the two pages agree by construction.
    Historical FX still governs cost: each transaction's own fx_rate is used
    in load_trades, which is correct and unchanged. Current value at current
    rates, historical cost at historical rates.

    Returns (prices, approximated, unpriceable). `approximated` is kept so the
    page's banner keeps working but is now always empty - no mark is an
    approximation any more. `unpriceable` lists instruments with no usable GBP
    price; they are omitted from the dict rather than given a zero, because a
    zero mark silently reports an open position as a total loss.
    """
    price_frame = repo.latest_prices()
    instruments = repo.instruments()
    rates = fin.fx_rates(price_frame)
    price_map = fin.latest_price_map(price_frame)

    out: dict[str, float] = {}
    unpriceable: list[str] = []
    for fund_id in price_map:
        if fund_id in EXCLUDED:
            continue
        gbp = valuation.holding_price_gbp(
            fund_id, instruments, price_map, rates["USD"], rates)
        if gbp is None or pd.isna(gbp):
            unpriceable.append(fund_id)
        else:
            out[fund_id] = float(gbp)
    return out, [], unpriceable


# --------------------------------------------------------------------------
# 2. ENGINE
# --------------------------------------------------------------------------

@dataclass
class Position:
    instrument: str
    name: str
    qty: float
    book_cost: float
    wac: float
    realised: float
    unrealised: float
    total_pnl: float
    daily_book: pd.Series
    days_deployed: int
    latest_price: float
    realised_events: pd.Series = field(repr=False, default_factory=pd.Series)

    # Exposure: market value in GBP. See METRIC CONTRACT.
    daily_value: pd.Series = field(repr=False, default_factory=pd.Series)
    value: float = 0.0
    avg_value: float = 0.0
    peak_value: float = 0.0
    # Held days with no close to value them, valued at book cost instead.
    value_gap_days: int = 0

    # Money-weighted return. None when it cannot be solved: no mark, a
    # same-day round trip (no time passes), or flows all one sign.
    flows: pd.Series = field(repr=False, default_factory=pd.Series)
    xirr: float | None = None
    period_return: float | None = None
    start_date: pd.Timestamp | None = None
    end_date: pd.Timestamp | None = None

    # False when an OPEN position has no usable mark, so unrealised P&L is
    # unknown rather than zero. Such a position reports realised P&L only and
    # is left out of basket aggregation. A closed position needs no mark, so it
    # stays priced=True.
    priced: bool = True

    # Set when the ledger for this instrument could not be walked (e.g. a sell
    # with no matching buy). The position is returned with zeros so one bad
    # ledger cannot take down the whole page.
    error: str = ""

    # Trade currency, as recorded on the ledger. "GBP" for every column above
    # except fx_pnl, which is exactly 0.0 for GBP positions.
    currency: str = "GBP"

    # GBP P&L attributable to currency movement, isolated by re-running the
    # same WAC walk (dividends included, exactly as the main walk treats them
    # - booked straight to realised, no book-cost reduction) in the
    # instrument's own currency, then converting that local return to GBP at
    # TODAY's rate. Whatever total_pnl contains beyond that
    # local-return-at-today's-rate is, by construction, the FX effect. Does
    # not change realised/unrealised/total_pnl/roce_* above.
    fx_pnl: float = 0.0

    # Net cost per unit held, in the instrument's own major unit (pounds,
    # dollars, lira - never pence). Everything paid in, less everything taken
    # out (sell proceeds and dividends), divided by the units still held:
    #     (native book cost - native realised) / qty
    # i.e. the break-even price for what is left. Can go below zero once a
    # position has paid for itself. 0.0 when nothing is held.
    net_cost_native: float = 0.0

    # Start of the current holding: the date qty last went from zero to
    # positive. None when nothing is held.
    held_since: pd.Timestamp | None = None

    # Last trade on each side, for the "since last buy / sell" columns. Dates
    # are trade dates. Prices are the fill in the instrument's own major unit
    # (pounds, dollars, lira - never pence), before commission, weighted by
    # quantity when several fills share that date. None when there is no such
    # trade, or the ledger has no usable price for it.
    last_buy_date: pd.Timestamp | None = None
    last_buy_px: float | None = None
    last_sell_date: pd.Timestamp | None = None
    last_sell_px: float | None = None

    # Today's price on the same basis as those fills, and the date of the close
    # it came from. None when there is no mark.
    mark_native: float | None = None
    mark_date: pd.Timestamp | None = None

    @property
    def ret_since_buy(self) -> float | None:
        """Price move from the last buy to today, in the instrument's own
        currency. Dividends and FX are not in it."""
        return _since(self.mark_native, self.last_buy_px)

    @property
    def ret_since_sell(self) -> float | None:
        """Price move from the last sell to today. Positive means the price
        has risen since you sold."""
        return _since(self.mark_native, self.last_sell_px)

    @property
    def status(self) -> str:
        if self.error:
            return "error"
        if not self.priced:
            return "unpriced"
        return "closed" if self.qty == 0 else "open"


def _since(mark: float | None, fill: float | None) -> float | None:
    """Simple return from a fill price to the mark. None if either is missing."""
    if mark is None or fill is None or pd.isna(mark) or pd.isna(fill) or fill <= 0:
        return None
    return float(mark) / float(fill) - 1.0


def _last_fill(side: pd.DataFrame) -> tuple[pd.Timestamp | None, float | None]:
    """(date, price) of the latest trade in `side` - all buys or all sells.

    Several fills on that date are combined into one quantity-weighted price.
    Fills with no usable price are skipped; if none is usable the date is
    still returned, with price None.
    """
    if side.empty:
        return None, None
    day = side[side["date"] == side["date"].max()]
    date = pd.Timestamp(day["date"].iloc[0])
    if "px_native" not in day.columns:
        return date, None
    qty = day["qty"].abs()
    px = day["px_native"]
    ok = px.notna() & (px > 0) & (qty > 0)
    if not ok.any():
        return date, None
    return date, float((qty[ok] * px[ok]).sum() / qty[ok].sum())


# --------------------------------------------------------------------------
# XIRR
# --------------------------------------------------------------------------

DAYS_IN_YEAR = 365.0

# Solved for x = ln(1 + r) on this range, so r runs from about -100% to a
# huge number. A few days' holding annualises to absurd rates; beyond the
# range the rate is reported as None rather than as a wrong finite figure.
_X_GRID = np.linspace(-30.0, 30.0, 3001)


def _years(index: pd.DatetimeIndex) -> np.ndarray:
    return ((index - index[0]).days.to_numpy(dtype=float)) / DAYS_IN_YEAR


def npv(flows: pd.Series, rate: float) -> float:
    """Present value at the first flow's date, at an annual rate."""
    f = flows.groupby(level=0).sum().sort_index()
    if f.empty:
        return 0.0
    t = _years(pd.DatetimeIndex(f.index))
    return float(np.sum(f.to_numpy(dtype=float) * np.exp(-np.log1p(rate) * t)))


def xirr(flows: pd.Series) -> float | None:
    """Annual money-weighted return of dated cash flows (Excel's XIRR).

    flows: GBP amounts on dates, negative = money in, positive = money out
    (or today's value). Same-date amounts are summed.

    Several roots are possible in principle when flows change sign many
    times; the one closest to 0% is returned, which is the conventional
    choice. None when there is no root: fewer than two dates, flows all one
    sign, or a rate outside the solver's range.
    """
    f = flows.groupby(level=0).sum().sort_index()
    f = f[f.abs() > 1e-9]
    if len(f) < 2 or (f > 0).all() or (f < 0).all():
        return None
    t = _years(pd.DatetimeIndex(f.index))
    if t[-1] <= 0:
        return None
    v = f.to_numpy(dtype=float)

    def value(x: np.ndarray | float):
        return np.exp(-np.multiply.outer(x, t)) @ v

    on_grid = value(_X_GRID)
    sign = np.sign(on_grid)
    brackets = np.nonzero(sign[:-1] * sign[1:] <= 0)[0]
    if brackets.size == 0:
        return None
    # The bracket nearest x = 0, i.e. the rate nearest 0%.
    i = brackets[np.argmin(np.abs(_X_GRID[brackets]))]
    lo, hi = _X_GRID[i], _X_GRID[i + 1]
    f_lo = on_grid[i]
    for _ in range(100):
        mid = (lo + hi) / 2
        f_mid = value(mid)
        if (f_mid > 0) == (f_lo > 0):
            lo, f_lo = mid, f_mid
        else:
            hi = mid
    return float(np.expm1((lo + hi) / 2))


def held_days(days_deployed: int, still_held: bool) -> int:
    """Days money was in the position: closes held, less today's while
    still held, since today has not yet run overnight."""
    return max(days_deployed - (1 if still_held else 0), 0)


def period_return(rate: float | None, days: int) -> float | None:
    """The return an annual rate implies over `days` days held.

    Days held, not the calendar span from first to last trade: a position
    sold and bought back months later had no money in it in between, and
    compounding the rate over that gap would overstate the gain or loss.
    """
    if rate is None or days <= 0:
        return None
    return float((1.0 + rate) ** (days / DAYS_IN_YEAR) - 1.0)


def _exposure(qty_daily: pd.Series, book_daily: pd.Series,
              closes_gbp: pd.Series | None) -> tuple[pd.Series, int]:
    """Daily market value: units at the close x that day's GBP close.

    Closes are carried forward over days without one. A held day before the
    first close is valued at book cost and counted in the returned gap count.
    Days with nothing held are zero.
    """
    idx = qty_daily.index
    held = qty_daily > 1e-9
    if closes_gbp is not None and not closes_gbp.empty:
        c = closes_gbp[~closes_gbp.index.duplicated(keep="last")].sort_index()
        px = c.reindex(c.index.union(idx)).ffill().reindex(idx)
    else:
        px = pd.Series(np.nan, index=idx)
    value = qty_daily * px
    gap = held & px.isna()
    value[gap] = book_daily[gap]
    value[~held] = 0.0
    return value.astype(float), int(gap.sum())


def compute_position(
    trades: pd.DataFrame,
    latest_price: float | None,
    asof: pd.Timestamp,
    instrument: str = "",
    name: str = "",
    *,
    currency: str = "GBP",
    native_latest_price: float | None = None,
    fx_now: float = 1.0,
    mark_date: pd.Timestamp | None = None,
    closes_gbp: pd.Series | None = None,
) -> Position:
    """Run weighted-average-cost over one instrument's full ledger.

    latest_price may be None, meaning "no mark available". For a position that
    closed flat this is harmless - unrealised is genuinely zero. For an open
    position it is not: unrealised is unknown, so the position reports realised
    P&L only and comes back with priced=False.

    currency/native_latest_price/fx_now are only used to compute fx_pnl and
    default to values that make it exactly 0.0 - existing callers that don't
    pass them (tests, why_disagree.py) are unaffected.

    closes_gbp: daily GBP closes (date-indexed) for the exposure columns.
    Without them every held day is valued at book cost, except today, which
    uses latest_price.
    """
    t = trades.copy()
    # Buys (0) before sells (1) within the same date. See COST METHOD above.
    t["_order"] = (t["qty"] < 0).astype(int)
    t = t.sort_values(["date", "_order"], kind="stable")

    qty = book = realised = cost_of_sold = 0.0
    held_since: pd.Timestamp | None = None
    realised_events: list[tuple[pd.Timestamp, float]] = []
    book_points: list[tuple[pd.Timestamp, float]] = []
    qty_points: list[tuple[pd.Timestamp, float]] = []

    for row in t.itertuples():
        if row.qty > 0:
            if qty == 0:
                held_since = pd.Timestamp(row.date)
            book += -row.cash_flow          # cash_flow is negative on a buy
            qty += row.qty
        elif row.qty < 0:
            sell_qty = -row.qty
            if sell_qty > qty + 1e-9:
                raise ValueError(
                    f"{instrument}: sell of {sell_qty:,.0f} on "
                    f"{row.date:%Y-%m-%d} exceeds holding of {qty:,.0f}. "
                    "Ledger is incomplete or an opening balance is missing."
                )
            wac = book / qty
            released = sell_qty * wac
            realised += row.cash_flow - released   # cash_flow positive on a sell
            cost_of_sold += released
            book -= released
            qty -= sell_qty

            realised_events.append((row.date, row.cash_flow - released))

        else:
            # Dividend: cash in, position unchanged. Booked to realised rather
            # than netted off book cost, so avg cost keeps meaning what it says
            # and a long-held income position cannot drive its own book cost
            # negative. For XIRR it is simply a positive cash flow.
            realised += row.cash_flow
            realised_events.append((row.date, row.cash_flow))

        # Snap float dust to zero so a flat position reads as genuinely flat.
        if abs(qty) < 1e-9:
            qty = book = 0.0
            held_since = None

        book_points.append((row.date, book))
        qty_points.append((row.date, qty))

    # Daily book-cost series. dict() keeps the LAST value per date, which is
    # exactly the end-of-day book cost we want when a date has several trades.
    bp = pd.Series(dict(book_points))
    bp.index = pd.to_datetime(bp.index)
    idx = pd.date_range(bp.index.min(), asof, freq="D")
    daily = bp.sort_index().reindex(idx, method="ffill").fillna(0.0)

    days_deployed = int((daily > 0).sum())

    # An open position with no mark has unknown unrealised P&L. Report realised
    # only and flag it, rather than marking the position to zero - which would
    # show the entire book cost as a loss.
    priced = bool(qty == 0 or latest_price is not None)
    if priced:
        unrealised = qty * (latest_price or 0.0) - book
    else:
        unrealised = 0.0
    total_pnl = realised + unrealised

    # Exposure: daily market value. Today uses the live mark (live FX), the
    # same figure as the Value column elsewhere, so Peak is never below Cur.
    qd = pd.Series(dict(qty_points))
    qd.index = pd.to_datetime(qd.index)
    qty_daily = qd.sort_index().reindex(idx, method="ffill").fillna(0.0)
    daily_value, value_gap_days = _exposure(qty_daily, daily, closes_gbp)
    if qty > 0 and priced and len(daily_value):
        daily_value.iloc[-1] = qty * latest_price
    value = (qty * latest_price if qty > 0 and priced
             else float(daily_value.iloc[-1]) if qty > 0 and len(daily_value)
             else 0.0)
    held_value = daily_value[qty_daily > 1e-9]
    avg_value = float(held_value.mean()) if len(held_value) else 0.0
    peak_value = float(daily_value.max()) if len(daily_value) else 0.0

    # Money-weighted return: the ledger's dated cash flows, plus today's
    # value as a final inflow while anything is held. Unknown for an open
    # position with no mark.
    flows = t.groupby("date")["cash_flow"].sum()
    flows.index = pd.to_datetime(flows.index)
    start_date = pd.Timestamp(flows.index.min()) if len(flows) else None
    end_date = asof if qty > 0 else (pd.Timestamp(flows.index.max())
                                     if len(flows) else None)
    if qty > 0 and priced:
        flows = flows.add(pd.Series({asof: value}), fill_value=0.0)
    rate = xirr(flows) if priced else None

    # FX P&L: identical walk - dividend branch included, treated exactly the
    # same way as the main walk above (booked to realised, book cost
    # untouched) - run again on the native (non-FX-converted) cash flows,
    # giving local_pnl in the instrument's own currency. Converting that at
    # TODAY's rate - not the historic per-trade rates used for book/realised
    # above - and comparing to total_pnl isolates the currency effect as a
    # residual. GBP positions skip this: fx_pnl is exactly 0.0, not a
    # rounding artefact of walking the same numbers twice.
    # The native walk now also feeds net_cost_native, so it runs for every
    # position; only the fx_pnl part is skipped for GBP.
    fx_pnl = 0.0
    net_cost_native = 0.0
    if "cash_flow_native" in t.columns:
        nqty = nbook = nrealised = 0.0
        for row in t.itertuples():
            if row.qty > 0:
                nbook += -row.cash_flow_native
                nqty += row.qty
            elif row.qty < 0:
                nsell_qty = -row.qty
                nwac = nbook / nqty if nqty else 0.0
                nreleased = nsell_qty * nwac
                nrealised += row.cash_flow_native - nreleased
                nbook -= nreleased
                nqty -= nsell_qty
            else:
                # Dividend, mirroring the main walk's else branch exactly:
                # cash in, book cost untouched.
                nrealised += row.cash_flow_native
            if abs(nqty) < 1e-9:
                nqty = nbook = 0.0
        if nqty > 0:
            net_cost_native = (nbook - nrealised) / nqty
        if currency != "GBP":
            nunrealised = (nqty * (native_latest_price or 0.0) - nbook) if priced else 0.0
            local_pnl_gbp = (nrealised + nunrealised) / fx_now if fx_now else 0.0
            fx_pnl = total_pnl - local_pnl_gbp

    # Last buy / last sell, and the mark they are measured against. For a GBP
    # position that is the same GBP mark the unrealised column uses; for any
    # other currency it is the native close fx_pnl uses. Either way it is on
    # the ledger price's own scale, so the ratio needs no FX.
    buys, sells = t[t["qty"] > 0], t[t["qty"] < 0]
    last_buy_date, last_buy_px = _last_fill(buys)
    last_sell_date, last_sell_px = _last_fill(sells)
    mark_native = latest_price if currency == "GBP" else native_latest_price

    return Position(
        instrument=instrument,
        name=name,
        qty=qty,
        book_cost=book,
        wac=book / qty if qty else 0.0,
        realised=realised,
        unrealised=unrealised,
        total_pnl=total_pnl,
        daily_book=daily,
        days_deployed=days_deployed,
        latest_price=float(latest_price) if latest_price is not None else 0.0,
        daily_value=daily_value,
        value=value,
        avg_value=avg_value,
        peak_value=peak_value,
        value_gap_days=value_gap_days,
        flows=flows,
        xirr=rate,
        period_return=period_return(rate, held_days(days_deployed, qty > 0)),
        start_date=start_date,
        end_date=end_date,
        currency=currency,
        fx_pnl=fx_pnl,
        net_cost_native=net_cost_native,
        held_since=held_since,
        last_buy_date=last_buy_date,
        last_buy_px=last_buy_px,
        last_sell_date=last_sell_date,
        last_sell_px=last_sell_px,
        mark_native=float(mark_native) if mark_native is not None else None,
        mark_date=pd.Timestamp(mark_date) if mark_date is not None else None,
        # Built from the list, not dict(...): two sells on the same date are two
        # events, and dict() would keep only the last one.
        realised_events=(
            pd.Series([v for _, v in realised_events],
                      index=pd.to_datetime([d for d, _ in realised_events]))
            if realised_events else pd.Series(dtype=float)
        ),
        priced=priced,
    )


def _native_fx_context() -> tuple[dict[str, float], dict[str, float],
                                  dict[str, pd.Timestamp]]:
    """Native latest price (major units, no FX) per instrument, current FX
    rates per currency code, and the date of each instrument's latest close.
    Used for fx_pnl and the since-last-trade returns - the GBP marks from
    load_latest_prices() are untouched. Re-reads latest_prices()/instruments()
    rather than extending load_latest_prices()'s return shape, which three
    test call sites and the page unpack as an exact 3-tuple.
    """
    price_frame = repo.latest_prices()
    instruments = repo.instruments()
    rates = fin.fx_rates(price_frame)
    price_map = fin.latest_price_map(price_frame)

    native_prices: dict[str, float] = {}
    for fund_id, raw in price_map.items():
        punit = str(instruments.get(fund_id, {}).get("price_unit", "")).strip().lower()
        unit = 100.0 if punit in MINOR_UNITS else 1.0
        native_prices[fund_id] = raw / unit

    mark_dates: dict[str, pd.Timestamp] = {}
    if not price_frame.empty:
        latest = pd.to_datetime(price_frame["date"]).groupby(price_frame["fund_id"]).max()
        mark_dates = latest.to_dict()

    return native_prices, rates, mark_dates


def compute_all(asof: pd.Timestamp | None = None,
                trades: pd.DataFrame | None = None,
                closes: "risk_engine.GbpCloses | None" = None) -> list[Position]:
    """Run the engine over every instrument in the ledger.

    trades and closes (core.risk.load_gbp_closes) can be passed in by a
    caller that already has them, so the page reads each only once.
    Sorted by market value today, then by average value for closed ones.
    """
    if trades is None:
        trades = load_trades()
    if closes is None:
        closes = risk_engine.load_gbp_closes(trades)
    prices, _approx, _unpriceable = load_latest_prices()
    native_prices, fx_rates_now, mark_dates = _native_fx_context()
    asof = pd.Timestamp(asof or pd.Timestamp.today().normalize())

    out = []
    for instrument, grp in trades.groupby("instrument", sort=False):
        name = grp["name"].iloc[-1]
        currency = grp["currency"].iloc[-1]
        try:
            out.append(
                compute_position(
                    grp,
                    # .get returns None for an instrument with no usable mark.
                    # That is the point: None means "unknown", 0.0 would mean
                    # "worthless".
                    latest_price=prices.get(instrument),
                    asof=asof,
                    instrument=instrument,
                    name=name,
                    currency=currency,
                    native_latest_price=native_prices.get(instrument),
                    fx_now=fx_rates_now.get(currency, 1.0),
                    mark_date=mark_dates.get(instrument),
                    closes_gbp=risk_engine.closes_series(closes, instrument),
                )
            )
        except ValueError as exc:
            # A broken ledger for one instrument must not take down the page.
            # Surface it as a row the user can see and fix.
            out.append(_error_position(instrument, name, str(exc)))
    return sorted(out, key=lambda p: (p.value, p.avg_value), reverse=True)


def _error_position(instrument: str, name: str, message: str) -> Position:
    """A zeroed placeholder carrying the reason the ledger could not be walked."""
    return Position(
        instrument=instrument, name=name, qty=0.0, book_cost=0.0, wac=0.0,
        realised=0.0, unrealised=0.0, total_pnl=0.0,
        daily_book=pd.Series(dtype=float), days_deployed=0, latest_price=0.0,
        priced=False, error=message,
    )


@dataclass
class Basket:
    daily_value: pd.Series
    flows: pd.Series
    total_pnl: float
    value: float
    days_deployed: int
    avg_value: float
    peak_value: float
    xirr: float | None
    period_return: float | None
    start_date: pd.Timestamp | None
    end_date: pd.Timestamp | None
    members: list[Position]
    # Positions left out because they have no mark or a broken ledger. The page
    # should show this count: a silently smaller basket is worse than a warning.
    excluded: list[Position] = field(default_factory=list)
    fx_pnl: float = 0.0


def aggregate(members: list[Position]) -> Basket | None:
    """Pool the daily values and the cash flows first, then compute once.
    Never average rates.

    Members with no mark (priced=False) or a ledger error are excluded, because
    their total P&L is unknown and folding a partial figure into the basket
    would misstate the return without saying so.
    """
    excluded = [p for p in members if not p.priced or p.error]
    members = [p for p in members if p.priced and not p.error]
    if not members:
        return None

    daily = (
        pd.DataFrame({p.instrument: p.daily_value for p in members})
        .fillna(0.0)
        .sum(axis=1)
        .sort_index()
    )
    held = daily[daily > 0]
    flows = pd.concat([p.flows for p in members]).groupby(level=0).sum().sort_index()
    starts = [p.start_date for p in members if p.start_date is not None]
    ends = [p.end_date for p in members if p.end_date is not None]
    start = min(starts) if starts else None
    end = max(ends) if ends else None
    rate = xirr(flows)

    return Basket(
        daily_value=daily,
        flows=flows,
        total_pnl=sum(p.total_pnl for p in members),
        value=sum(p.value for p in members),
        days_deployed=int(len(held)),
        avg_value=float(held.mean()) if len(held) else 0.0,
        peak_value=float(daily.max()) if len(daily) else 0.0,
        xirr=rate,
        period_return=period_return(
            rate, held_days(int(len(held)), any(p.qty > 0 for p in members))),
        start_date=start,
        end_date=end,
        members=members,
        excluded=excluded,
        fx_pnl=sum(p.fx_pnl for p in members),
    )


# --------------------------------------------------------------------------
# 3. VALIDATION
# --------------------------------------------------------------------------
# Two of these are genuinely independent of the WAC walk. Check 1 reconciles
# P&L straight from the ledger and the latest price without touching cost
# allocation at all, so it will catch an engine run on filtered data.

MIN_DAYS_TO_ANNUALISE = 180


def validate(members: list[Position], basket: Basket, trades: pd.DataFrame) -> list[tuple[str, bool, str]]:
    checks: list[tuple[str, bool, str]] = []

    # Reconcile only what the basket actually contains. Unpriced and errored
    # positions are reported separately in check 4 rather than failing check 1,
    # which would be a true statement about the wrong population.
    priced = basket.members

    # 1. total P&L == market value of what's left + net cash flow, per instrument
    worst = 0.0
    for p in priced:
        net_cash = float(trades.loc[trades["instrument"] == p.instrument, "cash_flow"].sum())
        expected = p.qty * p.latest_price + net_cash
        worst = max(worst, abs(expected - p.total_pnl))
    checks.append((
        "P&L reconciles to ledger and mark",
        worst < 0.01,
        f"largest difference £{worst:,.4f}",
    ))

    # 2. market value today is additive across instruments
    summed = sum(p.value for p in priced)
    diff = abs(summed - basket.value)
    checks.append((
        "Market value additive",
        diff < 0.01,
        f"£{summed:,.0f} vs £{basket.value:,.0f}",
    ))

    # 3. each XIRR actually solves its flows: present value at that rate is
    # zero, to within a millionth of the money that moved.
    worst_rel = 0.0
    for flows, rate in [(p.flows, p.xirr) for p in priced] + [(basket.flows, basket.xirr)]:
        if rate is None:
            continue
        scale = float(flows.abs().sum()) or 1.0
        worst_rel = max(worst_rel, abs(npv(flows, rate)) / scale)
    checks.append((
        "XIRR solves its cash flows",
        worst_rel < 1e-6,
        f"largest residual {worst_rel:.1e} of the money moved",
    ))

    # 4. every position made it into the basket
    bad = basket.excluded
    checks.append((
        "All positions priced and walkable",
        not bad,
        "all included" if not bad else
        f"{len(bad)} excluded: " + ", ".join(
            f"{p.instrument} ({p.error or 'no mark'})" for p in bad[:5]
        ),
    ))

    # 5. positions whose return cannot be solved: a same-day round trip
    # (no time passes) or flows all one sign. Named so a blank XIRR has an
    # explanation.
    unsolved = [p for p in priced if p.xirr is None and abs(p.total_pnl) > 0.01]
    checks.append((
        "XIRR found for every position",
        not unsolved,
        "all solved" if not unsolved else
        f"{len(unsolved)} without: " + ", ".join(p.instrument for p in unsolved[:5]),
    ))

    # 6. FX P&L. total_pnl == local_return + fx_pnl is not checked here: fx_pnl
    # is defined as that residual, so the identity can never disagree with
    # itself. What can actually go wrong is a currency-matching bug leaking a
    # stray fx_pnl into a GBP row, or aggregate() dropping the field - so
    # those are what this checks.
    bad_gbp = [p for p in priced if p.currency == "GBP" and abs(p.fx_pnl) > 0.01]
    fx_summed = sum(p.fx_pnl for p in priced)
    fx_diff = abs(fx_summed - basket.fx_pnl)
    checks.append((
        "FX P&L zero for GBP, additive across basket",
        not bad_gbp and fx_diff < 0.01,
        (f"{len(bad_gbp)} GBP position(s) with nonzero FX P&L; " if bad_gbp else "")
        + f"£{fx_summed:,.2f} vs £{basket.fx_pnl:,.2f}",
    ))

    return checks


def roce_map(asof: pd.Timestamp | None = None) -> dict[str, Position]:
    """{fund_id: Position} for every instrument in the ledger.

    Convenience wrapper for pages that want XIRR and net cost alongside their
    own figures.
    Recomputed on every call, deliberately uncached, so a transaction entered
    a moment ago shows up on the next render. See the note in
    pages/pnl_analysis.get_data for why nothing here memoises.
    """
    return {p.instrument: p for p in compute_all(asof)}