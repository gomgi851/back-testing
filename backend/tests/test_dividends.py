import datetime as dt

import numpy as np
import pandas as pd
import pytest

from app.data.fundamentals import shares_by_year, summarize
from app.data.prices import PriceHistory
from app.engine.backtest import run_backtest
from app.engine.dividends import asset_profile
from app.schemas import BacktestRequest


def quarterly_world(years=range(2014, 2025), dps0=0.25, growth=0.10, price=100.0):
    """A stock paying a growing quarterly dividend (mid Feb/May/Aug/Nov)."""
    dates = pd.bdate_range(f"{years[0]}-01-01", f"{years[-1]}-12-31")
    div = pd.Series(0.0, index=dates)
    for k, y in enumerate(years):
        for m in (2, 5, 8, 11):
            d = dates[dates >= pd.Timestamp(y, m, 15)][0]
            div[d] = dps0 * (1 + growth) ** k
    df = pd.DataFrame({"close": price, "dividend": div.to_numpy(), "split": 1.0}, index=pd.DatetimeIndex(dates, name="d"))
    return df


def test_asset_profile_frequency_growth_streak_and_yield():
    df = quarterly_world()
    p = asset_profile(df, df.index[-1])
    assert p["frequency"] == "분기배당" and p["payments_last_year"] == 4
    assert p["growth_5y"] == pytest.approx(0.10, rel=1e-6)
    assert p["growth_10y"] == pytest.approx(0.10, rel=1e-6)
    assert p["increase_streak"] == 10  # 2015..2024 each rose over the year before
    assert p["cuts_10y"] == 0
    last = 4 * 0.25 * 1.1**10
    assert p["annual_dps"]["2024"] == pytest.approx(last)
    assert p["ttm_dps"] == pytest.approx(last)
    assert p["current_yield"] == pytest.approx(last / 100)


def test_asset_profile_detects_cut():
    df = quarterly_world(growth=0.0)
    df.loc[df.index.year == 2023, "dividend"] *= 0.5
    p = asset_profile(df, df.index[-1])
    assert p["cuts_10y"] == 1
    assert p["increase_streak"] == 1  # 2024 back up after the 2023 cut
    assert p["no_cut_streak"] == 1


def test_portfolio_dividend_stats_forward_yoc_and_alt_mode():
    df = quarterly_world(years=range(2018, 2025), growth=0.0)  # $1.00/yr on a $100 stock = 1%
    world = {"KO": PriceHistory("KO", df, 0.0)}
    provider = lambda syms: {s: world[s] for s in syms}  # noqa: E731
    req = BacktestRequest(
        portfolios=[{"name": "P", "allocations": [{"symbol": "KO", "weight": 100}]}],
        benchmarks=[],
        initial_amount=10_000,
        dividends="cash",
        base_currency="USD",
    )
    out = run_backtest(req, provider, today=dt.date(2030, 1, 1))
    st = out["series"][0]["dividend_stats"]
    # cash mode: 100 shares forever -> $100 per year
    assert st["ttm"] == pytest.approx(100.0)
    assert st["forward_annual"] == pytest.approx(100.0)
    assert st["yoc_ttm"] == pytest.approx(0.01)
    assert st["yoc_by_year"]["2020"] == pytest.approx(0.01)
    assert sum(st["monthly"].values()) == pytest.approx(st["total"])
    assert st["by_symbol"][0]["received"] == pytest.approx(st["total"])
    # reinvesting at a flat price buys more shares -> more dividends and a higher final value
    assert st["alt_mode"] == "reinvest"
    assert st["alt_total"] > st["total"]
    prof = out["assets"][0]["dividend_profile"]
    assert prof["frequency"] == "분기배당" and prof["current_yield"] == pytest.approx(0.01)


def test_shares_by_year_is_split_adjusted():
    pts = [["2019-06-01", 1000.0], ["2019-09-01", 1000.0], ["2021-06-01", 3900.0], ["2022-06-01", 3800.0]]
    splits = pd.Series([1.0, 4.0], index=pd.DatetimeIndex(["2019-01-02", "2020-08-31"]))
    by = shares_by_year(pts, splits)
    assert by[2019] == pytest.approx(4000.0)  # restated in post-split units
    assert by[2022] == pytest.approx(3800.0)


def test_summarize_buyback_and_shareholder_yield():
    raw = {
        "symbol": "AAPL",
        "quote_type": "EQUITY",
        "currency": "USD",
        "financial_currency": "USD",
        "market_cap": 1000.0,
        "payout_ratio": 0.15,
        "annual": [
            {"year": 2024, "buybacks": 30.0, "dividends_paid": 10.0, "issuance": None, "net_income": 80.0},
            {"year": 2023, "buybacks": 20.0, "dividends_paid": 10.0, "issuance": None, "net_income": 70.0},
        ],
        "shares": [["2020-06-01", 110.0], ["2023-06-01", 102.0], ["2024-06-01", 100.0]],
    }
    s = summarize(raw, None, 2025)
    assert s["available"] and s["latest_year"] == 2024
    assert s["buyback_yield"] == pytest.approx(0.03)
    assert s["dividend_yield_cf"] == pytest.approx(0.01)
    assert s["shareholder_yield"] == pytest.approx(0.04)
    assert s["buyback_share"] == pytest.approx(0.75)
    assert s["total_payout_ratio"] == pytest.approx(0.5)
    assert s["buyback_yield_3y"] == pytest.approx(0.025)
    assert s["shares_change_1y"] == pytest.approx(100 / 102 - 1)
    assert summarize({"symbol": "SPY", "quote_type": "ETF"}, None, 2025)["available"] is False


def test_streak_ignores_bad_records_and_timing_shifts():
    df = quarterly_world()  # rises every year 2014..2024
    # a duplicated/bogus record in 2018 and a payment slipping from 2020 into 2021
    d2018 = df.index[(df.index.year == 2018) & (df.index.month == 9)][3]
    df.loc[d2018, "dividend"] = 5.0
    late = df.index[(df.index.year == 2020) & (df.index.month == 11)][-1]
    moved = df.index[(df.index.year == 2021) & (df.index.month == 1)][2]
    df.loc[moved, "dividend"] = df.loc[late, "dividend"]
    df.loc[df.index[(df.index.year == 2020) & (df.index.month == 11)], "dividend"] = 0.0
    p = asset_profile(df, df.index[-1])
    assert p["increase_streak"] == 10
    assert p["cuts_10y"] == 0
