"""Shareholder-return fundamentals: dividends paid, share buybacks, share count.

Source: Yahoo Finance via ``yfinance`` (free):

* annual cash-flow statement (last ~4-5 fiscal years): ``Repurchase Of Capital Stock``,
  ``Cash Dividends Paid``, ``Common Stock Issuance``
* annual income statement: ``Net Income``
* ``get_shares_full``: shares-outstanding history (NOT split-adjusted and somewhat noisy;
  we split-adjust it with the price history's split events and use yearly medians)
* ``info``: market cap, payout ratio, quote type

Results are cached in the ``kv`` table for ``FUNDAMENTALS_TTL_HOURS``.
ETFs and indexes have no such data; they come back with ``available = False``.
"""

from __future__ import annotations

import json
import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from .. import db
from . import refresh
from .prices import get_history

log = logging.getLogger(__name__)

TTL_HOURS = 24 * 7
SERVE_STALE_HOURS = 24 * 45
_CACHE_VERSION = 1


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _row(df: pd.DataFrame, *names: str) -> dict[int, float]:
    """First matching statement row as {fiscal_year: value} (NaN dropped)."""
    if df is None or df.empty:
        return {}
    for n in names:
        if n in df.index:
            out = {}
            for col, v in df.loc[n].items():
                f = _num(v)
                if f is not None:
                    out[pd.Timestamp(col).year] = f
            return out
    return {}


def fetch_raw(symbol: str) -> dict:
    """Download the raw fundamentals for one symbol (JSON-serialisable)."""
    import yfinance as yf

    t = yf.Ticker(symbol)
    raw: dict = {"symbol": symbol, "fetched_at": time.time(), "v": _CACHE_VERSION}
    try:
        info = t.info or {}
    except Exception as e:  # noqa: BLE001 - yfinance raises anything
        log.warning("info failed for %s: %s", symbol, e)
        info = {}
    raw["quote_type"] = info.get("quoteType")
    raw["currency"] = info.get("currency")
    raw["financial_currency"] = info.get("financialCurrency") or info.get("currency")
    raw["market_cap"] = _num(info.get("marketCap"))
    raw["payout_ratio"] = _num(info.get("payoutRatio"))
    raw["shares_outstanding"] = _num(info.get("sharesOutstanding"))

    if raw["quote_type"] not in (None, "EQUITY"):
        return raw  # ETFs / funds / indexes: nothing more to fetch

    try:
        cf = t.cashflow
    except Exception as e:  # noqa: BLE001
        log.warning("cashflow failed for %s: %s", symbol, e)
        cf = None
    try:
        inc = t.income_stmt
    except Exception as e:  # noqa: BLE001
        log.warning("income_stmt failed for %s: %s", symbol, e)
        inc = None
    buy = _row(cf, "Repurchase Of Capital Stock", "Common Stock Payments")
    div = _row(cf, "Cash Dividends Paid", "Common Stock Dividend Paid")
    iss = _row(cf, "Common Stock Issuance", "Issuance Of Capital Stock")
    ni = _row(inc, "Net Income Common Stockholders", "Net Income")
    years = sorted(set(buy) | set(div) | set(ni), reverse=True)
    raw["annual"] = [
        {
            "year": y,
            # statements report outflows as negatives; store positive amounts
            "buybacks": abs(buy[y]) if y in buy else None,
            "dividends_paid": abs(div[y]) if y in div else None,
            "issuance": abs(iss[y]) if y in iss else None,
            "net_income": ni.get(y),
        }
        for y in years
    ]

    try:
        sh = t.get_shares_full(start="2010-01-01")
    except Exception as e:  # noqa: BLE001
        log.warning("shares_full failed for %s: %s", symbol, e)
        sh = None
    if sh is not None and len(sh):
        sh = sh[~sh.index.duplicated(keep="last")]
        idx = pd.DatetimeIndex(sh.index)
        if idx.tz is not None:
            idx = idx.tz_localize(None)
        raw["shares"] = [[d.strftime("%Y-%m-%d"), float(v)] for d, v in zip(idx, sh.to_numpy()) if v and v > 0]
    return raw


def shares_by_year(points: list[list], splits: pd.Series) -> dict[int, float]:
    """Yearly median share count, restated in today's (post-split) share units.

    ``splits`` is the price history's split column (ratio per date, 1.0 = none).
    """
    if not points:
        return {}
    s = pd.Series([p[1] for p in points], index=pd.DatetimeIndex([p[0] for p in points])).sort_index()
    sp = splits[splits != 1.0] if splits is not None and len(splits) else pd.Series(dtype=float)
    if len(sp):
        # factor(t) = product of splits dated after t
        sp = sp.sort_index()
        after = np.append(np.cumprod(sp.to_numpy()[::-1])[::-1], 1.0)  # after[i]: splits from the i-th on
        factors = after[sp.index.searchsorted(s.index, side="right")]
        s = s * factors
    yearly = s.groupby(s.index.year).median()
    return {int(y): float(v) for y, v in yearly.items()}


def _cagr(a: float | None, b: float | None, years: int) -> float | None:
    if not a or not b or years <= 0 or a <= 0 or b <= 0:
        return None
    return (b / a) ** (1 / years) - 1


