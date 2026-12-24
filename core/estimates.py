"""
Yahoo's earnings forecasts, for forward P/E and PEG, and what valuing TSMC
needs beside them: the exchange rate and the price of its share in Taiwan.
No Dash, no SQL. Fetched by Check for new only.

These are the only figures in Companies that do not come from the company.
"""

from __future__ import annotations

import math

# reporting currency per US dollar, and the share at home
RATE = {"tsmc": "TWD=X"}
HOME = {"tsmc": "2330.TW"}


def _number(value) -> float | None:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(value) else value


def last_prices(symbols: list[str]) -> tuple[dict, list[str]]:
    """({symbol: price}, problems) for the listed shares companies hold."""
    import yfinance as yf
    out, problems = {}, []
    for symbol in symbols:
        try:
            price = _number(yf.Ticker(symbol).fast_info.last_price)
        except Exception as err:                      # noqa: BLE001
            problems.append(f"{symbol}: {err or type(err).__name__}")
            continue
        if price:
            out[symbol] = price
    return out, problems


def fetch(company_id: str, symbol: str) -> tuple[dict, list[str]]:
    """({'currency', 'eps_now', 'eps_next', 'analysts', 'fx',
    'local_price'}, problems)"""
    import yfinance as yf
    out: dict = {}
    problems: list[str] = []
    try:
        table = yf.Ticker(symbol).earnings_estimate
        now, following = table.loc["0y"], table.loc["+1y"]
        out = {"eps_now": _number(now.get("avg")),
               "eps_next": _number(following.get("avg")),
               "analysts": int(_number(following.get("numberOfAnalysts"))
                               or 0) or None,
               "currency": now.get("currency") or None}
    except Exception as err:                          # noqa: BLE001
        problems.append(f"Yahoo forecasts: {err or type(err).__name__}")
    for name, symbols in (("fx", RATE), ("local_price", HOME)):
        if company_id in symbols:
            try:
                out[name] = _number(
                    yf.Ticker(symbols[company_id]).fast_info.last_price)
            except Exception as err:                  # noqa: BLE001
                problems.append(f"{symbols[company_id]}: "
                                f"{err or type(err).__name__}")
    return out, problems
