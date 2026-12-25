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
    # Korean ex-dates fall in the last days of December: a year counts once at most one weekday is left of it
    last_full = end.year if (end + pd.tseries.offsets.BDay(2)).year > end.year else end.year - 1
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

    # Streaks use each year's median single payment (the regular dividend "rate"). Yearly
    # totals wobble when an ex-date slips into the next year (3 or 5 payments in one year),
    # and the median also ignores one-off specials and duplicated records in the data.
    peak_s = divs.groupby(divs.index.year).median()
    peak = {y: float(peak_s.get(y, 0.0)) for y in annual}
    ys = sorted(annual)

    def rose(y: int) -> bool:
        return y - 1 in peak and peak[y - 1] > 0 and peak[y] > peak[y - 1] * 1.0001

    def held(y: int) -> bool:
        return y - 1 in peak and peak[y - 1] > 0 and peak[y] >= peak[y - 1] * 0.999

    inc_streak = 0
    for y in reversed(ys):
        if not rose(y):
            break
        inc_streak += 1
    no_cut = 0
    for y in reversed(ys):
        if not held(y):
            break
        no_cut += 1
    cuts_10y = sum(1 for y in ys[-10:] if y - 1 in peak and peak[y - 1] > 0 and not held(y))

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


def payment_history(df: pd.DataFrame) -> list[dict]:
    """Every dividend payment, newest first, with the per-share amount as actually paid then.

    ``dps_adj`` is in today's (post-split) share units, ``dps`` undoes later splits.
    """
    split = df["split"].to_numpy(dtype=float)
    after = np.r_[np.cumprod(split[::-1])[::-1][1:], 1.0]  # product of splits strictly after each day
    out = []
    close = df["close"].to_numpy(dtype=float)
    divs = df["dividend"].to_numpy(dtype=float)
    idx = np.flatnonzero(divs > 0)
    flags = flag_payments(divs[idx], df.index[idx])
    regular = regular_part(df.index[idx], divs[idx], flags)
    for k in range(len(idx) - 1, -1, -1):
        i = idx[k]
        prev = close[i - 1] if i > 0 else close[i]
        out.append(
            {
                "date": df.index[i].strftime("%Y-%m-%d"),
                "dps": round(float(divs[i] * after[i]), 6),
                "dps_adj": round(float(divs[i]), 6),
                "yield": float(divs[i] / prev) if prev > 0 else None,  # this payment vs the prior close
                "regular": round(float(regular[k]), 6),
                "ratio": flags[k]["ratio"],
                "flag": flags[k]["flag"],
            }
        )
    return out


SPECIAL_RATIO = 1.5  # this many times the usual payment → probably a special dividend
OUTLIER_RATIO = 5.0  # this many times → special or a data error; check before trusting it


def _alike(a: float, b: float) -> bool:
    return a < b * SPECIAL_RATIO and b < a * SPECIAL_RATIO


def _settled(i: int, amounts: np.ndarray, dates: pd.DatetimeIndex) -> bool:
    """Whether a large payment is the new or the seasonal normal: a like one a year before or after, or a
    level that held (three in a row, or two up to now). A repeat within days is a doubled record."""
    days = (dates - dates[i]).days
    if i and days[i - 1] > -20 and _alike(amounts[i - 1], amounts[i]):
        return False
    if any(330 <= abs(d) <= 400 and _alike(a, amounts[i]) for d, a in zip(days, amounts)):
        return True
    run = {}
    for step in (-1, 1):
        j, run[step] = i, 0
        while 0 <= j + step < len(amounts) and _alike(amounts[j], amounts[j + step]) and abs(days[j + step] - days[j]) >= 20:
            j += step
            run[step] += 1
        end = j
    return sum(run.values()) >= 2 or (sum(run.values()) == 1 and end == len(amounts) - 1)


def flag_payments(amounts: np.ndarray, dates: pd.DatetimeIndex) -> list[dict]:
    """Compare each payment (chronological, split-adjusted) with the median of its neighbours
    (up to 8 before, 4 after). Returns ``{"ratio", "flag", "usual"}`` per payment, where flag is
    ``"special"``, ``"outlier"`` or None (also None with fewer than 3 neighbours, and for a level that
    held or comes back every year) and ``usual`` is that median."""
    out = []
    n = len(amounts)
    for i in range(n):
        near = np.r_[amounts[max(0, i - 8):i], amounts[i + 1:i + 5]]
        if len(near) < 3:
            out.append({"ratio": None, "flag": None, "usual": None})
            continue
        base = float(np.median(near))
        ratio = float(amounts[i] / base) if base > 0 else None
        flag = None
        if ratio is not None and ratio >= SPECIAL_RATIO and not _settled(i, amounts, dates):
            flag = "outlier" if ratio >= OUTLIER_RATIO else "special"
        out.append({"ratio": round(ratio, 3) if ratio is not None else None, "flag": flag, "usual": base})
    return out


def regular_part(dates: pd.DatetimeIndex, amounts: np.ndarray, flags: list[dict]) -> np.ndarray:
    """What of each payment (chronological) can be expected again. A flagged one counts with the usual
    amount when it stands in the place of a regular payment, and not at all when it came on top of one:
    closer to a regular one than the regular ones around it are to each other."""
    out = np.array(amounts, dtype=float)
    plain = dates[[f["flag"] is None for f in flags]]
    taken = list(plain)
    for i, f in enumerate(flags):
        if f["flag"] is None:
            continue
        away = np.array((plain - dates[i]).days)
        gaps = np.diff(away[np.abs(away) <= 400])
        # at most 75 days: a company may just have gone from one payment a year to four
        close = min(75.0, float(np.median(gaps)) * 0.6) if len(gaps) else 45.0
        extra = any(abs((d - dates[i]).days) < close for d in taken)
        out[i] = 0.0 if extra else f["usual"]
        if not extra:
            taken.append(dates[i])
    return out
