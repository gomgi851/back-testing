"""Performance statistics.

Return statistics are time-weighted (TWR): cash contributions are removed from
daily returns so they don't count as performance. Volatility / Sharpe / Sortino
are computed on monthly returns, which keeps them comparable between Korean and
US trading calendars. The risk-free rate is assumed to be 0.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd


def twr_daily_returns(value: np.ndarray, cash_flow: np.ndarray) -> np.ndarray:
    """r_t = (V_t - CF_t) / V_{t-1} - 1, with CF_t invested at the close of day t."""
    r = np.zeros(len(value))
    if len(value) > 1:
        prev = value[:-1]
        with np.errstate(divide="ignore", invalid="ignore"):
            r[1:] = np.where(prev > 0, (value[1:] - cash_flow[1:]) / prev - 1.0, 0.0)
    return r


def _period_returns(index: pd.Series, rule: str) -> pd.Series:
    last = index.resample(rule).last().dropna()
    prev = np.r_[1.0, last.to_numpy()[:-1]]
    return pd.Series(last.to_numpy() / prev - 1.0, index=last.index)


def xirr(dates: pd.DatetimeIndex, flows: np.ndarray) -> float | None:
    """Money-weighted annual return. ``flows``: negative = invested, positive = received."""
    mask = flows != 0
    if mask.sum() < 2 or not (flows[mask] < 0).any() or not (flows[mask] > 0).any():
        return None
    t = (dates[mask] - dates[0]).days.to_numpy() / 365.25
    f = flows[mask]

    def npv(rate: float) -> float:
        return float(np.sum(f / np.power(1.0 + rate, t)))

    lo, hi = -0.9999, 10.0
    f_lo, f_hi = npv(lo), npv(hi)
    if f_lo * f_hi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        f_mid = npv(mid)
        if abs(f_mid) < 1e-9:
            break
        if f_lo * f_mid < 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2


def drawdown_series(index: np.ndarray) -> np.ndarray:
    return index / np.maximum.accumulate(index) - 1.0


def drawdown_episodes(dates: pd.DatetimeIndex, index: np.ndarray, top: int = 5) -> list[dict]:
    """Largest peak-to-trough declines with their recovery dates."""
    episodes = []
    peak_i, trough_i, running_peak, in_dd = 0, 0, index[0], False
    for i in range(len(index)):
        v = index[i]
        if v >= running_peak:
            if in_dd:
                episodes.append((peak_i, trough_i, i))
                in_dd = False
            peak_i, running_peak = i, v
        else:
            if not in_dd:
                in_dd, trough_i = True, i
            elif v < index[trough_i]:
                trough_i = i
    if in_dd:
        episodes.append((peak_i, trough_i, None))

    out = []
    for p, tr, rec in episodes:
        depth = index[tr] / index[p] - 1.0
        end = dates[rec] if rec is not None else dates[-1]
        out.append(
            {
                "peak": dates[p].strftime("%Y-%m-%d"),
                "trough": dates[tr].strftime("%Y-%m-%d"),
                "recovery": dates[rec].strftime("%Y-%m-%d") if rec is not None else None,
                "depth": float(depth),
                "decline_days": int((dates[tr] - dates[p]).days),
                "recovery_days": int((dates[rec] - dates[tr]).days) if rec is not None else None,
                "total_days": int((end - dates[p]).days),
            }
        )
    out.sort(key=lambda e: e["depth"])
    return out[:top]


ROLLING_YEARS = (1, 3, 5, 10, 15, 20)
MIN_WINDOWS = 12


def rolling_returns(dates: pd.DatetimeIndex, index: np.ndarray) -> dict[str, dict]:
    """Annualised return of every N-year holding period, bought and sold at month ends.

    Only complete months count. A length with fewer than ``MIN_WINDOWS`` periods is left out.
    """
    level = pd.Series(index, index=dates).resample("ME").last().dropna()
    last = dates[-1]
    if (last + pd.offsets.BDay(3)).month == last.month:  # the final month is still running
        level = level.iloc[:-1]
    v = level.to_numpy()
    out = {}
    for y in ROLLING_YEARS:
        n = y * 12
        if len(v) - n < MIN_WINDOWS:
            break
        cagr = (v[n:] / v[:-n]) ** (1 / y) - 1.0
        out[str(y)] = {
            "starts": [d.strftime("%Y-%m") for d in level.index[:-n]],
            "cagr": np.round(cagr, 5).tolist(),
        }
    return out


def correlation(monthly: dict[str, dict[str, float]]) -> dict | None:
    """Pairwise correlation of monthly returns; None with under two series or a year of data."""
    df = pd.DataFrame(monthly)
    if df.shape[1] < 2 or len(df) < 12:
        return None
    c = df.corr().to_numpy()
    return {
        "symbols": list(df.columns),
        "matrix": [[None if np.isnan(x) else round(float(x), 3) for x in row] for row in c],
        "months": len(df),
    }


def _f(x) -> float | None:
    if x is None:
        return None
    x = float(x)
    return None if math.isnan(x) or math.isinf(x) else x


def compute(
    dates: pd.DatetimeIndex,
    value: np.ndarray,
    cash_flow: np.ndarray,
    dividends: np.ndarray | None = None,
) -> dict:
    r = twr_daily_returns(value, cash_flow)
    index = np.cumprod(1.0 + r)
    s = pd.Series(index, index=dates)
    years = (dates[-1] - dates[0]).days / 365.25

    monthly = _period_returns(s, "ME")
    annual = _period_returns(s, "YE")

    vol = monthly.std(ddof=1) * math.sqrt(12) if len(monthly) > 2 else float("nan")
    ann_mean = monthly.mean() * 12 if len(monthly) > 0 else float("nan")
    downside = math.sqrt(np.mean(np.minimum(monthly.to_numpy(), 0.0) ** 2)) * math.sqrt(12) if len(monthly) > 2 else float("nan")

    dd = drawdown_series(index)
    trough_i = int(np.argmin(dd))
    peak_i = int(np.argmax(index[: trough_i + 1]))

    flows = -cash_flow.copy()
    flows[-1] += value[-1]
    irr = xirr(dates, flows)

    annual_dict = {str(d.year): float(v) for d, v in annual.items()}
    best = max(annual_dict.items(), key=lambda kv: kv[1]) if annual_dict else None
    worst = min(annual_dict.items(), key=lambda kv: kv[1]) if annual_dict else None

    metrics = {
        "start_value": _f(value[0]),
        "final_value": _f(value[-1]),
        "total_contributed": _f(cash_flow.sum()),
        "total_dividends": _f(dividends.sum()) if dividends is not None else None,
        "total_return": _f(index[-1] - 1.0),
        "cagr": _f(index[-1] ** (1.0 / years) - 1.0) if years > 0 else None,
        "irr": _f(irr),
        "volatility": _f(vol),
        "sharpe": _f(ann_mean / vol) if vol and vol > 0 else None,
        "sortino": _f(ann_mean / downside) if downside and downside > 0 else None,
        "max_drawdown": _f(dd[trough_i]),
        "mdd_peak": dates[peak_i].strftime("%Y-%m-%d"),
        "mdd_trough": dates[trough_i].strftime("%Y-%m-%d"),
        "best_year": {"year": best[0], "return": best[1]} if best else None,
        "worst_year": {"year": worst[0], "return": worst[1]} if worst else None,
        "positive_months": _f((monthly > 0).mean()) if len(monthly) else None,
        "years": _f(years),
    }
    return {
        "metrics": metrics,
        "twr_index": index,
        "drawdown": dd,
        "annual_returns": annual_dict,
        "monthly_returns": {d.strftime("%Y-%m"): float(v) for d, v in monthly.items()},
        "drawdowns": drawdown_episodes(dates, index),
        "rolling": rolling_returns(dates, index),
    }
