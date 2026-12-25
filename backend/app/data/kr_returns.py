"""Korean shareholder-return ranking (ported from the BaeDangKing project).

Universe: KOSPI top 500 + KOSDAQ top 300 common stocks by market cap, at least
5,000억원, ETF/ETN/SPAC excluded.

Sources (all free, public pages; requests are spaced out and cached in ``kv``):

* market cap / price: Naver mobile stock API (``m.stock.naver.com``)
* share buybacks: KRX KIND 자기주식 취득 공시 (``/corpgeneral/treasurystk.do``), one
  request per market and year, summed by report date
* dividends: KRX KIND 배당정보 (``/disclosureinfo/dividendinfo.do``), one request per
  market and fiscal year: year-end shares, DPS, payout ratio and total cash dividend
* payments per year (quarterly-dividend bonus): one batched Yahoo monthly download

Score (same as BaeDangKing)::

    [avg TSY]^0.4 × [persistence]^0.3 × [CAGR score]^0.2 × [health]^0.1
        × [buyback multiplier] × [quarterly bonus]

* TSY: (buybacks + dividends of a year) ÷ current market cap
* persistence: 40% share of years with dividends + 60% share of years with buybacks
* CAGR score: growth of yearly returns, first→last year, ÷ 10%, clamped to 0.2–1.5
* health: (net income estimated from payout ratios × years) ÷ total returned, ≤ 1.2
* buyback multiplier: 0.5 + buyback share of the total returned
* quarterly bonus: 1 + 0.1 × share of years with 4+ dividend payments

If the end year is the current year, the score uses data up to last year; the
amounts shown still include this year's events.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import date
from typing import Callable

import requests

from .. import db

log = logging.getLogger(__name__)

KIND = "https://kind.krx.co.kr"
NAVER_API = "https://m.stock.naver.com/api/stocks/marketValue"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"

MARKETS = ("kospi", "kosdaq")
TOP_LIMITS = {"kospi": 500, "kosdaq": 300}
MIN_MARKET_CAP = 500_000_000_000  # 5,000억원
FIRST_YEAR = 2010
REQUEST_GAP = 0.8  # seconds between requests to the same site
_CACHE_VERSION = 1
RETRY_AFTER = 300  # seconds before a failed dataset is asked for again

_EXCLUDED_PREFIXES = ("KODEX", "TIGER", "KOSEF", "KBSTAR", "KINDEX", "HANARO", "ARIRANG", "SOL", "ACE",
                      "TIMEFOLIO", "RISE", "PLUS")


# ----------------------------------------------------------------------------- parsing helpers

def _num(text: str | None) -> float:
    t = re.sub(r"[\s,%]", "", text or "")
    if not t or t == "-":
        return 0.0
    try:
        return float(t)
    except ValueError:
        return 0.0


def _num_or_none(text: str | None) -> float | None:
    t = re.sub(r"[\s,%]", "", text or "")
    if not t or t == "-":
        return None
    try:
        return float(t)
    except ValueError:
        return None


def _text(el) -> str:
    return re.sub(r"\s+", " ", el.text_content().replace("\xa0", " ")).strip()


def is_excluded_name(name: str) -> bool:
    compact = re.sub(r"\s+", "", name)
    upper = compact.upper()
    if not compact:
        return True
    if "ETF" in upper or "ETN" in upper or "스팩" in compact or "SPAC" in upper:
        return True
    return upper.startswith(_EXCLUDED_PREFIXES)


def _company_cell(td) -> tuple[str, str, str] | None:
    """(name, kind code, market) from a KIND company cell, or None if it isn't one."""
    a = td.xpath(".//a[@id='companysum']")
    if not a:
        return None
    name = (a[0].get("title") or _text(a[0])).strip()
    m = re.search(r"companysummary_open\('([^']+)'\)", a[0].get("onclick") or "")
    alts = " ".join(img.get("alt") or "" for img in td.xpath(".//img"))
    market = "kosdaq" if "코스닥" in alts else "kospi"
    return name, (m.group(1) if m else ""), market


