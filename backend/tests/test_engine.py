import datetime as dt


import numpy as np
import pandas as pd
import pytest

from app.data.prices import FX_SYMBOL, PriceHistory, normalize_yahoo
from app.engine import metrics as M
from app.engine.backtest import BacktestError, attribute_gain, period_start_flags, run_backtest, simulate
from app.schemas import BacktestRequest


def bdays(start: str, n: int) -> pd.DatetimeIndex:
    return pd.bdate_range(start, periods=n)


def hist(symbol: str, dates, close, dividend=None, split=None) -> PriceHistory:
    df = pd.DataFrame(
        {
            "close": np.asarray(close, dtype=float),
            "dividend": np.zeros(len(dates)) if dividend is None else np.asarray(dividend, dtype=float),
            "split": np.ones(len(dates)) if split is None else np.asarray(split, dtype=float),
        },
        index=pd.DatetimeIndex(dates, name="d"),
    )
    return PriceHistory(symbol, df, 0.0)


def provider_from(histories: dict[str, PriceHistory]):
    def provider(symbols):
        return {s: histories[s] for s in symbols}

    return provider


# --------------------------------------------------------------------------- #
# Data normalisation
# --------------------------------------------------------------------------- #

def test_normalize_merges_dividend_only_rows_and_drops_tz():
    idx = pd.DatetimeIndex(
        ["2024-01-02 00:00", "2024-01-03 00:00", "2024-01-04 00:00", "2024-01-05 00:00"], tz="Asia/Seoul"
    )
    h = pd.DataFrame(
        {
            "Close": [100.0, np.nan, 101.0, 102.0],
            "Dividends": [0.0, 2.5, 0.0, 0.0],
            "Stock Splits": [0.0, 0.0, 0.0, 2.0],
        },
        index=idx,
    )
    df = normalize_yahoo(h)
    assert df.index.tz is None
    assert list(df.index.strftime("%Y-%m-%d")) == ["2024-01-02", "2024-01-04", "2024-01-05"]
    assert df.loc["2024-01-04", "dividend"] == pytest.approx(2.5)  # moved to next priced day
    assert df.loc["2024-01-05", "split"] == 2.0
    assert df.loc["2024-01-02", "split"] == 1.0


# --------------------------------------------------------------------------- #
# Simulation core
# --------------------------------------------------------------------------- #

def flags(n):
    return np.zeros(n, dtype=bool)


def test_dividend_reinvest_matches_total_return_formula():
    p = np.array([100.0, 102.0, 98.0, 99.0, 103.0])
    d = np.array([0.0, 0.0, 3.0, 0.0, 1.0])
    res = simulate(p[:, None], d[:, None], np.array([1.0]), 1.0, 0.0, flags(5), flags(5), True)
    # TR_t = TR_{t-1} * (P_t + D_t) / P_{t-1}
    tr = np.cumprod(np.r_[1.0, (p[1:] + d[1:]) / p[:-1]])
    np.testing.assert_allclose(res.value, tr)


def test_dividend_cash_mode_keeps_cash_and_shares():
    p = np.full(4, 50.0)
    d = np.array([0.0, 1.0, 0.0, 1.0])
    res = simulate(p[:, None], d[:, None], np.array([1.0]), 1000.0, 0.0, flags(4), flags(4), False)
    # 20 shares x 1 x 2 = 40 cash, price unchanged
    assert res.value[-1] == pytest.approx(1040.0)
    assert res.dividends.sum() == pytest.approx(40.0)


def test_rebalancing_restores_target_weights():
    p = np.array([[10.0, 10.0], [20.0, 10.0], [20.0, 10.0]])
    d = np.zeros_like(p)
    rebal = np.array([False, False, True])
    res = simulate(p, d, np.array([0.5, 0.5]), 100.0, 0.0, flags(3), rebal, True)
    np.testing.assert_allclose(res.final_weights, [0.5, 0.5])
    assert res.value[-1] == pytest.approx(150.0)

    no_rebal = simulate(p, d, np.array([0.5, 0.5]), 100.0, 0.0, flags(3), flags(3), True)
    np.testing.assert_allclose(no_rebal.final_weights, [2 / 3, 1 / 3])


