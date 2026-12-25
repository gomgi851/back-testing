"""Shareholder-return fundamentals: dividends paid, share buybacks, share count.

Source: Yahoo Finance via ``yfinance`` (free):

* annual cash-flow statement (last ~4-5 fiscal years): ``Repurchase Of Capital Stock``,
  ``Cash Dividends Paid``, ``Common Stock Issuance``
* annual income statement: ``Net Income``
* the same items per quarter (last ~5), for the running year and the last four quarters. Yahoo leaves out
  quarters of many Korean companies, so theirs come from WiseReport's cash-flow statement where it does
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
import re
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from .. import db
from . import refresh
from .kr_returns import _http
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


ITEMS = {
    "buybacks": ("Repurchase Of Capital Stock", "Common Stock Payments"),
    "dividends_paid": ("Cash Dividends Paid", "Common Stock Dividend Paid"),
    "net_income": ("Net Income Common Stockholders", "Net Income"),
}


def _quarter_rows(df: pd.DataFrame | None, fields: tuple[str, ...]) -> dict[str, dict]:
    """{"2026-09": {field: value or None}} of the quarters the statement holds anything for."""
    if df is None or df.empty:
        return {}
    out: dict[str, dict] = {}
    for i, col in enumerate(df.columns):
        if not df.iloc[:, i].notna().any():
            continue
        row = {}
        for f in fields:
            name = next((n for n in ITEMS[f] if n in df.index), None)
            v = _num(df.loc[name].iloc[i]) if name else None
            row[f] = v if v is None or f == "net_income" else abs(v)
        out[pd.Timestamp(col).strftime("%Y-%m")] = row
    return out


WISE_URL = "https://navercomp.wisereport.co.kr/v2/company/"


def parse_wise(data: dict) -> dict[str, dict]:
    """{"2026-09": {"buybacks", "dividends_paid"}} from WiseReport's quarterly cash-flow statement. An
    item without a figure in a quarter that has a statement was not there: 0. Pure function."""
    rows = data.get("DATA") or []
    out = {}
    for i, title in enumerate(data.get("YYMM") or [], 1):
        m = re.match(r"(20\d\d)/(\d\d)(?!\(E\))", title)
        values = {r.get("ACC_NM", "").strip("."): [] for r in rows}
        for r in rows:
            if (v := _num(r.get(f"DATA{i}"))) is not None:
                values[r.get("ACC_NM", "").strip(".")].append(v)
        if m and any(values.values()):
            # the page lists dividends under each activity; a company fills in one of them
            paid = values.get("배당금지급(-)", []) + values.get("배당금지급", [])
            out[f"{m[1]}-{m[2]}"] = {"buybacks": abs(sum(values.get("자기주식의취득", []))) * 1e8, "dividends_paid": abs(sum(paid)) * 1e8}
    return out


def _wise_quarters(symbol: str) -> dict[str, dict]:
    code = symbol[:5] + "0"  # preferred shares: the company's common share
    http = _http()
    page = http.get(WISE_URL + "c1030001.aspx", params={"cmp_cd": code, "cn": ""}, timeout=15)
    page.raise_for_status()
    key = re.search(r"encparam\s*[:=]\s*'([^']+)'", page.text)
    if not key:
        return {}
    r = http.get(WISE_URL + "cF3002.aspx", timeout=15, headers={"Referer": page.url, "X-Requested-With": "XMLHttpRequest"},
                 params={"cmp_cd": code, "frq": 1, "rpt": 2, "finGubun": "MAIN", "frqTyp": 1, "cn": "", "encparam": key[1]})
    r.raise_for_status()
    return parse_wise(r.json())


def join_quarters(cash: dict[str, dict], income: dict[str, dict], other: dict[str, dict], never: set[str]) -> list[dict]:
    """The last five quarters with a cash-flow statement, oldest first. An item comes from one source
    throughout: ``cash``, or ``other`` where ``cash`` has holes. ``never``: items missing from the yearly
    statements too, so a hole means none. Pure function."""
    ends = sorted(set(cash) | set(other))
    known = [e for e in ends if income.get(e, {}).get("net_income") is not None]
    if known:  # the income of the newest quarter may come later than its cash flow
        ends = [e for e in ends if e <= known[-1]]
    ends = ends[-5:]
    out = [{"end": e, "net_income": income.get(e, {}).get("net_income")} for e in ends]
    for f in ("buybacks", "dividends_paid"):
        mine = [cash.get(e, {}).get(f) for e in ends]
        theirs = [other.get(e, {}).get(f) for e in ends]
        # nothing adds up more than four quarters, so an older one may be missing there
        if None in mine and None not in theirs[-4:] and not any(a and b == 0 for a, b in zip(mine, theirs)):
            mine = theirs  # it does list what ``cash`` knows of
        for q, v in zip(out, mine):
            q[f] = 0.0 if v is None and f in never and q["end"] in cash and not any(theirs) else v
    return out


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
        return raw | {"quarters": []}  # ETFs / funds / indexes: nothing more to fetch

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
    ends = [pd.Timestamp(c) for df in (cf, inc) if df is not None and not df.empty for c in df.columns if df[c].notna().any()]
    raw["annual_end"] = max(ends).strftime("%Y-%m") if ends else None
    parts: list[dict] = []
    for part in (lambda: _quarter_rows(t.quarterly_cashflow, ("buybacks", "dividends_paid")),
                 lambda: _quarter_rows(t.quarterly_income_stmt, ("net_income",)),
                 lambda: _wise_quarters(symbol) if symbol.endswith((".KS", ".KQ")) else {}):
        try:
            parts.append(part())
        except Exception as e:  # noqa: BLE001 - the other parts still stand
            log.warning("quarters failed for %s: %s", symbol, e)
            parts.append({})
            raw["partial"] = True  # to be asked again
    raw["quarters"] = join_quarters(*parts, {f for f, got in (("buybacks", buy), ("dividends_paid", div)) if not got})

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


def _month(end: str) -> int:
    return int(end[:4]) * 12 + int(end[5:7]) - 1


def _sum(quarters: list[dict]) -> dict:
    """The quarters added up; an item missing in one of them is unknown."""
    out: dict = {}
    for f in ITEMS:
        values = [q.get(f) for q in quarters]
        out[f] = None if None in values else sum(values)
    return out


def recent(quarters: list[dict], annual_end: str | None) -> tuple[dict | None, dict | None]:
    """(fiscal year after the last yearly statement as far as reported, last four quarters), each {"from",
    "to", items}. Both are None without a later quarter or with a gap between theirs; the last four
    quarters also when one of their items is unknown. Pure function."""
    def span(qs: list[dict]) -> dict:
        first = _month(qs[0]["end"]) - 2
        return {"from": f"{first // 12}-{first % 12 + 1:02d}", "to": qs[-1]["end"], **_sum(qs)}

    if not annual_end or not quarters or quarters[-1]["end"] <= annual_end:
        return None, None
    after = [q for q in quarters if q["end"] > annual_end][:4]  # the yearly statement may come late
    unbroken = all(_month(q["end"]) == _month(annual_end) + 3 * (i + 1) for i, q in enumerate(after))
    last4 = quarters[-4:]
    whole = len(last4) == 4 and _month(last4[-1]["end"]) - _month(last4[0]["end"]) == 9
    year = span(last4) if whole else None
    return span(after) if unbroken else None, year if year and all(year[f] is not None for f in ITEMS) else None


def _cagr(a: float | None, b: float | None, years: int) -> float | None:
    if not a or not b or years <= 0 or a <= 0 or b <= 0:
        return None
    return (b / a) ** (1 / years) - 1


def summarize(raw: dict, splits: pd.Series | None, this_year: int) -> dict:
    """Derived shareholder-return metrics for the UI: over the last four quarters where all of them are
    known, else over the last fiscal year. Share counts are compared up to the year before ``this_year``."""
    qt = raw.get("quote_type")
    out: dict = {
        "symbol": raw.get("symbol"),
        "quote_type": qt,
        "currency": raw.get("financial_currency") or raw.get("currency"),
        "market_cap": raw.get("market_cap"),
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

    out["running"], year = recent(raw.get("quarters") or [], raw.get("annual_end"))
    if year:
        latest = year
        out["period_to"] = year["to"]
    if latest:
        b = latest.get("buybacks") or 0.0
        d = latest.get("dividends_paid") or 0.0
        ni = latest.get("net_income")
        out["latest_year"] = with_data[0]["year"] if with_data else None
        out["buybacks"] = b
        out["dividends_paid"] = d
        out["buyback_yield"] = y(b)
        out["dividend_yield_cf"] = y(d)
        out["shareholder_yield"] = y(b + d)
        out["buyback_share"] = b / (b + d) if (b + d) > 0 else None
        out["total_payout_ratio"] = (b + d) / ni if ni and ni > 0 else None
        out["payout_ratio"] = d / ni if ni and ni > 0 and latest.get("dividends_paid") is not None else None
        last3 = with_data[:3]
        out["buyback_yield_3y"] = y(sum(a.get("buybacks") or 0.0 for a in last3) / len(last3)) if last3 else None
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
    if (age <= TTL_HOURS * 3600 and _whole(raw)) or refresh.failing(key):
        return raw
    if age <= SERVE_STALE_HOURS * 3600:
        refresh.background(key, lambda: _fetch(symbol, whole=True))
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
    return {k for k in ("quote_type", "annual", "quarters", "shares") if raw.get(k)}


def _whole(raw: dict) -> bool:
    """Copies from before the quarters were kept, or with a source that failed, are renewed early."""
    return "quarters" in raw and not raw.get("partial")


def _fetch(symbol: str, whole: bool = False) -> dict:
    """``whole``: a source that failed counts as a failure, although the rest is stored."""
    raw = fetch_raw(symbol)
    old = _stored(symbol)
    if old and _whole(old) and not _whole(raw):
        raise ValueError(f"incomplete quarters for {symbol}")
    if old and _parts(old) - _parts(raw):  # part of the source did not answer: keep the good copy
        raise ValueError(f"incomplete answer for {symbol}: no {', '.join(sorted(_parts(old) - _parts(raw)))}")
    db.kv_set(f"fund:{symbol}", json.dumps(raw))
    if whole and not _whole(raw):
        raise ValueError(f"incomplete quarters for {symbol}")
    return raw


def renew(symbol: str) -> None:
    old = _stored(symbol)
    if not old or not _whole(old) or time.time() - old.get("fetched_at", 0) > (TTL_HOURS - 12) * 3600:
        _fetch(symbol, whole=True)


def get(symbol: str) -> dict:
    raw = _load(symbol)
    refresh.touch("fund", symbol)  # only what exists
    try:
        splits = get_history(symbol).df["split"]
    except Exception:  # noqa: BLE001 - price data missing just means no split adjustment
        splits = None
    today = pd.Timestamp.today()
    # the running year's median share count says enough once half of the year is in it
    return summarize(raw, splits, today.year + (today.month >= 7))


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
