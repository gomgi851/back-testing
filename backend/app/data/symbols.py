"""Searchable list of Korean and US tickers (free public sources).

- KOSPI / KOSDAQ listed companies: KRX KIND corporate list download
- Korean ETFs: Naver Finance ETF list
- US stocks / ETFs: NASDAQ Trader symbol directory (covers NYSE, NASDAQ, ARCA ...)
- Market-cap ranking and Korean names of US stocks: Naver stock API (optional)
- Major indexes: built in

Symbols are stored in Yahoo Finance form (005930.KS, 035720.KQ, AAPL, BRK-B, ^GSPC).
"""

from __future__ import annotations

import io
import logging
import re
import threading
import time
from collections.abc import Iterator
from dataclasses import asdict, dataclass, replace

import pandas as pd
import requests

from .. import config, db

log = logging.getLogger(__name__)

KRW_PER_USD = 1400.0  # only used to put KR and US market caps on one scale for ranking
HTTP_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; backtest-app/1.0)"}


@dataclass(frozen=True)
class SymbolInfo:
    symbol: str  # Yahoo symbol
    code: str  # display code (005930, AAPL)
    name: str
    market: str  # KOSPI, KOSDAQ, NASDAQ, NYSE, ..., INDEX
    currency: str  # KRW / USD
    type: str  # STOCK, ETF, INDEX
    alias: str = ""  # Korean name of a US stock (애플)
    cap: float = 0.0  # market cap in USD (approx.), ranks search results

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("cap")
        return d


INDEXES = [
    SymbolInfo("^KS11", "KOSPI", "코스피 지수", "INDEX", "KRW", "INDEX"),
    SymbolInfo("^KQ11", "KOSDAQ", "코스닥 지수", "INDEX", "KRW", "INDEX"),
    SymbolInfo("^GSPC", "S&P500", "S&P 500 지수", "INDEX", "USD", "INDEX"),
    SymbolInfo("^SP500TR", "S&P500TR", "S&P 500 Total Return 지수", "INDEX", "USD", "INDEX"),
    SymbolInfo("^IXIC", "NASDAQ", "나스닥 종합 지수", "INDEX", "USD", "INDEX"),
    SymbolInfo("^DJI", "DOW", "다우존스 산업평균 지수", "INDEX", "USD", "INDEX"),
]

# Used when the online lists cannot be downloaded (offline start).
FALLBACK = [
    SymbolInfo("005930.KS", "005930", "삼성전자", "KOSPI", "KRW", "STOCK"),
    SymbolInfo("000660.KS", "000660", "SK하이닉스", "KOSPI", "KRW", "STOCK"),
    SymbolInfo("035420.KS", "035420", "NAVER", "KOSPI", "KRW", "STOCK"),
    SymbolInfo("069500.KS", "069500", "KODEX 200", "KOSPI", "KRW", "ETF"),
    SymbolInfo("AAPL", "AAPL", "Apple Inc.", "NASDAQ", "USD", "STOCK", "애플"),
    SymbolInfo("MSFT", "MSFT", "Microsoft Corporation", "NASDAQ", "USD", "STOCK", "마이크로소프트"),
    SymbolInfo("SPY", "SPY", "SPDR S&P 500 ETF Trust", "NYSE ARCA", "USD", "ETF"),
    SymbolInfo("QQQ", "QQQ", "Invesco QQQ Trust", "NASDAQ", "USD", "ETF"),
]

US_EXCHANGES = {"Q": "NASDAQ", "N": "NYSE", "A": "NYSE AMERICAN", "P": "NYSE ARCA", "Z": "CBOE BZX", "V": "IEX"}


# --------------------------------------------------------------------------- #
# Sources
# --------------------------------------------------------------------------- #

def _krx_tables() -> Iterator[tuple[str, str, pd.DataFrame]]:
    """(market, Yahoo suffix, KIND's list of its companies)"""
    for market_type, market, suffix in (("stockMkt", "KOSPI", ".KS"), ("kosdaqMkt", "KOSDAQ", ".KQ")):
        r = requests.get(
            "https://kind.krx.co.kr/corpgeneral/corpList.do",
            params={"method": "download", "marketType": market_type},
            headers=HTTP_HEADERS,
            timeout=30,
        )
        r.raise_for_status()
        r.encoding = "euc-kr"
        yield market, suffix, pd.read_html(io.StringIO(r.text), converters={"종목코드": str})[0]