def summarize(raw: dict, splits: pd.Series | None, this_year: int) -> dict:
    """Derived shareholder-return metrics for the UI."""
    qt = raw.get("quote_type")
    out: dict = {
        "symbol": raw.get("symbol"),
        "quote_type": qt,
        "currency": raw.get("financial_currency") or raw.get("currency"),
        "market_cap": raw.get("market_cap"),
        "payout_ratio": raw.get("payout_ratio"),
        "available": qt == "EQUITY" and bool(raw.get("annual") or raw.get("shares")),
    }
    if not out["available"]:
        return out

    annual = raw.get("annual") or []
    mc = raw.get("market_cap")
    same_ccy = (raw.get("financial_currency") or raw.get("currency")) == raw.get("currency")
    with_data = [a for a in annual if a.get("buybacks") is not None or a.get("dividends_paid") is not None]
    latest = with_data[0] if with_data else None

    def y(v):  # yield on current market cap
        return v / mc if (v is not None and mc and same_ccy) else None

    if latest:
        b = latest.get("buybacks") or 0.0
        d = latest.get("dividends_paid") or 0.0
        ni = latest.get("net_income")
        out["latest_year"] = latest["year"]
        out["buybacks"] = b
        out["dividends_paid"] = d
        out["buyback_yield"] = y(b)
        out["dividend_yield_cf"] = y(d)
        out["shareholder_yield"] = y(b + d)
        out["buyback_share"] = b / (b + d) if (b + d) > 0 else None
        out["total_payout_ratio"] = (b + d) / ni if ni and ni > 0 else None
        last3 = with_data[:3]
        out["buyback_yield_3y"] = y(sum(a.get("buybacks") or 0.0 for a in last3) / len(last3))
    out["annual"] = annual

    by_year = shares_by_year(raw.get("shares") or [], splits)
    full = {k: v for k, v in by_year.items() if k < this_year}
    out["shares_by_year"] = {str(k): v for k, v in sorted(by_year.items())}
    if full:
        last = max(full)
        out["shares_change_1y"] = (full[last] / full[last - 1] - 1) if last - 1 in full else None
        out["shares_cagr_3y"] = _cagr(full.get(last - 3), full[last], 3)
        out["shares_cagr_5y"] = _cagr(full.get(last - 5), full[last], 5)
        out["shares_last_year"] = last
    return out


def _stored(symbol: str) -> dict | None:
    """The stored copy, whatever its age."""
    try:
        raw = json.loads(db.kv_get(f"fund:{symbol}") or "null")
    except ValueError:
        return None
    return raw if raw and raw.get("v") == _CACHE_VERSION else None


def _load(symbol: str) -> dict:
    """Stored statements at once (old ones are renewed meanwhile); wait only for new or very old ones."""
    raw = _stored(symbol)
    if not raw:
        return _fetch(symbol)
    age = time.time() - raw.get("fetched_at", 0)
    key = f"fund:{symbol}"
    if age <= TTL_HOURS * 3600 or refresh.failing(key):
        return raw
    if age <= SERVE_STALE_HOURS * 3600:
        refresh.background(key, lambda: _fetch(symbol))
        return raw
    try:
        raw = _fetch(symbol)
        refresh.report(key, True)
    except Exception as e:  # noqa: BLE001 - an old copy beats none
        log.warning("%s: keeping very old statements: %s", symbol, e)
        refresh.report(key, False)
    return raw


def _parts(raw: dict) -> set[str]:
    """What the source gave us; used to tell an incomplete answer."""
    return {k for k in ("quote_type", "annual", "shares") if raw.get(k)}


def _fetch(symbol: str) -> dict:
    raw = fetch_raw(symbol)
    old = _stored(symbol)
    if old and _parts(old) - _parts(raw):  # part of the source did not answer: keep the good copy
        raise ValueError(f"incomplete answer for {symbol}: no {', '.join(sorted(_parts(old) - _parts(raw)))}")
    db.kv_set(f"fund:{symbol}", json.dumps(raw))
    return raw


def renew(symbol: str) -> None:
    old = _stored(symbol)
    if not old or time.time() - old.get("fetched_at", 0) > (TTL_HOURS - 12) * 3600:
        _fetch(symbol)


def get(symbol: str) -> dict:
    raw = _load(symbol)
    refresh.touch("fund", symbol)  # only what exists
    try:
        splits = get_history(symbol).df["split"]
    except Exception:  # noqa: BLE001 - price data missing just means no split adjustment
        splits = None
    return summarize(raw, splits, pd.Timestamp.today().year)


def get_many(symbols: list[str]) -> dict[str, dict]:
    with ThreadPoolExecutor(max_workers=min(6, max(1, len(symbols)))) as ex:
        results = list(ex.map(_safe_get, symbols))
    return dict(zip(symbols, results))


def _safe_get(symbol: str) -> dict:
    try:
        return get(symbol)
    except Exception as e:  # noqa: BLE001
        log.warning("fundamentals failed for %s: %s", symbol, e)
        return {"symbol": symbol, "available": False, "error": "데이터를 가져오지 못했습니다."}
