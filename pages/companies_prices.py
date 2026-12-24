"""
Companies: today's price of each company as Pusula has it, and the valuation
that follows. Shared by Key figures and Compare.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from core import company_ratios as ratios
from core import finance as fin
from core import valuation as val
from core.repo import company_units as urepo
from core.repo import portfolio


class Market:
    """Prices, exchange rates and forecasts, read once per page."""

    def __init__(self):
        latest = portfolio.latest_prices()
        self.rates = fin.fx_rates(latest)
        self.gbpusd = self.rates["USD"]
        self.prices = fin.latest_price_map(latest)
        self.instruments = portfolio.instruments()
        self.estimates = urepo.estimates()

    def price(self, company: dict) -> float | None:
        """US dollars for one unit of the line held."""
        fund = company["fund_id"]
        if not fund:
            return None
        gbp = val.holding_price_gbp(fund, self.instruments, self.prices,
                                    self.gbpusd, self.rates)
        return None if gbp is None or pd.isna(gbp) else gbp * self.gbpusd


def figures(company: dict) -> ratios.Figures:
    return ratios.Figures(
        urepo.values(company["id"], kind=urepo.FIGURES),
        company["year_end_month"])


def valued(company: dict, f: ratios.Figures, market: Market,
           currency: str = "$", today: date | None = None) -> dict:
    """Everything valued at today's price, on the newest quarter saved:
    valuation() plus price, estimate, forward and premium."""
    period = f.periods()[0]
    estimate = market.estimates.get(company["id"])
    per_unit = ratios.PER_UNIT.get(company["fund_id"], 1)
    price = market.price(company)
    fx = 1.0 if currency == "$" else (estimate or {}).get("fx")
    out = {"price": price, "estimate": estimate, "per_unit": per_unit,
           "fx": fx, "period": period,
           **f.valuation(period, price, per_unit, fx or 0)}
    out["forward"] = f.forward(period, price, estimate, per_unit, fx,
                               market.gbpusd, today) if fx else {
        "pe": None, "peg": None, "growth": None,
        "problem": "no exchange rate yet - press Check for new"}
    out["premium"] = ratios.premium(
        price, (estimate or {}).get("local_price"), fx, per_unit) \
        if per_unit > 1 else None
    return out