def fetch_listing_dates() -> dict[str, str]:
    """{code: day it was listed}. A move between markets counts as a new listing."""
    out: dict[str, str] = {}
    for market, _, df in _krx_tables():
        found = {str(c).strip().zfill(6): str(d)[:10] for c, d in zip(df["종목코드"], df["상장일"])
                 if re.match(r"\d{4}-\d{2}-\d{2}", str(d))}
        if len(found) < {"KOSPI": 600, "KOSDAQ": 1300}[market]:  # 828 and 1,839 in 2026: a part would pass for the whole
            raise ValueError(f"only {len(found)} listing dates of {market}")
        out |= found
    return out


def fetch_krx_listed() -> list[SymbolInfo]:
    out: list[SymbolInfo] = []
    for market, suffix, df in _krx_tables():
        for name, code in zip(df["회사명"], df["종목코드"]):
            code = str(code).strip().zfill(6)
            out.append(SymbolInfo(code + suffix, code, str(name).strip(), market, "KRW", "STOCK"))
    return out


def fetch_kr_etfs() -> list[SymbolInfo]:
    r = requests.get("https://finance.naver.com/api/sise/etfItemList.nhn", headers=HTTP_HEADERS, timeout=30)
    r.raise_for_status()
    r.encoding = "euc-kr"
    items = r.json()["result"]["etfItemList"]
    return [
        SymbolInfo(
            i["itemcode"] + ".KS", i["itemcode"], i["itemname"].strip(), "KOSPI", "KRW", "ETF",
            cap=float(i.get("marketSum") or 0) * 1e8 / KRW_PER_USD,  # marketSum is in 억원
        )
        for i in items
    ]


def fetch_us_listed() -> list[SymbolInfo]:
    r = requests.get(
        "https://www.nasdaqtrader.com/dynamic/symdir/nasdaqtraded.txt", headers=HTTP_HEADERS, timeout=60
    )
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text), sep="|", dtype=str, keep_default_na=False)
    df = df[(df["Nasdaq Traded"] == "Y") & (df["Test Issue"] == "N")]
    out: list[SymbolInfo] = []
    for sym, name, exch, etf in zip(df["Symbol"], df["Security Name"], df["Listing Exchange"], df["ETF"]):
        if not sym or "$" in sym or "File Creation Time" in sym:
            continue
        ysym = sym.replace(".", "-")  # BRK.B -> BRK-B (Yahoo form)
        out.append(
            SymbolInfo(ysym, sym, name.strip(), US_EXCHANGES.get(exch, exch), "USD", "ETF" if etf == "Y" else "STOCK")
        )
    return out


def fetch_naver_ranks() -> dict[str, tuple[float, str]]:
    """Market cap (USD, approx.) and Korean name for the largest KR / US stocks."""
    out: dict[str, tuple[float, str]] = {}
    sources = [
        ("https://m.stock.naver.com/api/stocks/marketValue/KOSPI", 5, "KR"),
        ("https://m.stock.naver.com/api/stocks/marketValue/KOSDAQ", 3, "KR"),
        ("https://api.stock.naver.com/stock/exchange/NASDAQ/marketValue", 6, "US"),
        ("https://api.stock.naver.com/stock/exchange/NYSE/marketValue", 6, "US"),
        ("https://api.stock.naver.com/stock/exchange/AMEX/marketValue", 2, "US"),
    ]
    for url, pages, region in sources:
        for page in range(1, pages + 1):
            r = requests.get(url, params={"page": page, "pageSize": 100}, headers=HTTP_HEADERS, timeout=20)
            r.raise_for_status()
            for st in r.json().get("stocks", []):
                try:
                    cap = float(st.get("marketValueRaw") or 0)
                except ValueError:
                    cap = 0.0
                if region == "KR":
                    suffix = ".KQ" if st.get("sosok") == "1" else ".KS"
                    out[st["itemCode"] + suffix] = (cap / KRW_PER_USD, "")
                else:
                    sym = str(st.get("symbolCode", "")).strip().replace(" ", "-").replace(".", "-")
                    if sym:
                        out[sym] = (cap, str(st.get("stockName", "")).strip())
    return out


# --------------------------------------------------------------------------- #
# Index (in memory, persisted in SQLite)
# --------------------------------------------------------------------------- #

