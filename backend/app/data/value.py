"""Buffett-style value checklist: business quality from the financial statements, then price.

Source: Yahoo Finance annual statements via ``yfinance`` (about 4-5 fiscal years), cached in
``kv`` for a week. Prices and dividends come from our own price history.

Checklist (each item is pass / warn / fail / n/a, with the number behind it):

1. ROE: average >= 15% and never below 10% (warn: average >= 10%)
2. Gross margin (pricing power, "moat"): >= 40% (warn >= 25%)
3. Operating margin: average >= 15% and steady (warn >= 10%)
4. Debt: total debt payable from <= 3 years of net income (warn <= 5)
5. Consistent earnings: profit every year and not shrinking over the period
6. Owner earnings (net income + D&A - capex) at least 80% of net income: earnings backed by cash
7. Light capital needs: capex <= 50% of net income (warn <= 80%)
8. Retained-earnings test: each won/dollar kept (net income - dividends) added at least as much
   market value over the period
9. Shareholder-friendly: share count not rising over the period

Intrinsic value is a two-stage owner-earnings DCF (computed again in the browser so the
inputs can be changed): base = average owner earnings of the last 3 years, ``years`` years
at ``growth``, then ``terminal`` growth, discounted at ``discount``, plus net cash.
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

_ROWS = {
    "income": {
        "revenue": ("Total Revenue", "Operating Revenue"),
        "gross_profit": ("Gross Profit",),
        "operating_income": ("Operating Income", "Total Operating Income As Reported"),
        "net_income": ("Net Income Common Stockholders", "Net Income"),
    },
    "balance": {
        "equity": ("Common Stock Equity", "Stockholders Equity"),
        "total_debt": ("Total Debt",),
        "cash": ("Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents"),
        "shares": ("Ordinary Shares Number", "Share Issued"),
    },
    "cashflow": {
        "operating_cf": ("Operating Cash Flow",),
        "capex": ("Capital Expenditure",),
        "dna": ("Depreciation And Amortization", "Depreciation Amortization Depletion"),
        "dividends_paid": ("Cash Dividends Paid", "Common Stock Dividend Paid"),
    },
}


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _rows(df: pd.DataFrame | None, spec: dict[str, tuple[str, ...]]) -> dict[str, dict[int, float]]:
    out: dict[str, dict[int, float]] = {}
    for key, names in spec.items():
        vals: dict[int, float] = {}
        if df is not None and not df.empty:
            for n in names:
                if n in df.index:
                    for col, v in df.loc[n].items():
                        f = _num(v)
                        if f is not None:
                            vals[pd.Timestamp(col).year] = f
                    if vals:
                        break
        out[key] = vals
    return out


def fetch_raw(symbol: str) -> dict:
    import yfinance as yf

    t = yf.Ticker(symbol)
    raw: dict = {"symbol": symbol, "fetched_at": time.time(), "v": _CACHE_VERSION, "years": {}}
    try:
        info = t.info or {}
    except Exception as e:  # noqa: BLE001 - yfinance raises anything
        log.warning("info failed for %s: %s", symbol, e)
        info = {}
    raw["quote_type"] = info.get("quoteType")
    raw["currency"] = info.get("currency")
    raw["financial_currency"] = info.get("financialCurrency") or info.get("currency")
    raw["shares_outstanding"] = _num(info.get("sharesOutstanding"))
    raw["sector"] = info.get("sector")
    raw["industry"] = info.get("industry")
    if raw["quote_type"] not in (None, "EQUITY"):
        return raw

    frames = {}
    for key, attr in (("income", "income_stmt"), ("balance", "balance_sheet"), ("cashflow", "cashflow")):
        try:
            frames[key] = getattr(t, attr)
        except Exception as e:  # noqa: BLE001
            log.warning("%s failed for %s: %s", attr, symbol, e)
            frames[key] = None
    merged: dict[str, dict[int, float]] = {}
    for key, spec in _ROWS.items():
        merged.update(_rows(frames[key], spec))
    years = sorted({y for vals in merged.values() for y in vals})
    raw["years"] = {str(y): {k: merged[k].get(y) for k in merged} for y in years}
    return raw


# ----------------------------------------------------------------------------- analysis

def _status(value: float | None, good: float, ok: float, higher_is_better: bool = True) -> str:
    if value is None:
        return "na"
    if higher_is_better:
        return "pass" if value >= good else "warn" if value >= ok else "fail"
    return "pass" if value <= good else "warn" if value <= ok else "fail"


def _mean(xs: list[float]) -> float | None:
    xs = [x for x in xs if x is not None]
    return float(np.mean(xs)) if xs else None


def _cagr(a: float | None, b: float | None, years: int) -> float | None:
    if a is None or b is None or a <= 0 or b <= 0 or years <= 0:
        return None
    return (b / a) ** (1 / years) - 1


def long_term_returns(df: pd.DataFrame) -> dict:
    """Total return (dividends reinvested) CAGR over the last 5/10/20 years."""
    close = df["close"]
    tr = (close + df["dividend"]) / close.shift(1)
    idx = tr.fillna(1.0).cumprod()
    end = idx.index[-1]
    out = {}
    for n in (5, 10, 20):
        start = end - pd.DateOffset(years=n)
        if idx.index[0] > start + pd.Timedelta(days=10):
            out[f"cagr_{n}y"] = None
            continue
        a = float(idx[idx.index >= start].iloc[0])
        out[f"cagr_{n}y"] = (float(idx.iloc[-1]) / a) ** (1 / n) - 1
    return out


def dcf(base: float, growth: float, discount: float, terminal: float, years: int = 10) -> float | None:
    """Present value of owner earnings: ``years`` at ``growth`` then a Gordon terminal value."""
    if base is None or base <= 0 or discount <= terminal:
        return None
    pv, oe = 0.0, base
    for t in range(1, years + 1):
        oe *= 1 + growth
        pv += oe / (1 + discount) ** t
    tv = oe * (1 + terminal) / (discount - terminal)
    return pv + tv / (1 + discount) ** years


def _restate_shares(raw: dict, prices: pd.DataFrame | None) -> dict:
    """Count shares in the units of ``prices``, which already reflect splits after the statements were read."""
    if prices is None or "split" not in prices or not raw.get("shares_outstanding") or not raw.get("fetched_at"):
        return raw
    since = prices["split"][prices.index > pd.Timestamp(raw["fetched_at"], unit="s")]
    return raw | {"shares_outstanding": raw["shares_outstanding"] * float(since.prod())}


def analyze(raw: dict, prices: pd.DataFrame | None) -> dict:
    years = sorted(int(y) for y in raw.get("years", {}))
    rows = [dict(year=y, **raw["years"][str(y)]) for y in years]
    # keep years that have the basics; Yahoo leaves the oldest column mostly empty
    rows = [r for r in rows if r.get("net_income") is not None and r.get("equity")]
    out: dict = {
        "symbol": raw["symbol"],
        "currency": raw.get("currency"),
        "financial_currency": raw.get("financial_currency"),
        "sector": raw.get("sector"),
        "industry": raw.get("industry"),
        "available": len(rows) >= 2,
    }
    if prices is not None and len(prices):
        out.update(long_term_returns(prices))
        out["price"] = float(prices["close"].iloc[-1])
        out["price_date"] = prices.index[-1].strftime("%Y-%m-%d")
    if not out["available"]:
        out["reason"] = "재무제표가 없어요 (ETF·지수이거나 Yahoo에 자료가 없는 종목)."
        return out

    annual = []
    for i, r in enumerate(rows):
        prev_eq = rows[i - 1]["equity"] if i else None
        avg_eq = (r["equity"] + prev_eq) / 2 if prev_eq else r["equity"]
        rev = r.get("revenue")
        capex = abs(r["capex"]) if r.get("capex") is not None else None
        oe = r["net_income"] + (r.get("dna") or 0) - capex if capex is not None else None
        annual.append({
            "year": r["year"],
            "revenue": rev,
            "net_income": r["net_income"],
            "roe": r["net_income"] / avg_eq if avg_eq and avg_eq > 0 else None,
            "gross_margin": r["gross_profit"] / rev if rev and r.get("gross_profit") is not None else None,
            "operating_margin": r["operating_income"] / rev if rev and r.get("operating_income") is not None else None,
            "net_margin": r["net_income"] / rev if rev else None,
            "owner_earnings": oe,
            "fcf": (r["operating_cf"] - capex) if r.get("operating_cf") is not None and capex is not None else None,
            "capex": capex,
            "dividends_paid": abs(r["dividends_paid"]) if r.get("dividends_paid") is not None else None,
            "equity": r["equity"],
            "total_debt": r.get("total_debt"),
            "cash": r.get("cash"),
            "shares": r.get("shares"),
        })
    out["annual"] = annual
    first, last = annual[0], annual[-1]
    n_years = last["year"] - first["year"]
    out["first_year"], out["last_year"] = first["year"], last["year"]

    roes = [a["roe"] for a in annual if a["roe"] is not None]
    gms = [a["gross_margin"] for a in annual if a["gross_margin"] is not None]
    oms = [a["operating_margin"] for a in annual if a["operating_margin"] is not None]
    nis = [a["net_income"] for a in annual]
    oes = [a["owner_earnings"] for a in annual if a["owner_earnings"] is not None]
    capexes = [a["capex"] for a in annual if a["capex"] is not None]

    checks = []

    def check(key, title, value, status, detail, why):
        checks.append({"key": key, "title": title, "value": value, "status": status, "detail": detail, "why": why})

    roe_avg = _mean(roes)
    roe_min = min(roes) if roes else None
    st = "na" if roe_avg is None else "pass" if roe_avg >= 0.15 and roe_min >= 0.10 else "warn" if roe_avg >= 0.10 else "fail"
    check("roe", "높고 꾸준한 ROE", roe_avg, st, {"min": roe_min, "years": len(roes)},
          "빌린 돈이 아니라 주주의 돈으로 높은 수익을 꾸준히 내는지. 평균 15% 이상, 최저 10% 이상이면 통과.")

    gm = _mean(gms)
    check("gross_margin", "가격 결정력 (매출총이익률)", gm, _status(gm, 0.40, 0.25), {},
          "원가보다 훨씬 비싸게 팔 수 있는 회사는 경쟁자가 쉽게 못 따라오는 해자가 있다는 신호. 40% 이상이면 통과.")

    om = _mean(oms)
    om_sd = float(np.std(oms)) if len(oms) >= 2 else None
    st = _status(om, 0.15, 0.10)
    if st == "pass" and om_sd is not None and om_sd > 0.06:
        st = "warn"  # high but jumpy
    check("operating_margin", "안정적인 영업이익률", om, st, {"sd": om_sd},
          "본업에서 남기는 돈이 많고 해마다 크게 흔들리지 않는지. 평균 15% 이상이고 들쭉날쭉하지 않으면 통과.")

    debt = last.get("total_debt")
    years_to_repay = (debt / last["net_income"]) if debt is not None and last["net_income"] > 0 else None
    if debt is not None and debt <= 0:
        years_to_repay = 0.0
    st = _status(years_to_repay, 3, 5, higher_is_better=False) if last["net_income"] > 0 else "fail"
    if (raw.get("sector") or "") == "Financial Services":
        st = "na"  # deposits and borrowing are a bank's/insurer's raw material, not a warning sign
    check("debt", "적은 부채", years_to_repay, st,
          {"debt": debt, "debt_to_equity": (debt / last["equity"]) if debt is not None and last["equity"] > 0 else None},
          "불황이 와도 버틸 수 있게 빚이 적은지. 총부채를 최근 순이익 3년 치 안에 갚을 수 있으면 통과.")

    all_positive = all(x > 0 for x in nis)
    growth = _cagr(nis[0], nis[-1], n_years)
    st = "fail" if not all_positive else "pass" if (growth or 0) >= 0 else "warn"
    check("earnings", "꾸준한 이익", growth, st, {"all_positive": all_positive, "years": len(nis)},
          "적자 없이 이익을 내고, 그 이익이 줄지 않고 커지는지. 매년 흑자이고 기간 전체로 늘었으면 통과.")

    oe_ratio = (sum(oes) / sum(nis[-len(oes):])) if oes and sum(nis[-len(oes):]) > 0 else None
    check("owner_earnings", "현금으로 뒷받침되는 이익", oe_ratio, _status(oe_ratio, 0.8, 0.5),
          {"latest": oes[-1] if oes else None},
          "버핏이 말하는 오너 어닝(순이익 + 감가상각 − 설비투자)이 순이익의 80% 이상이면 장부상 이익이 실제 현금으로 들어온다는 뜻.")

    capex_ratio = (sum(capexes) / sum(nis[-len(capexes):])) if capexes and sum(nis[-len(capexes):]) > 0 else None
    check("capex", "적은 설비투자 부담", capex_ratio, _status(capex_ratio, 0.5, 0.8, higher_is_better=False), {},
          "번 돈을 공장·설비에 계속 다시 쏟아붓지 않아도 되는 사업인지. 설비투자가 순이익의 50% 이하면 통과.")

    # retained-earnings test: market value added vs earnings kept (same share count assumed)
    retained = None
    mv_added = None
    if prices is not None and len(prices) and raw.get("shares_outstanding") and \
            raw.get("currency") == raw.get("financial_currency"):
        close = prices["close"]
        start_close = close[close.index <= pd.Timestamp(f"{first['year']}-12-31")]
        if len(start_close):
            mcap_now = float(close.iloc[-1]) * raw["shares_outstanding"]
            mcap_then = float(start_close.iloc[-1]) * raw["shares_outstanding"]
            mv_added = mcap_now - mcap_then
            kept = [a["net_income"] - (a["dividends_paid"] or 0) for a in annual[1:]]
            retained = sum(kept) if kept else None
    ratio = (mv_added / retained) if retained and retained > 0 and mv_added is not None else None
    st = "na" if ratio is None else "pass" if ratio >= 1 else "warn" if ratio >= 0.5 else "fail"
    check("retained", "유보이익 1달러 테스트", ratio, st, {"market_value_added": mv_added, "retained": retained},
          "배당하지 않고 회사에 남긴 이익 1원이 시가총액을 1원 이상 늘렸는지. 경영진이 남긴 돈을 잘 굴렸다는 증거.")

    sh = [a["shares"] for a in annual if a["shares"]]
    sh_change = _cagr(sh[0], sh[-1], n_years) if len(sh) >= 2 else None
    check("shares", "주주 몫 지키기 (주식 수)", sh_change, _status(sh_change, 0.0, 0.01, higher_is_better=False),
          {"first": sh[0] if sh else None, "last": sh[-1] if sh else None},
          "신주 발행으로 기존 주주 몫을 희석하지 않는지. 주식 수가 늘지 않았거나 자사주 매입으로 줄었으면 통과.")

    out["checks"] = checks
    scored = [c for c in checks if c["status"] != "na"]
    out["score"] = sum(1 for c in scored if c["status"] == "pass") + 0.5 * sum(1 for c in scored if c["status"] == "warn")
    out["score_max"] = len(scored)

    # ---- valuation
    price = out.get("price")
    shares = raw.get("shares_outstanding")
    same_ccy = raw.get("currency") == raw.get("financial_currency")
    mcap = price * shares if price and shares and same_ccy else None
    base_oe = _mean(oes[-3:]) if oes else None
    oe_growth = _cagr(oes[0], oes[-1], annual[-1]["year"] - annual[-len(oes)]["year"]) if len(oes) >= 2 else None
    ni_growth = growth
    suggested = next((g for g in (oe_growth, ni_growth) if g is not None), 0.03)
    suggested = float(min(max(suggested, 0.0), 0.12))  # conservative: no shrinking, at most 12%
    net_cash = (last.get("cash") or 0) - (last.get("total_debt") or 0)
    val = {
        "market_cap": mcap,
        "shares": shares,
        "pe": mcap / last["net_income"] if mcap and last["net_income"] > 0 else None,
        "pb": mcap / last["equity"] if mcap and last["equity"] > 0 else None,
        "owner_earnings_base": base_oe,
        "owner_earnings_yield": base_oe / mcap if mcap and base_oe else None,
        "earnings_yield": last["net_income"] / mcap if mcap else None,
        "net_cash": net_cash,
        "suggested_growth": suggested,
        "growth_history": {"owner_earnings": oe_growth, "net_income": ni_growth},
        "discount": 0.10,
        "terminal": 0.025,
        "years": 10,
    }
    iv = dcf(base_oe, suggested, 0.10, 0.025) if base_oe else None
    if iv is not None and shares:
        val["intrinsic_value"] = iv + net_cash
        val["intrinsic_per_share"] = (iv + net_cash) / shares
        val["margin_of_safety"] = (1 - price / val["intrinsic_per_share"]) if price and val["intrinsic_per_share"] > 0 else None
    out["valuation"] = val if same_ccy else {**val, "note": "주가 통화와 재무제표 통화가 달라 가치평가를 생략했어요."}
    return out


# ----------------------------------------------------------------------------- cache

def _stored(symbol: str) -> dict | None:
    """The stored copy, whatever its age."""
    try:
        raw = json.loads(db.kv_get(f"value:{symbol}") or "null")
    except ValueError:
        return None
    return raw if raw and raw.get("v") == _CACHE_VERSION else None


def _load(symbol: str) -> dict:
    """Stored statements at once (old ones are renewed meanwhile); wait only for new or very old ones."""
    raw = _stored(symbol)
    if not raw:
        return _fetch(symbol)
    age = time.time() - raw.get("fetched_at", 0)
    key = f"value:{symbol}"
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
    rows = list((raw.get("years") or {}).values())
    return {k for k in ("quote_type", "shares_outstanding") if raw.get(k)} | {
        k for k in ("net_income", "equity", "operating_cf") if any(r.get(k) is not None for r in rows)}


def _fetch(symbol: str) -> dict:
    raw = fetch_raw(symbol)
    old = _stored(symbol)
    if old and _parts(old) - _parts(raw):  # part of the source did not answer: keep the good copy
        raise ValueError(f"incomplete answer for {symbol}: no {', '.join(sorted(_parts(old) - _parts(raw)))}")
    db.kv_set(f"value:{symbol}", json.dumps(raw))
    return raw


def renew(symbol: str) -> None:
    old = _stored(symbol)
    if not old or time.time() - old.get("fetched_at", 0) > (TTL_HOURS - 12) * 3600:
        _fetch(symbol)


def get(symbol: str) -> dict:
    raw = _load(symbol)
    refresh.touch("value", symbol)  # only what exists
    try:
        prices = get_history(symbol).df
    except Exception:  # noqa: BLE001
        prices = None
    return analyze(_restate_shares(raw, prices), prices)


def _safe_get(symbol: str) -> dict:
    try:
        return get(symbol)
    except Exception as e:  # noqa: BLE001
        log.warning("value analysis failed for %s: %s", symbol, e)
        return {"symbol": symbol, "available": False, "reason": "데이터를 가져오지 못했어요."}


def get_many(symbols: list[str]) -> dict[str, dict]:
    with ThreadPoolExecutor(max_workers=min(6, max(1, len(symbols)))) as ex:
        return dict(zip(symbols, ex.map(_safe_get, symbols)))