def parse_treasury(html: str) -> list[dict]:
    """KIND 자기주식 취득 공시 table → events."""
    import lxml.html

    if "<tbody" not in html:
        return []
    out = []
    for tr in lxml.html.fromstring(html).xpath("//tbody/tr"):
        tds = tr.xpath("./td")
        if len(tds) < 8:
            continue
        cell = _company_cell(tds[1])
        if not cell:
            continue
        kind_text = _text(tds[2])
        if "처분" in kind_text and "취득" not in kind_text:
            continue
        method = next((m for m in ("직접", "신탁", "스톡옵션") if m in kind_text), "기타")
        name, kcode, market = cell
        out.append({
            "date": _text(tds[0])[:10],
            "name": name,
            "kcode": kcode,
            "market": market,
            "method": method,
            "period": _text(tds[3]).replace(" ~", " ~ ").replace("  ", " "),
            "reported_shares": _num(_text(tds[4])),
            "executed_shares": _num(_text(tds[5])),
            "executed_ratio": _num_or_none(_text(tds[6])),
            "amount": _num(_text(tds[7])),
        })
    return out


def parse_dividend_info(html: str) -> list[dict]:
    """KIND 배당정보 table → one row per company and fiscal year (share classes summed)."""
    import lxml.html

    if "<tbody" not in html:
        return []
    rows: dict[tuple[str, int], dict] = {}
    current: tuple[str, str, str] | None = None
    for tr in lxml.html.fromstring(html).xpath("//tbody/tr"):
        tds = tr.xpath("./td")
        cell = _company_cell(tds[0]) if tds else None
        if cell:
            current, off = cell, 1
        else:
            off = 0
        if not current or len(tds) < 11 + off:
            continue
        year = int(_num(_text(tds[off])))
        if not year:
            continue
        name, kcode, market = current
        total = _num(_text(tds[off + 9]))
        shares = _num(_text(tds[off + 6]))
        dps = _num(_text(tds[off + 7]))
        if not total and shares and dps:
            total = shares * dps
        key = (kcode or name, year)
        r = rows.get(key)
        if r is None:
            rows[key] = {
                "name": name,
                "kcode": kcode,
                "market": market,
                "year": year,
                "month": _text(tds[off + 1]),
                "sector": _text(tds[off + 2]),
                "shares": shares,
                "dps": dps,
                "payout": _num_or_none(_text(tds[off + 8])),
                "total": total,
                "yield": _num_or_none(_text(tds[off + 10])),
            }
        else:  # another share class (preferred) of the same company
            r["total"] += total
    return [r for r in rows.values() if r["total"] > 0]


# ----------------------------------------------------------------------------- fetching

_session_lock = threading.Lock()
_session: requests.Session | None = None
_last_request: dict[str, float] = {}


def _http() -> requests.Session:
    global _session
    with _session_lock:
        if _session is None:
            _session = requests.Session()
            _session.headers["User-Agent"] = UA
        return _session


_pace_lock = threading.Lock()


def _pace(site: str) -> None:
    """Wait for this request's turn: turns are ``REQUEST_GAP`` apart, whichever thread asks."""
    with _pace_lock:
        turn = max(time.monotonic(), _last_request.get(site, 0) + REQUEST_GAP)
        _last_request[site] = turn
    time.sleep(max(0.0, turn - time.monotonic()))


def _kind_post(path: str, form: dict) -> str:
    last: Exception | None = None
    for attempt in range(4):
        _pace("kind")
        try:
            r = _http().post(f"{KIND}{path}", data=form, timeout=60,
                             headers={"Referer": f"{KIND}{path}?method=loadInitPage"})
            if r.status_code in (403, 429):
                raise requests.HTTPError(f"KIND throttled ({r.status_code})")
            r.raise_for_status()
            r.encoding = r.encoding or "utf-8"
            return r.text
        except requests.RequestException as e:
            last = e
            time.sleep(2 + attempt * 3)
    raise RuntimeError(f"KIND request failed: {last}")