class SymbolIndex:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: list[SymbolInfo] = []
        self._by_symbol: dict[str, SymbolInfo] = {}
        self._search_keys: list[tuple[str, str, str, str]] = []
        self.loaded_from = "fallback"
        self._set(FALLBACK, "fallback")

    @staticmethod
    def _norm(s: str) -> str:
        return re.sub(r"\s+", "", s).lower()

    def _set(self, items: list[SymbolInfo], source: str) -> None:
        merged: dict[str, SymbolInfo] = {s.symbol: s for s in INDEXES}
        for s in items:
            merged.setdefault(s.symbol, s)  # first source wins (ETF list comes first)
        values = list(merged.values())
        keys = [(self._norm(s.code), self._norm(s.symbol), self._norm(s.name), self._norm(s.alias)) for s in values]
        with self._lock:
            self._items, self._by_symbol, self._search_keys = values, merged, keys
            self.loaded_from = source

    # -- persistence ------------------------------------------------------- #
    def load_cached(self) -> bool:
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT symbol, code, name, market, currency, type, alias, cap FROM symbols"
            ).fetchall()
        if not rows:
            return False
        self._set([SymbolInfo(*r) for r in rows], "cache")
        return True

    def refresh(self) -> None:
        items: list[SymbolInfo] = []
        failed = False
        for fn in (fetch_kr_etfs, fetch_krx_listed, fetch_us_listed):
            try:
                items.extend(fn())
            except Exception as e:  # keep going with partial data
                failed = True
                log.warning("symbol source failed: %s: %r", fn.__name__, e)
        if not items or (failed and self.loaded_from == "cache"):
            return  # never replace a complete cached list with a partial one
        try:  # optional: ranking + Korean names
            ranks = fetch_naver_ranks()
            items = [
                replace(s, cap=max(s.cap, ranks[s.symbol][0]), alias=ranks[s.symbol][1] or s.alias)
                if s.symbol in ranks
                else s
                for s in items
            ]
        except Exception as e:
            log.warning("ranking source failed: %r", e)
        with db.connect() as conn:
            conn.execute("DELETE FROM symbols")
            conn.executemany(
                "INSERT OR IGNORE INTO symbols (symbol, code, name, market, currency, type, alias, cap) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(s.symbol, s.code, s.name, s.market, s.currency, s.type, s.alias, s.cap) for s in items],
            )
        db.kv_set("symbols_refreshed_at", str(time.time()))
        self._set(items, "network")
        log.info("symbol list refreshed: %d symbols", len(self._items))

    def ensure_loaded(self) -> None:
        """Load from cache, then refresh from the network if the list is old."""
        try:
            has_cache = self.load_cached()
            if config.SKIP_SYMBOL_REFRESH:
                return
            ts = db.kv_get("symbols_refreshed_at")
            if not has_cache or not ts or time.time() - float(ts) > config.SYMBOL_TTL_HOURS * 3600:
                self.refresh()
        except Exception:
            log.exception("symbol list load failed")

    # -- queries ----------------------------------------------------------- #
    def get(self, symbol: str) -> SymbolInfo | None:
        return self._by_symbol.get(symbol)

    def resolve(self, raw: str) -> str:
        """Map user input (005930, aapl, brk.b) to a Yahoo symbol."""
        s = raw.strip().upper()
        if not s or s in self._by_symbol:
            return s
        if re.fullmatch(r"[0-9][0-9A-Z]{5}", s):  # Korean 6-char code
            for suffix in (".KS", ".KQ"):
                if s + suffix in self._by_symbol:
                    return s + suffix
            return s + ".KS"
        dashed = s.replace(".", "-")
        if dashed in self._by_symbol:
            return dashed
        return s

    def search(self, query: str, limit: int = 20) -> list[SymbolInfo]:
        q = self._norm(query)
        if not q:
            return []
        with self._lock:
            items, keys = self._items, self._search_keys
        scored: list[tuple[int, bool, float, int, SymbolInfo]] = []
        for info, (code, sym, name, alias) in zip(items, keys):
            if code == q or sym == q or alias == q:
                score = 0
            elif code.startswith(q) or sym.startswith(q):
                score = 1
            elif name.startswith(q) or (alias and alias.startswith(q)):
                score = 2
            elif q in name or (alias and q in alias):
                score = 3
            else:
                continue
            # Within a match class: the home listing before its ADR (their caps are in different
            # currencies), then larger market cap, then shorter names.
            adr = bool(info.alias) and info.alias.endswith(" ADR")
            scored.append((score, adr, -info.cap, len(info.name), info))
        scored.sort(key=lambda x: x[:4])
        return [s[4] for s in scored[:limit]]

    def __len__(self) -> int:
        return len(self._items)


symbol_index = SymbolIndex()