def test_contributions_do_not_count_as_return():
    n = 300
    dates = bdays("2020-01-01", n)
    p = np.full((n, 1), 10.0)
    cflags = period_start_flags(dates, "monthly")
    res = simulate(p, np.zeros_like(p), np.array([1.0]), 1000.0, 100.0, cflags, flags(n), True)
    st = M.compute(dates, res.value, res.cash_flow)
    assert res.value[-1] == pytest.approx(1000.0 + 100.0 * cflags.sum())
    assert st["metrics"]["total_return"] == pytest.approx(0.0, abs=1e-12)
    assert st["metrics"]["irr"] == pytest.approx(0.0, abs=1e-6)


def test_period_flags():
    dates = pd.DatetimeIndex(["2020-01-30", "2020-01-31", "2020-02-03", "2020-03-02", "2020-04-01", "2021-01-04"])
    assert period_start_flags(dates, "monthly").tolist() == [False, False, True, True, True, True]
    assert period_start_flags(dates, "quarterly").tolist() == [False, False, False, False, True, True]
    assert period_start_flags(dates, "annual").tolist() == [False, False, False, False, False, True]
    assert not period_start_flags(dates, "none").any()


def test_rolling_returns_annualise_and_skip_running_month():
    dates = pd.bdate_range("2015-01-01", "2020-06-10")  # June is incomplete
    years = (dates - dates[0]).days.to_numpy() / 365.25
    roll = M.rolling_returns(dates, 1.10**years)
    assert list(roll) == ["1", "3"]  # five years would leave under 12 periods
    assert roll["1"]["starts"][0] == "2015-01"
    assert roll["1"]["starts"][-1] == "2019-05"  # sold at the end of May 2020
    assert np.allclose(roll["3"]["cagr"], 0.10, atol=0.002)


def test_correlation_needs_two_series_and_a_year():
    a = {f"2020-{m:02d}": 0.01 * (-1) ** m for m in range(1, 13)}
    b = {k: -v for k, v in a.items()}
    c = M.correlation({"A": a, "B": b})
    assert c["symbols"] == ["A", "B"] and c["matrix"][0] == [1.0, -1.0]
    assert M.correlation({"A": a}) is None


def test_metrics_cagr_and_drawdown():
    dates = pd.DatetimeIndex(["2020-01-01", "2020-07-01", "2021-01-01", "2022-01-01"])
    v = np.array([100.0, 50.0, 100.0, 121.0])
    st = M.compute(dates, v, np.r_[100.0, 0, 0, 0])
    m = st["metrics"]
    assert m["max_drawdown"] == pytest.approx(-0.5)
    years = (dates[-1] - dates[0]).days / 365.25
    assert m["cagr"] == pytest.approx(1.21 ** (1 / years) - 1)
    ep = st["drawdowns"][0]
    assert ep["peak"] == "2020-01-01" and ep["trough"] == "2020-07-01" and ep["recovery"] == "2021-01-01"


# --------------------------------------------------------------------------- #
# Full run
# --------------------------------------------------------------------------- #

def make_world():
    dates = bdays("2015-01-01", 800)
    n = len(dates)
    kr = hist("005930.KS", dates, np.linspace(1000, 2000, n), dividend=np.where(np.arange(n) % 250 == 100, 20, 0))
    us = hist("AAPL", dates[100:], np.linspace(10, 30, n - 100))
    fx = hist(FX_SYMBOL, dates, np.full(n, 1200.0))
    kospi = hist("^KS11", dates, np.linspace(2000, 2500, n))
    spx = hist("^GSPC", dates, np.linspace(2000, 4000, n))
    return dates, {h.symbol: h for h in (kr, us, fx, kospi, spx)}