def fetch_treasury(year: int, market: str) -> list[dict]:
    html = _kind_post("/corpgeneral/treasurystk.do", {
        "method": "searchDeclOfTreasuryStkAcqDisp", "pageIndex": 1, "currentPageSize": 3000,
        "orderMode": 0, "orderStat": "D", "marketType": "stock" if market == "kospi" else "kosdaq",
        "trstkGubun": "all", "acqDispGubun": 1, "fromDate": f"{year}-01-01", "toDate": f"{year}-12-31",
        "searchGubun": "decl",
    })
    return [e for e in parse_treasury(html) if e["date"].startswith(str(year))]


def fetch_dividend_info(year: int, market: str) -> list[dict]:
    html = _kind_post("/disclosureinfo/dividendinfo.do", {
        "method": "searchDividendInfoSub", "forward": "dividendinfo_sub", "currentPageSize": 3000,
        "pageIndex": 1, "orderMode": 0, "orderStat": "A", "marketType": 1 if market == "kospi" else 2,
        "settlementMonth": "", "selYear": year, "selYearCnt": 1, "searchCorpName": "", "searchCorpNameTmp": "",
    })
    return [r for r in parse_dividend_info(html) if r["year"] == year]


def fetch_universe() -> list[dict]:
    out: list[dict] = []
    preferred: dict[str, tuple[float, float]] = {}  # first five characters of the code -> (market cap, number) of preferred shares
    for market, label in (("kospi", "KOSPI"), ("kosdaq", "KOSDAQ")):
        pages = TOP_LIMITS[market] // 100 + 2  # ETFs/preferreds are skipped, so read a bit further
        small = False  # past the companies we follow: only their preferred shares are of interest, down to the last page
        for page in range(1, (60 if market == "kospi" else pages) + 1):
            _pace("naver")
            r = _http().get(f"{NAVER_API}/{label}", params={"page": page, "pageSize": 100}, timeout=20)
            r.raise_for_status()
            stocks = r.json().get("stocks") or []
            smallest = None
            for s in stocks:
                cap = _num(s.get("marketValue")) * 1e8  # 억원
                smallest = cap
                code = str(s.get("itemCode") or "")
                name = str(s.get("stockName") or "")
                if s.get("stockEndType") != "stock" or not re.fullmatch(r"\d[0-9A-Z]{5}", code) or is_excluded_name(name):
                    continue
                if code[-1] != "0":
                    worth, count = preferred.get(code[:5], (0.0, 0.0))
                    price = _num(s.get("closePrice"))
                    preferred[code[:5]] = (worth + cap, count + (cap / price if price else 0.0))
                    continue
                if not small:
                    out.append({"code": code, "name": name, "market": market,
                                "price": _num(s.get("closePrice")), "market_cap": cap})
            small = small or page >= pages or (smallest is not None and smallest < MIN_MARKET_CAP)
            if not stocks or small and market != "kospi":  # hardly any preferred shares on KOSDAQ
                break
    return [u | dict(zip(("pref_cap", "pref_shares"), preferred.get(u["code"][:5], (0.0, 0.0)))) for u in out]


def fetch_payment_counts(codes: dict[str, str]) -> dict[str, dict[int, int]]:
    """{code: {year: number of months with a dividend}} from one batched Yahoo download."""
    import yfinance as yf

    tickers = {f"{c}.{'KS' if m == 'kospi' else 'KQ'}": c for c, m in codes.items()}
    out: dict[str, dict[int, int]] = {}
    names = list(tickers)
    for i in range(0, len(names), 200):
        chunk = names[i:i + 200]
        df = yf.download(chunk, period="max", interval="1mo", actions=True, progress=False,
                         auto_adjust=False, threads=True, group_by="column")
        if df is None or df.empty or "Dividends" not in df.columns.get_level_values(0):
            continue
        divs = df["Dividends"]
        for t in chunk:
            if t not in divs:
                continue
            s = divs[t]
            s = s[s > 0]
            counts = s.groupby(s.index.year).size()
            out[tickers[t]] = {int(y): int(n) for y, n in counts.items()}
    return out


