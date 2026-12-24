"""Portfolio backtest engine.

Model
-----
* Prices are split-adjusted closes, so share counts are in split-adjusted units;
  splits / reverse splits / bonus issues therefore never create fake jumps.
* On each dividend ex-date the portfolio receives ``shares x dividend``.
  ``reinvest``: buys more of the same asset at that day's close.
  ``cash``: the money is kept as (non-interest-bearing) cash and excluded from rebalancing.
* All assets are valued in the base currency using the USD/KRW close of the day.
* Trades happen at the close. Contributions and rebalancing happen on the first
  trading day of each period. No taxes, fees or slippage; fractional shares allowed.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

from ..data import splitoffs
from ..data.prices import FX_SYMBOL, DataNotFound, PriceHistory, clean_spikes, currency_of
from ..schemas import BENCHMARKS, BacktestRequest
from . import dividends as DV
from . import metrics as M


class BacktestError(Exception):
    """User-facing error (message is shown in the UI)."""


Provider = Callable[[list[str]], dict[str, PriceHistory]]
NameLookup = Callable[[str], str | None]


# --------------------------------------------------------------------------- #
# Simulation core
# --------------------------------------------------------------------------- #

def period_start_flags(dates: pd.DatetimeIndex, freq: str) -> np.ndarray:
    """True on the first trading day of each new period (never on day 0)."""
    flags = np.zeros(len(dates), dtype=bool)
    if freq == "none" or len(dates) < 2:
        return flags
    y = dates.year.to_numpy()
    m = dates.month.to_numpy() - 1
    key = {
        "monthly": y * 12 + m,
        "quarterly": y * 4 + m // 3,
        "semiannual": y * 2 + m // 6,
        "annual": y,
    }[freq]
    flags[1:] = key[1:] != key[:-1]
    return flags


@dataclass
class SimResult:
    value: np.ndarray  # total value (holdings + cash), base currency
    cash_flow: np.ndarray  # external contributions per day
    dividends: np.ndarray  # dividend cash received per day
    final_weights: np.ndarray
    final_shares: np.ndarray
    # (day index, asset index, split-adjusted shares held, cash received in base currency)
    events: list[tuple[int, int, float, float]] | None = None
    held: np.ndarray | None = None  # shares before each close, excluding the initial purchase


def simulate(
    prices: np.ndarray,
    divs: np.ndarray,
    weights: np.ndarray,
    initial: float,
    contribution: float,
    contrib_flags: np.ndarray,
    rebal_flags: np.ndarray,
    reinvest: bool,
    record: bool = False,
) -> SimResult:
    T, _ = prices.shape
    events: list[tuple[int, int, float, float]] | None = [] if record else None
    held = np.empty_like(prices[1:], dtype=float) if record else None
    value = np.empty(T)
    cash_flow = np.zeros(T)
    div_cash = np.zeros(T)

    shares = initial * weights / prices[0]
    cash = 0.0
    cash_flow[0] = initial
    value[0] = initial

    for t in range(1, T):
        if held is not None:
            held[t - 1] = shares
        p = prices[t]

        d = shares * divs[t]
        d_total = d.sum()
        if d_total > 0:
            div_cash[t] = d_total
            if events is not None:
                for j in np.flatnonzero(d > 0):
                    events.append((t, int(j), float(shares[j]), float(d[j])))
            if reinvest:
                shares = shares + d / p
            else:
                cash += d_total

        new_money = contribution if (contrib_flags[t] and contribution > 0) else 0.0
        cash_flow[t] = new_money

        if rebal_flags[t]:
            total = float(shares @ p) + new_money
            shares = total * weights / p
        elif new_money:
            shares = shares + new_money * weights / p

        value[t] = float(shares @ p) + cash

    holdings = shares * prices[-1]
    hv = holdings.sum()
    return SimResult(value, cash_flow, div_cash, holdings / hv if hv > 0 else weights, shares, events, held)


def attribute_gain(
    held: np.ndarray, local: np.ndarray, rate: np.ndarray, divs: np.ndarray
) -> dict[str, np.ndarray]:
    """Split the price/FX interaction equally so the two terms sum to the base price change."""
    return {
        "price": (held * np.diff(local, axis=0) * (rate[1:] + rate[:-1]) / 2).sum(axis=0),
        "fx": (held * np.diff(rate, axis=0) * (local[1:] + local[:-1]) / 2).sum(axis=0),
        "dividend": (held * divs[1:]).sum(axis=0),
    }


# --------------------------------------------------------------------------- #
# Data alignment
# --------------------------------------------------------------------------- #

def _align(series: pd.Series, calendar: pd.DatetimeIndex) -> np.ndarray:
    """Forward-fill a price series onto the calendar."""
    union = series.index.union(calendar)
    return series.reindex(union).ffill().reindex(calendar).to_numpy(dtype=float)


def _fmt(d: pd.Timestamp | dt.date) -> str:
    return pd.Timestamp(d).strftime("%Y-%m-%d")


def _data_warnings(symbol: str, df: pd.DataFrame, calendar: pd.DatetimeIndex) -> list[str]:
    out = []
    w = df.loc[calendar[0] : calendar[-1]]
    if len(w) > 1:
        close = w["close"]
        ret = close / close.shift(1) - 1
        jumps = ret[((ret > 1.0) | (ret < -0.6)) & (w["split"] == 1.0)]
        if len(jumps):
            ds = ", ".join(_fmt(d) for d in jumps.index[:3])
            out.append(f"{symbol}: 하루 변동이 비정상적으로 큰 날이 있습니다 ({ds}). 분할/병합 데이터 누락일 수 있습니다.")
        prev_close = close.shift(1)
        big_div = w["dividend"] > 0.3 * prev_close
        if big_div.any():
            ds = ", ".join(_fmt(d) for d in w.index[big_div][:3])
            out.append(f"{symbol}: 주가 대비 매우 큰 배당이 기록되어 있습니다 ({ds}). 특별배당이거나 데이터 오류일 수 있습니다.")
    spin = splitoffs.spin_note(symbol, calendar[0], calendar[-1])
    if spin:
        out.append(spin)
    last = df.index[-1]
    if (calendar[-1] - last).days > 10:
        out.append(
            f"{symbol}: {_fmt(last)} 이후 가격 데이터가 없습니다 (거래정지·상장폐지 가능성). 이후는 마지막 가격으로 유지했습니다."
        )
    return out


# --------------------------------------------------------------------------- #
# Public entry point
# --------------------------------------------------------------------------- #

def run_backtest(
    req: BacktestRequest,
    provider: Provider,
    name_lookup: NameLookup = lambda s: None,
    today: dt.date | None = None,
) -> dict:
    base = req.base_currency
    reinvest = req.dividends == "reinvest"

    # ---- symbols ---------------------------------------------------------- #
    portfolios = []
    for p in req.portfolios:
        weights: dict[str, float] = {}
        for a in p.allocations:
            if a.weight > 0:
                weights[a.symbol] = weights.get(a.symbol, 0.0) + a.weight
        portfolios.append((p.name, weights))

    asset_symbols = list(dict.fromkeys(s for _, w in portfolios for s in w))
    all_symbols = list(dict.fromkeys(asset_symbols + req.benchmarks))

    currencies: dict[str, str] = {}
    for s in all_symbols:
        c = currency_of(s)
        if c is None:
            raise BacktestError(f"{s}: 한국(.KS/.KQ)과 미국 종목만 지원합니다.")
        currencies[s] = c
    need_fx = any(c != base for c in currencies.values())

    try:
        hist = provider(all_symbols + ([FX_SYMBOL] if need_fx else []))
    except DataNotFound as e:
        raise BacktestError(f"'{e.symbol}' 종목의 가격 데이터를 가져오지 못했습니다. 종목 코드를 확인해 주세요.") from e

    warnings: list[str] = []
    for h in hist.values():
        warnings.extend(h.notes)

    # ---- period ------------------------------------------------------------ #
    firsts = {s: h.df.index[0] for s, h in hist.items()}
    lasts = {s: h.df.index[-1] for s, h in hist.items()}
    limiting = max(firsts, key=lambda s: firsts[s])
    common_start = firsts[limiting]

    req_start = pd.Timestamp(req.start) if req.start else common_start
    start = max(req_start, common_start)
    if req.start and common_start > req_start:
        who = "환율(USD/KRW)" if limiting == FX_SYMBOL else limiting
        warnings.append(
            f"{who} 데이터가 {_fmt(common_start)}부터 있어 시작일을 {_fmt(common_start)}로 조정했습니다."
        )

    data_end = max(v for s, v in lasts.items() if s != FX_SYMBOL)
    end = pd.Timestamp(req.end) if req.end else pd.Timestamp(today or dt.date.today())
    end = min(end, data_end)

    calendar = pd.DatetimeIndex(sorted(set().union(*[
        hist[s].df.loc[start:end].index for s in all_symbols
    ])))
    if len(calendar) < 20:
        raise BacktestError("백테스트 기간이 너무 짧습니다. 최소 한 달 이상의 기간을 선택해 주세요.")
    start, end = calendar[0], calendar[-1]

    # ---- aligned base-currency matrices ---------------------------------- #
    fx = _align(clean_spikes(hist[FX_SYMBOL].df["close"]), calendar) if need_fx else None
    if fx is not None and np.isnan(fx).any():
        fx = pd.Series(fx).bfill().to_numpy()

    def to_base(arr: np.ndarray, ccy: str) -> np.ndarray:
        if ccy == base:
            return arr
        return arr * fx if base == "KRW" else arr / fx

    price_local: dict[str, np.ndarray] = {}
    price_base: dict[str, np.ndarray] = {}
    div_local: dict[str, np.ndarray] = {}
    div_base: dict[str, np.ndarray] = {}
    split_after: dict[str, np.ndarray] = {}  # product of split ratios strictly after each day
    for s in all_symbols:
        df = hist[s].df
        pl = _align(df["close"], calendar)
        if np.isnan(pl).any():  # cannot happen after the common start, but be safe
            pl = pd.Series(pl).bfill().to_numpy()
        dl = df["dividend"].reindex(calendar, fill_value=0.0).to_numpy(dtype=float)
        price_local[s] = pl
        price_base[s] = to_base(pl, currencies[s])
        div_local[s] = dl
        div_base[s] = to_base(dl, currencies[s])
        # Yahoo data is adjusted to today's share count: factor for day t = product of every split
        # dated strictly after t, including splits after the backtest window.
        r = df["split"].reindex(calendar, fill_value=1.0).to_numpy(dtype=float)
        tail = float(df["split"].loc[df.index > calendar[-1]].prod())
        after = np.cumprod(r[::-1])[::-1]  # product over [t, end]
        split_after[s] = np.r_[after[1:], 1.0] * tail
        warnings.extend(_data_warnings(s, df, calendar))

    contrib_flags = period_start_flags(calendar, req.contribution_frequency)
    contribution = req.contribution_amount if req.contribution_frequency != "none" else 0.0
    no_flags = np.zeros(len(calendar), dtype=bool)

    def run(
        symbols: list[str], w: np.ndarray, rebal: np.ndarray, record: bool = False, reinv: bool | None = None
    ) -> SimResult:
        P = np.column_stack([price_base[s] for s in symbols])
        D = np.column_stack([div_base[s] for s in symbols])
        mode = reinvest if reinv is None else reinv
        return simulate(P, D, w, req.initial_amount, contribution, contrib_flags, rebal, mode, record)

    # per-stock dividend profile (full history up to the end date, local currency)
    profiles = {s: DV.asset_profile(hist[s].df, end) for s in asset_symbols}

    def ttm_base(s: str) -> float:
        v = profiles[s]["ttm_dps"]
        if currencies[s] == base or fx is None:
            return v
        return v * fx[-1] if base == "KRW" else v / fx[-1]

    def ledger(symbols: list[str], res: SimResult) -> list[dict]:
        out = []
        for t, j, sh, amt in res.events or []:
            s = symbols[j]
            f = split_after[s][t]
            dps = div_local[s][t]
            out.append(
                {
                    "date": _fmt(calendar[t]),
                    "symbol": s,
                    "currency": currencies[s],
                    "dps": round(float(dps * f), 6),  # per share as actually paid then
                    "shares": round(float(sh / f), 6),  # shares actually held then (fractional)
                    "amount_local": round(float(sh * dps), 4),
                    "amount": round(float(amt), 2),  # base currency
                }
            )
        return out[::-1]  # newest first

    # ---- portfolios & benchmarks ----------------------------------------- #
    series_out = []
    ts_values: dict[str, list] = {}
    ts_drawdowns: dict[str, list] = {}
    cash_flow_any = None

    def add_series(
        key: str,
        name: str,
        kind: str,
        res: SimResult,
        holdings: list[dict] | None,
        note: str | None,
        div_ledger: list[dict] | None = None,
        div_stats: dict | None = None,
    ):
        nonlocal cash_flow_any
        st = M.compute(calendar, res.value, res.cash_flow, res.dividends)
        div_by_year = (
            pd.Series(res.dividends, index=calendar).groupby(calendar.year).sum()
        )
        series_out.append(
            {
                "key": key,
                "name": name,
                "kind": kind,
                "note": note,
                "holdings": holdings,
                "metrics": st["metrics"],
                "annual_returns": st["annual_returns"],
                "monthly_returns": st["monthly_returns"],
                "drawdowns": st["drawdowns"],
                "rolling": st["rolling"],
                "dividends_by_year": {str(y): float(v) for y, v in div_by_year.items() if v > 0},
                "dividend_ledger": div_ledger,
                "dividend_stats": div_stats,
            }
        )
        ts_values[key] = np.round(res.value, 2).tolist()
        ts_drawdowns[key] = np.round(st["drawdown"], 5).tolist()
        cash_flow_any = res.cash_flow

    rebal_flags = period_start_flags(calendar, req.rebalance)
    for i, (pname, weights) in enumerate(portfolios):
        syms = list(weights)
        w = np.array([weights[s] for s in syms])
        w /= w.sum()  # Accepted rounding errors must not create or destroy capital.
        res = run(syms, w, rebal_flags, record=True)
        assert res.held is not None
        unit = np.ones(len(calendar))
        gain = attribute_gain(
            res.held,
            np.column_stack([price_local[s] for s in syms]),
            np.column_stack([to_base(unit, currencies[s]) for s in syms]),
            np.column_stack([div_base[s] for s in syms]),
        )
        holdings = [
            {
                "symbol": s,
                "name": name_lookup(s) or s,
                "gain": {k: float(v[j]) for k, v in gain.items()},
                "target_weight": float(w[j]),
                "final_weight": float(res.final_weights[j]),
            }
            for j, s in enumerate(syms)
        ]
        led = ledger(syms, res)
        stats = DV.portfolio_stats(
            calendar,
            res.value,
            res.cash_flow,
            res.dividends,
            syms,
            res.final_shares,
            np.array([ttm_base(s) for s in syms]),
            led,
        )
        # the same portfolio with the other dividend mode, to show what reinvesting is worth
        alt = run(syms, w, rebal_flags, reinv=not reinvest)
        stats["alt_mode"] = "cash" if reinvest else "reinvest"
        stats["alt_final_value"] = float(alt.value[-1])
        stats["alt_total"] = float(alt.dividends.sum())
        add_series(f"p{i + 1}", pname, "portfolio", res, holdings, None, led, stats)

    for b in req.benchmarks:
        res = run([b], np.array([1.0]), no_flags)
        note = "S&P 500 배당 재투자 지수" if b == "^SP500TR" else "가격지수 (배당 미포함)"
        add_series(b, BENCHMARKS[b], "benchmark", res, None, note)

    # ---- per-asset statistics -------------------------------------------- #
    assets_out = []
    asset_monthly: dict[str, dict[str, float]] = {}
    one = np.array([1.0])
    for s in asset_symbols:
        df = hist[s].df
        tr = simulate(
            price_base[s][:, None], div_base[s][:, None], one, 1.0, 0.0, no_flags, no_flags, True
        )
        tr_all = M.compute(calendar, tr.value, tr.cash_flow)
        tr_stats = tr_all["metrics"]
        asset_monthly[s] = tr_all["monthly_returns"]
        pr_value = price_base[s] / price_base[s][0]
        pr_stats = M.compute(calendar, pr_value, np.r_[1.0, np.zeros(len(calendar) - 1)])["metrics"]
        window = df.loc[start:end]
        splits = window[window["split"] != 1.0]
        divs = window[window["dividend"] > 0]
        assets_out.append(
            {
                "symbol": s,
                "name": name_lookup(s) or s,
                "currency": currencies[s],
                "data_start": _fmt(df.index[0]),
                "data_end": _fmt(df.index[-1]),
                "price_cagr": pr_stats["cagr"],
                "total_return_cagr": tr_stats["cagr"],
                "price_total_return": pr_stats["total_return"],
                "total_return": tr_stats["total_return"],
                "volatility": tr_stats["volatility"],
                "max_drawdown": tr_stats["max_drawdown"],
                "dividend_count": int(len(divs)),
                "dividends_per_share": float(divs["dividend"].sum()),
                "splits": [
                    {"date": _fmt(d), "ratio": float(r)} for d, r in splits["split"].items()
                ],
                "dividend_profile": profiles[s],
                "recent_dividends": [
                    {"date": _fmt(d), "amount": float(v)} for d, v in divs["dividend"].tail(8).items()
                ][::-1],
            }
        )

    return {
        "meta": {
            "start": _fmt(start),
            "end": _fmt(end),
            "requested_start": _fmt(req.start) if req.start else None,
            "base_currency": base,
            "dividends": req.dividends,
            "rebalance": req.rebalance,
            "trading_days": len(calendar),
            "fx_used": need_fx,
            "warnings": list(dict.fromkeys(warnings)),
        },
        "series": series_out,
        "assets": assets_out,
        "correlation": M.correlation(asset_monthly),
        "timeseries": {
            "dates": [d.strftime("%Y-%m-%d") for d in calendar],
            "contributed": np.round(np.cumsum(cash_flow_any), 2).tolist(),
            "values": ts_values,
            "drawdowns": ts_drawdowns,
        },
    }