def test_run_backtest_adjusts_start_and_reports_series():
    dates, world = make_world()
    req = BacktestRequest(
        portfolios=[
            {"name": "혼합", "allocations": [{"symbol": "005930.KS", "weight": 60}, {"symbol": "AAPL", "weight": 40}]},
            {"name": "국내", "allocations": [{"symbol": "005930.KS", "weight": 100}]},
        ],
        benchmarks=["^KS11", "^GSPC"],
        start=dt.date(2015, 1, 1),
        initial_amount=10_000_000,
        contribution_amount=500_000,
        contribution_frequency="monthly",
        base_currency="KRW",
    )
    out = run_backtest(req, provider_from(world), today=dt.date(2030, 1, 1))
    assert out["meta"]["start"] == dates[100].strftime("%Y-%m-%d")  # AAPL starts later
    assert any("AAPL" in w and "시작일" in w for w in out["meta"]["warnings"])
    keys = [s["key"] for s in out["series"]]
    assert keys == ["p1", "p2", "^KS11", "^GSPC"]
    n = len(out["timeseries"]["dates"])
    assert all(len(v) == n for v in out["timeseries"]["values"].values())
    # FX flat at 1200 -> AAPL value in KRW tracks USD price exactly
    a = next(x for x in out["assets"] if x["symbol"] == "AAPL")
    assert a["price_total_return"] == pytest.approx(30 / 10 - 1)
    assert a["total_return"] == pytest.approx(30 / 10 - 1)  # no dividends
    kr = next(x for x in out["assets"] if x["symbol"] == "005930.KS")
    assert kr["total_return"] > kr["price_total_return"]  # dividends add return


def test_fx_conversion_changes_krw_return():
    dates = bdays("2020-01-01", 60)
    n = len(dates)
    world = {
        "SPY": hist("SPY", dates, np.full(n, 100.0)),
        FX_SYMBOL: hist(FX_SYMBOL, dates, np.linspace(1000, 1100, n)),
    }
    base = dict(portfolios=[{"name": "P", "allocations": [{"symbol": "SPY", "weight": 100}]}], benchmarks=[])
    krw = run_backtest(BacktestRequest(**base, base_currency="KRW"), provider_from(world), today=dt.date(2021, 1, 1))
    usd = run_backtest(BacktestRequest(**base, base_currency="USD"), provider_from(world), today=dt.date(2021, 1, 1))
    assert krw["series"][0]["metrics"]["total_return"] == pytest.approx(0.10)
    assert usd["series"][0]["metrics"]["total_return"] == pytest.approx(0.0)
    assert usd["meta"]["fx_used"] is False


def test_unsupported_market_rejected():
    req = BacktestRequest(portfolios=[{"name": "P", "allocations": [{"symbol": "7203.T", "weight": 100}]}], benchmarks=[])
    with pytest.raises(BacktestError):
        run_backtest(req, provider_from({}))


def test_weights_must_sum_to_100():
    with pytest.raises(ValueError):
        BacktestRequest(portfolios=[{"name": "P", "allocations": [{"symbol": "AAPL", "weight": 90}]}])


def test_dividend_ledger_reports_actual_shares_and_amounts():
    # Yahoo-style data: prices/dividends already adjusted for a 2:1 split that happens AFTER the window.
    dates = bdays("2020-01-01", 60)
    n = len(dates)
    div = np.zeros(n)
    div[10] = 1.0  # adjusted: actually 2.0 per pre-split share
    div[20] = 0.5
    split = np.ones(n)
    split[40] = 2.0
    world = {
        "KO": hist("KO", dates, np.full(n, 100.0), dividend=div, split=split),
        FX_SYMBOL: hist(FX_SYMBOL, dates, np.full(n, 1200.0)),
    }
    req = BacktestRequest(
        portfolios=[{"name": "P", "allocations": [{"symbol": "KO", "weight": 100}]}],
        benchmarks=[],
        end=dates[30].date(),
        initial_amount=1_200_000,  # = $1,000 = 10 adjusted shares = 5 real shares
        dividends="cash",
        base_currency="KRW",
    )
    out = run_backtest(req, provider_from(world), today=dt.date(2021, 1, 1))
    led = out["series"][0]["dividend_ledger"]
    assert [x["date"] for x in led] == [dates[20].strftime("%Y-%m-%d"), dates[10].strftime("%Y-%m-%d")]
    first = led[-1]
    assert first["symbol"] == "KO" and first["currency"] == "USD"
    assert first["dps"] == pytest.approx(2.0)
    assert first["shares"] == pytest.approx(5.0)
    assert first["amount_local"] == pytest.approx(10.0)
    assert first["amount"] == pytest.approx(12_000)
    assert sum(x["amount"] for x in led) == pytest.approx(sum(out["series"][0]["dividends_by_year"].values()))