# ----------------------------------------------------------------------------- cache & sync

def _ttl(year: int | None) -> float:
    """Seconds a cached dataset stays fresh. Settled past years are kept much longer."""
    if year is None:
        return 12 * 3600
    this_year = date.today().year
    if year >= this_year:
        return 12 * 3600
    if year == this_year - 1:
        return 3 * 86400  # dividend info for last year keeps arriving until spring
    return 60 * 86400


def _cached(key: str, year: int | None) -> object | None:
    raw = db.kv_get(f"krr:{key}")
    if not raw:
        return None
    try:
        box = json.loads(raw)
    except ValueError:
        return None
    if box.get("v") != _CACHE_VERSION or time.time() - box.get("t", 0) > _ttl(year):
        return None
    if key == "universe" and any("pref_shares" not in u for u in box["data"][:1]):
        return None  # written before preferred shares were counted: still usable, but fetch it again
    return box["data"]


def _store(key: str, data: object) -> None:
    db.kv_set(f"krr:{key}", json.dumps({"v": _CACHE_VERSION, "t": time.time(), "data": data}, ensure_ascii=False))


def stored_at(key: str) -> float | None:
    """When the stored copy was fetched."""
    raw = db.kv_get(f"krr:{key}")
    return json.loads(raw).get("t") if raw else None


def quote(code: str) -> tuple[float, float] | None:
    """(price, number of common shares) from the stored list, None if that is older than a week."""
    at = stored_at("universe")
    if not at or time.time() - at > 7 * 86400:
        return None
    u = next((u for u in _stale("universe") or [] if u["code"] == code), None)
    return (u["price"], u["market_cap"] / u["price"]) if u and u["price"] and u["market_cap"] else None


def _stale(key: str) -> object | None:
    """Cached data regardless of age (fallback when a refresh fails)."""
    raw = db.kv_get(f"krr:{key}")
    if not raw:
        return None
    try:
        box = json.loads(raw)
    except ValueError:
        return None
    return box.get("data") if box.get("v") == _CACHE_VERSION else None


def _jobs(start: int, end: int, markets: list[str]) -> list[tuple[str, int | None, Callable[[], object]]]:
    jobs: list[tuple[str, int | None, Callable[[], object]]] = [("universe", None, fetch_universe)]
    for y in range(start, end + 1):
        for m in markets:
            jobs.append((f"tr:{m}:{y}", y, lambda y=y, m=m: fetch_treasury(y, m)))
            jobs.append((f"div:{m}:{y}", y, lambda y=y, m=m: fetch_dividend_info(y, m)))
    return jobs


class _Sync:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.done = 0
        self.total = 0
        self.step = ""
        self.error: str | None = None
        self.failed: dict[str, float] = {}  # dataset -> when it last failed

    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self, missing: list[tuple[str, int | None, Callable[[], object]]], need_counts: bool) -> None:
        with self.lock:
            if self.running():
                return
            # a source that has just failed is left alone for a while, however often a page asks
            missing = [j for j in missing if time.time() - self.failed.get(j[0], 0.0) > RETRY_AFTER]
            if not missing and not need_counts:
                return
            self.done, self.total, self.error = 0, len(missing) + (1 if need_counts else 0), None
            self.thread = threading.Thread(target=self._run, args=(missing, need_counts), daemon=True)
            self.thread.start()

    def _run(self, missing, need_counts: bool) -> None:
        try:
            for key, _year, fn in missing:
                self.step = key
                try:
                    data = fn()
                    if not data and _stale(key):
                        raise ValueError("empty answer")  # a notice page instead of the table
                    _store(key, data)
                    self.failed.pop(key, None)
                except Exception as e:  # keep going; a failed year falls back to stale data or stays empty
                    log.warning("kr-returns: %s failed: %s", key, e)
                    self.failed[key] = time.time()
                    self.error = f"{key}: {e}"
                self.done += 1
            if need_counts:
                self.step = "payments"
                universe = _cached("universe", None) or _stale("universe") or []
                try:
                    _store("payments", fetch_payment_counts({u["code"]: u["market"] for u in universe}))
                except Exception as e:
                    log.warning("kr-returns: payment counts failed: %s", e)
                    _store("payments", _stale("payments") or {})
                self.done += 1
        finally:
            self.step = ""


