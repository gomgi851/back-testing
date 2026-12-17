"""Dividend analytics: per-stock dividend profile and per-portfolio dividend income stats.

All per-share figures use Yahoo's split-adjusted units (today's share count), so growth
rates and yields are comparable across splits. Amounts actually received come from the
simulation and are exact.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def _freq_label(n: int) -> str:
    if n >= 11:
        return "월배당"
    if n >= 4:
        return "분기배당"
    if n == 3:
        return "연 3회"
    if n == 2:
        return "반기배당"
    if n == 1:
        return "연 1회"
    return "없음"


def _cagr(a: float, b: float, years: int) -> float | None:
    if a is None or b is None or a <= 0 or b <= 0 or years <= 0:
        return None
    return (b / a) ** (1 / years) - 1


def asset_profile(df: pd.DataFrame, end: pd.Timestamp) -> dict:
    """Dividend character of one stock, from its full history up to ``end``.

    ``df`` has columns close, dividend (split-adjusted, local currency).
    """
    h = df.loc[:end]
    divs = h["dividend"][h["dividend"] > 0]
    last_full = end.year - 1 if end.month < 12 or end.day < 20 else end.year
    first = h.index[0]
    first_full = first.year if (first.month == 1 and first.day <= 10) else first.year + 1
    years = range(first_full, last_full + 1)
    annual = divs.groupby(divs.index.year).sum()
    annual = {int(y): float(annual.get(y, 0.0)) for y in years}
    counts = divs.groupby(divs.index.year).size()
    year_end_close = h["close"].groupby(h.index.year).last()

    ttm = float(divs[divs.index > end - pd.Timedelta(days=365)].sum())
    last_close = float(h["close"].iloc[-1])
    yields = {
        y: annual[y] / float(year_end_close[y]) for y in annual if y in year_end_close and year_end_close[y] > 0
    }
    recent = [yields[y] for y in sorted(yields)[-5:]]

    # streaks, counted back from the last full year
    ys = sorted(annual)
    inc_streak = 0
    for y in reversed(ys):
        if y - 1 in annual and annual[y - 1] > 0 and annual[y] > annual[y - 1] * 1.0001:
            inc_streak += 1
        else:
            break
    no_cut = 0
    for y in reversed(ys):
        if y - 1 in annual and annual[y - 1] > 0 and annual[y] >= annual[y - 1] * 0.999:
            no_cut += 1
        else:
            break
    cuts_10y = sum(
        1 for y in ys[-10:] if y - 1 in annual and annual[y - 1] > 0 and annual[y] < annual[y - 1] * 0.999
    )

    lf = ys[-1] if ys else None
    return {
        "frequency": _freq_label(int(counts.get(lf, 0))) if lf else "없음",
        "payments_last_year": int(counts.get(lf, 0)) if lf else 0,
        "last_full_year": lf,
        "ttm_dps": ttm,
        "current_yield": ttm / last_close if last_close > 0 else None,
        "avg_yield_5y": float(np.mean(recent)) if recent else None,
        "growth_5y": _cagr(annual.get(lf - 5), annual.get(lf), 5) if lf else None,
        "growth_10y": _cagr(annual.get(lf - 10), annual.get(lf), 10) if lf else None,
        "increase_streak": inc_streak,
        "no_cut_streak": no_cut,
        "cuts_10y": cuts_10y,
        "annual_dps": {str(y): v for y, v in annual.items() if y >= (lf or 0) - 19},
        "annual_yield": {str(y): v for y, v in yields.items() if y >= (lf or 0) - 19},
        "pays_dividends": ttm > 0 or any(v > 0 for v in annual.values()),
    }


def portfolio_stats(
    calendar: pd.DatetimeIndex,
    value: np.ndarray,
    cash_flow: np.ndarray,
    dividends: np.ndarray,
    symbols: list[str],
    final_shares: np.ndarray,
    ttm_dps_base: np.ndarray,
    ledger: list[dict],
) -> dict:
    """Dividend income summary for one simulated portfolio (base currency)."""
    div = pd.Series(dividends, index=calendar)
    contributed = pd.Series(np.cumsum(cash_flow), index=calendar)
    end = calendar[-1]
    total = float(div.sum())
    invested = float(contributed.iloc[-1])
    ttm = float(div[div.index > end - pd.Timedelta(days=365)].sum())
    final_value = float(value[-1])

    monthly = div[div > 0].groupby(div[div > 0].index.strftime("%Y-%m")).sum()
    by_year = div.groupby(calendar.year).sum()
    contrib_year_end = contributed.groupby(calendar.year).last()
    yoc = {str(y): float(by_year[y] / contrib_year_end[y]) for y in by_year.index if by_year[y] > 0}

    forward_by_symbol = final_shares * ttm_dps_base
    forward = float(forward_by_symbol.sum())

    received: dict[str, float] = {}
    for e in ledger:
        received[e["symbol"]] = received.get(e["symbol"], 0.0) + e["amount"]

    return {
        "total": total,
        "invested": invested,
        "ttm": ttm,
        "ttm_monthly_avg": ttm / 12,
        "forward_annual": forward,
        "forward_yield": forward / final_value if final_value > 0 else None,
        "ttm_yield": ttm / final_value if final_value > 0 else None,
        "yoc_ttm": ttm / invested if invested > 0 else None,
        "payback": total / invested if invested > 0 else None,
        "monthly": {k: float(v) for k, v in monthly.items()},
        "yoc_by_year": yoc,
        "by_symbol": [
            {
                "symbol": s,
                "received": received.get(s, 0.0),
                "share": received.get(s, 0.0) / total if total > 0 else 0.0,
                "forward_annual": float(forward_by_symbol[j]),
            }
            for j, s in enumerate(symbols)
        ],
    }