@pytest.mark.parametrize("reinvest, expected", [(True, 22_000), (False, 20_000)])
def test_gain_uses_shares_before_dividend_reinvestment(reinvest, expected):
    local = np.array([[100], [100], [120]])
    rate = np.full_like(local, 1000)
    divs = np.array([[0], [10_000], [0]])
    res = simulate(local * rate, divs, np.ones(1), 100_000, 0, flags(3), flags(3), reinvest, record=True)
    gain = attribute_gain(res.held, local, rate, divs)
    assert gain["price"][0] == pytest.approx(expected)
    assert gain["dividend"][0] == 10_000
    assert gain["fx"][0] == 0


@pytest.mark.parametrize("rebalance", [True, False])
def test_gain_uses_prior_holdings_for_trades(rebalance):
    prices = np.array([[10, 10], [20, 10], [20, 20]]) if rebalance else np.array([[10], [20], [30]])
    trade = np.array([False, True, False])
    weights = np.array([0.5, 0.5]) if rebalance else np.ones(1)
    divs = np.zeros_like(prices)
    res = simulate(prices, divs, weights, 100, 0 if rebalance else 100, trade,
                   trade if rebalance else flags(3), True, record=True)
    gain = attribute_gain(res.held, prices, np.ones_like(prices), divs)
    assert gain["price"] == pytest.approx([50, 75] if rebalance else [250])


def test_gain_splits_price_fx_interaction():
    dates = bdays("2020-01-01", 60)
    world = {
        "SPY": hist("SPY", dates, np.linspace(100, 110, 60)),
        FX_SYMBOL: hist(FX_SYMBOL, dates, np.linspace(1000, 1200, 60)),
    }
    for currency, initial, price, fx in [("KRW", 100_000, 11_000, 21_000), ("USD", 100, 10, 0)]:
        req = BacktestRequest(
            portfolios=[{"name": "P", "allocations": [{"symbol": "SPY", "weight": 100}]}],
            benchmarks=[], base_currency=currency, initial_amount=initial,
        )
        out = run_backtest(req, provider_from(world), today=dt.date(2021, 1, 1))
        gain = out["series"][0]["holdings"][0]["gain"]
        assert gain == pytest.approx({"price": price, "fx": fx, "dividend": 0})


@pytest.mark.parametrize("currency", ["KRW", "USD"])
@pytest.mark.parametrize("mode", ["reinvest", "cash"])
def test_gain_reconciles_with_capital_and_ledger(currency, mode):
    dates, world = make_world()
    world[FX_SYMBOL] = hist(FX_SYMBOL, dates, np.linspace(1200, 1000, len(dates)))
    req = BacktestRequest(
        portfolios=[{"name": "P", "allocations": [
            {"symbol": "005930.KS", "weight": 60}, {"symbol": "AAPL", "weight": 39.995},
        ]}],
        benchmarks=["^GSPC"], start=dates[0].date(), initial_amount=100_000,
        contribution_amount=500, contribution_frequency="monthly", rebalance="annual", base_currency=currency, dividends=mode,
    )
    p, benchmark = run_backtest(req, provider_from(world), today=dt.date(2030, 1, 1))["series"]
    gains = {h["symbol"]: h["gain"] for h in p["holdings"]}
    assert gains["005930.KS" if currency == "KRW" else "AAPL"]["fx"] == 0
    m = p["metrics"]
    assert sum(sum(g.values()) for g in gains.values()) == pytest.approx(m["final_value"] - m["total_contributed"])
    for item in p["dividend_stats"]["by_symbol"]:
        assert gains[item["symbol"]]["dividend"] == pytest.approx(item["received"], abs=0.05)
    assert benchmark["holdings"] is None