_sync = _Sync()


def status(start: int, end: int, markets: list[str]) -> dict:
    """Start a background sync if anything is missing; report progress."""
    missing = [j for j in _jobs(start, end, markets) if _cached(j[0], j[1]) is None]
    need_counts = _cached("payments", None) is None
    if missing or need_counts:
        # stale data is good enough to answer with while a refresh runs
        usable = all(_stale(k) is not None for k, _, _ in missing) and _stale("payments") is not None
        _sync.start(missing, need_counts)
        if not usable:
            return {"ready": False, "done": _sync.done, "total": max(_sync.total, 1), "step": _sync.step,
                    "error": _sync.error}
    return {"ready": True, "refreshing": _sync.running()}


def settle_years(rows: list[dict], today: date, dps: dict[str, dict[int, float | None]] | None = None,
                 confirmed: set[str] | None = None) -> tuple[list[dict], set[str]]:
    """Move dividends listed a year late to the business year they belong to. Pure function.

    KIND lists companies that fix the dividend after the books close under the year of the record
    date. That is certain while the listed period has not ended yet, or when the yearly results
    (``dps``: {company: {year: per share}}) show the amount for the year before and another one for
    the listed year. A certain case is returned in the second value, to be passed in again later as
    ``confirmed``, when the first sign is gone."""
    confirmed = set(confirmed or ())
    have = {(r["kcode"], r["year"]) for r in rows}
    out = []
    for r in sorted(rows, key=lambda r: r["year"]):  # a moved row makes room for the one after it
        k, y = r["kcode"], r["year"]
        mark = f"{k}:{y}:{r['dps']:g}"
        if (k, y - 1) not in have:
            known = (dps or {}).get(k, {})
            if (y, int(r["month"] or 12)) >= (today.year, today.month) or (
                    r["dps"] and known.get(y - 1) == r["dps"] and known.get(y) not in (None, r["dps"])):
                confirmed.add(mark)
            if mark in confirmed:
                have.discard((k, y))
                have.add((k, y - 1))
                r = r | {"year": y - 1}
        out.append(r)
    return out, confirmed


def _settled(rows: list[dict]) -> list[dict]:
    from . import kr_finance  # it builds on this module

    known = {c[:5]: {r["year"]: r.get("dps") for r in b["years"]} for c, b in kr_finance.cached(None).items()}
    before = set(json.loads(db.kv_get("krr:late") or "[]"))
    rows, after = settle_years(rows, date.today(), known, before)
    if after != before:
        db.kv_set("krr:late", json.dumps(sorted(after)))
    return rows


def load(start: int, end: int, markets: list[str]) -> dict:
    def get(key: str, year: int | None):
        v = _cached(key, year)
        return v if v is not None else (_stale(key) or [])

    universe = get("universe", None)
    treasury = [e for y in range(start, end + 1) for m in markets for e in get(f"tr:{m}:{y}", y)]
    # one year more on either side, for ``settle_years``; those only as far as they are stored
    dividends = [r for y in range(start - 1, end + 2) for m in markets for r in get(f"div:{m}:{y}", y)]
    dividends = [r for r in _settled(dividends) if start <= r["year"] <= end]
    payments = _cached("payments", None) or _stale("payments") or {}
    return {"universe": universe, "treasury": treasury, "dividends": dividends, "payments": payments}


# ----------------------------------------------------------------------------- scoring

def select_universe(universe: list[dict], markets: list[str]) -> list[dict]:
    out = []
    for m in markets:
        cands = [u for u in universe if u["market"] == m and u["market_cap"] > MIN_MARKET_CAP
                 and not is_excluded_name(u["name"])]
        cands.sort(key=lambda u: -u["market_cap"])
        out.extend(cands[:TOP_LIMITS.get(m, 0)])
    return out


def score_company(yearly: list[dict], market_cap: float, metric_end: int,
                  payout_rows: list[tuple[float, float]], payments: dict[int, int]) -> dict:
    """BaeDangKing's shareholder-return score for one company.

    ``yearly``: [{year, buyback, dividend}], ``payout_rows``: [(total dividend, payout %)].
    """
    metric = [r for r in yearly if r["year"] <= metric_end]
    n = max(1, len(metric))
    m_buy = sum(r["buyback"] for r in metric)
    m_div = sum(r["dividend"] for r in metric)
    m_total = m_buy + m_div
    returns = [r["buyback"] + r["dividend"] for r in metric]

    avg_tsy = sum(x / market_cap for x in returns) / n if market_cap > 0 else 0.0
    div_years = sum(1 for r in metric if r["dividend"] > 0)
    buy_years = sum(1 for r in metric if r["buyback"] > 0)
    persistence = (div_years / n) * 0.4 + (buy_years / n) * 0.6

    quarterly_years = sum(1 for r in metric if payments.get(r["year"], 0) >= 4)
    quarterly_bonus = 1 + (quarterly_years / n) * 0.1

    first = returns[0] if returns else 0.0
    last = returns[-1] if returns else 0.0
    raw_cagr = ((last + 1) / (first + 1)) ** (1 / n) - 1
    cagr_score = max(0.2, min(max(0.0, raw_cagr) / 0.1, 1.5))

    incomes = [t * 100 / p for t, p in payout_rows if p and p > 0 and t > 0]
    if m_total > 0 and incomes:
        health = min((sum(incomes) / len(incomes)) * n / m_total, 1.2)
    else:
        health = 1.0

    buyback_share = m_buy / m_total if m_total > 0 else 0.0
    buyback_mult = 0.5 + buyback_share
    base = (max(0.0, avg_tsy) ** 0.4 * max(0.0, persistence) ** 0.3
            * max(0.0, cagr_score) ** 0.2 * max(0.0, health) ** 0.1)
    return {
        "score": base * buyback_mult * quarterly_bonus,
        "avg_tsy": avg_tsy,
        "persistence": persistence,
        "dividend_years": div_years,
        "buyback_years": buy_years,
        "metric_years": n,
        "cagr": raw_cagr,
        "cagr_score": cagr_score,
        "health": health,
        "buyback_share": buyback_share,
        "buyback_multiplier": buyback_mult,
        "quarterly_years": quarterly_years,
        "quarterly_bonus": quarterly_bonus,
    }


def rank(data: dict, start: int, end: int, markets: list[str], today: date | None = None) -> dict:
    today = today or date.today()
    metric_end = today.year - 1 if end >= today.year else end
    chosen = select_universe(data["universe"], markets)
    by5 = {u["code"][:5]: u for u in chosen}

    tr: dict[str, list[dict]] = {}
    for e in data["treasury"]:
        if e["kcode"] in by5 and start <= int(e["date"][:4]) <= end:
            tr.setdefault(e["kcode"], []).append(e)
    dv: dict[str, list[dict]] = {}
    for r in data["dividends"]:
        if r["kcode"] in by5 and start <= r["year"] <= end:
            dv.setdefault(r["kcode"], []).append(r)

    companies = []
    for k5, u in by5.items():
        events = tr.get(k5, [])
        divs = dv.get(k5, [])
        yearly = []
        for y in range(start, end + 1):
            b = sum(e["amount"] for e in events if e["date"].startswith(str(y)))
            d = sum(r["total"] for r in divs if r["year"] == y)
            yearly.append({"year": y, "buyback": b, "dividend": d, "total": b + d})
        buyback = sum(e["amount"] for e in events)
        dividend = sum(r["total"] for r in divs)
        if buyback + dividend <= 0:
            continue
        payments = {int(y): n for y, n in (data["payments"].get(u["code"]) or {}).items()}
        s = score_company(yearly, u["market_cap"], metric_end, [(r["total"], r["payout"]) for r in divs], payments)
        companies.append({
            "code": u["code"],
            "symbol": f"{u['code']}.{'KS' if u['market'] == 'kospi' else 'KQ'}",
            "name": u["name"],
            "market": u["market"],
            "price": u["price"],
            "market_cap": u["market_cap"],
            "total": buyback + dividend,
            "buyback": buyback,
            "dividend": dividend,
            "buyback_count": len(events),
            "direct_count": sum(1 for e in events if e["method"] == "직접"),
            "trust_count": sum(1 for e in events if e["method"] == "신탁"),
            "largest_buyback": max((e["amount"] for e in events), default=0),
            "yearly": yearly,
            **s,
        })
    companies.sort(key=lambda c: -c["score"])
    for i, c in enumerate(companies):
        c["rank"] = i + 1
    return {
        "start": start,
        "end": end,
        "metric_end": metric_end,
        "markets": markets,
        "universe": len(chosen),
        "totals": {
            "companies": len(companies),
            "buyback": sum(c["buyback"] for c in companies),
            "dividend": sum(c["dividend"] for c in companies),
            "total": sum(c["total"] for c in companies),
        },
        "companies": companies,
    }


def company_events(data: dict, code: str) -> dict:
    k5 = code[:5]
    treasury = sorted((e for e in data["treasury"] if e["kcode"] == k5), key=lambda e: e["date"], reverse=True)
    dividends = sorted((r for r in data["dividends"] if r["kcode"] == k5), key=lambda r: r["year"], reverse=True)
    return {"treasury": treasury, "dividends": dividends}


def listed_within(day: str | None, start: int, yearly: list[dict], payments: dict) -> str | None:
    """``day`` if the company was first listed after the year ``start``: its earlier years count as years
    without returns. KIND dates a move between markets like a listing; one that bought shares or paid
    before that day only moved. The dividend for the year before may still go to the new shareholders. Pure
    function."""
    if not day or int(day[:4]) <= start:
        return None
    year = int(day[:4])
    before = any(r["buyback"] > 0 and r["year"] < year or r["dividend"] > 0 and r["year"] < year - 1 for r in yearly)
    return None if before or any(n and int(y) < year for y, n in payments.items()) else day


def rank_with_change(data: dict, start: int, end: int, markets: list[str], today: date | None = None) -> dict:
    """``rank`` plus each company's rank one year earlier (same window shifted back a year,
    as it would have looked then; market caps are today's for both)."""
    today = today or date.today()
    out = rank(data, start, end, markets, today)
    if start - 1 >= FIRST_YEAR:
        prev = rank(data, start - 1, end - 1, markets, date(today.year - 1, today.month, min(today.day, 28)))
        before = {c["code"]: c["rank"] for c in prev["companies"]}
        out["prev_window"] = {"start": start - 1, "end": end - 1, "metric_end": prev["metric_end"]}
    else:
        before = {}
        out["prev_window"] = None
    for c in out["companies"]:
        c["prev_rank"] = before.get(c["code"])
    return out


def rank_history(data: dict, code: str, start: int, end: int, markets: list[str], shifts: int = 5,
                 today: date | None = None) -> list[dict]:
    """The company's rank in the same-length window shifted back 0..shifts-1 years, oldest first.
    Each window is ranked as it would have looked then (scores end the year before "then");
    market caps are today's throughout."""
    today = today or date.today()
    out = []
    for k in range(shifts - 1, -1, -1):
        s, e = start - k, end - k
        if s < FIRST_YEAR:
            continue
        r = rank(data, s, e, markets, date(today.year - k, today.month, min(today.day, 28)))
        me = next((c for c in r["companies"] if c["code"] == code), None)
        out.append({
            "start": s, "end": e, "metric_end": r["metric_end"], "count": len(r["companies"]),
            "rank": me["rank"] if me else None, "score": me["score"] if me else None,
        })
    return out
