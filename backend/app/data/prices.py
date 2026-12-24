"""Daily price history with corporate actions, downloaded from Yahoo Finance and cached.

Yahoo's ``Close`` column is adjusted for splits (and reverse splits / bonus issues)
but NOT for dividends. Dividends are reported per share in the same split-adjusted
units, on their ex-date. Together with the split events this is everything the
engine needs to compute price return and total return itself.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .. import config, db
from . import refresh

log = logging.getLogger(__name__)

# past the TTL a copy up to this old is served at once while a new one is fetched
SERVE_STALE_HOURS = 96  # a long weekend

FX_SYMBOL = "USDKRW=X"  # KRW per 1 USD

KRW_INDEXES = {"^KS11", "^KQ11", "^KS200"}


class DataNotFound(Exception):
    """No price history could be obtained for a symbol."""

    def __init__(self, symbol: str, reason: str = ""):
        super().__init__(symbol)
        self.symbol = symbol
        self.reason = reason


@dataclass
class PriceHistory:
    symbol: str
    # Index: tz-naive trading dates. Columns: close, dividend, split.
    df: pd.DataFrame
    fetched_at: float
    stale: bool = False  # True when a refresh failed and cached data was used
    notes: list[str] = field(default_factory=list)


def currency_of(symbol: str) -> str | None:
    """Trading currency for the markets we support (Korea, US)."""
    s = symbol.upper()
    if s.endswith(".KS") or s.endswith(".KQ") or s in KRW_INDEXES:
        return "KRW"
    if s == FX_SYMBOL:
        return "KRW"
    if "." in s or "=" in s:
        return None  # other exchanges are not supported yet
    return "USD"


# --------------------------------------------------------------------------- #
# Normalisation
# --------------------------------------------------------------------------- #

def normalize_yahoo(h: pd.DataFrame) -> pd.DataFrame:
    """Turn a yfinance ``history`` frame into close/dividend/split by trading date.

    - Index becomes the exchange-local calendar date (tz dropped).
    - Rows without a price (Yahoo sometimes emits dividend-only rows) are merged
      into the next trading day, so no dividend or split is lost.
    - Non-positive prices are treated as missing.
    """
    empty = pd.DataFrame(columns=["close", "dividend", "split"], index=pd.DatetimeIndex([], name="d"))
    if h is None or h.empty or "Close" not in h:
        return empty

    idx = pd.DatetimeIndex(h.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    idx = idx.normalize()

    df = pd.DataFrame(
        {
            "close": pd.to_numeric(h["Close"], errors="coerce").to_numpy(dtype=float),
            "dividend": pd.to_numeric(h["Dividends"], errors="coerce").to_numpy(dtype=float)
            if "Dividends" in h
            else 0.0,
            "split": pd.to_numeric(h["Stock Splits"], errors="coerce").to_numpy(dtype=float)
            if "Stock Splits" in h
            else 0.0,
        },
        index=idx,
    )
    df["dividend"] = df["dividend"].fillna(0.0).clip(lower=0.0)
    df["split"] = df["split"].fillna(0.0)
    df.loc[df["split"] <= 0, "split"] = 1.0
    df.loc[~(df["close"] > 0), "close"] = np.nan
    df = df.sort_index()

    # Same date twice: keep the last valid price, the largest action.
    df = df.groupby(level=0).agg(close=("close", "last"), dividend=("dividend", "max"), split=("split", "max"))

    # Fold price-less rows into the next priced row.
    valid = df["close"].notna().to_numpy()
    group = np.cumsum(valid[::-1])[::-1]  # rows sharing a group end at the same priced row
    df = df.assign(_g=group, _d=df.index)
    df = df[df["_g"] > 0]
    if df.empty:
        return empty
    out = df.groupby("_g", sort=False).agg(
        d=("_d", "last"), close=("close", "last"), dividend=("dividend", "sum"), split=("split", "prod")
    )
    out = out.set_index("d").sort_index()
    out.index.name = "d"
    return out[["close", "dividend", "split"]]


def clean_spikes(s: pd.Series, window: int = 5, threshold: float = 0.02) -> pd.Series:
    """Remove one-day bad prints (Yahoo FX data has spikes that revert the next day).

    A point further than ``threshold`` from its centered rolling median is replaced
    by that median. Genuine moves persist for several days, so the median follows them.
    """
    if len(s) < window:
        return s
    med = s.rolling(window, center=True, min_periods=1).median()
    bad = (s / med - 1.0).abs() > threshold
    return s.where(~bad, med)


# --------------------------------------------------------------------------- #
# Download + cache
# --------------------------------------------------------------------------- #

def _download(symbol: str) -> pd.DataFrame:
    import yfinance as yf  # imported lazily: heavy import, not needed by tests

    last_err: Exception | None = None
    for attempt in range(3):
        try:
            h = yf.Ticker(symbol).history(period="max", auto_adjust=False, actions=True)
            df = normalize_yahoo(h)
            if df.empty:
                raise DataNotFound(symbol, "empty history")
            return df
        except DataNotFound:
            raise
        except Exception as e:  # network / rate limit
            last_err = e
            time.sleep(1.5 * (attempt + 1))
    raise DataNotFound(symbol, f"download failed: {last_err!r}")


def _save(symbol: str, df: pd.DataFrame) -> None:
    rows = [
        (symbol, d.strftime("%Y-%m-%d"), float(r.close), float(r.dividend), float(r.split))
        for d, r in zip(df.index, df.itertuples(index=False))
    ]
    with db.connect() as conn:
        conn.execute("DELETE FROM prices WHERE symbol = ?", (symbol,))
        conn.executemany(
            "INSERT INTO prices (symbol, d, close, dividend, split) VALUES (?, ?, ?, ?, ?)", rows
        )
        conn.execute(
            "INSERT INTO price_meta (symbol, fetched_at, rows) VALUES (?, ?, ?) "
            "ON CONFLICT(symbol) DO UPDATE SET fetched_at = excluded.fetched_at, rows = excluded.rows",
            (symbol, time.time(), len(rows)),
        )


_frames: OrderedDict[str, tuple[float, pd.DataFrame]] = OrderedDict()  # last used tables, by fetch time
MAX_FRAMES = 80


def _load(symbol: str) -> tuple[pd.DataFrame, float] | None:
    with db.connect() as conn:
        meta = conn.execute("SELECT fetched_at, rows FROM price_meta WHERE symbol = ?", (symbol,)).fetchone()
        if not meta or meta[1] == 0:
            return None
        with _locks_guard:
            hit = _frames.get(symbol)
            if hit and hit[0] == meta[0]:
                _frames.move_to_end(symbol)
                return hit[1].copy(), float(meta[0])
        df = pd.read_sql_query(
            "SELECT d, close, dividend, split FROM prices WHERE symbol = ? ORDER BY d",
            conn,
            params=(symbol,),
        )
    df["d"] = pd.to_datetime(df["d"])
    df = df.set_index("d")
    with _locks_guard:
        _frames[symbol] = (meta[0], df)
        while len(_frames) > MAX_FRAMES:
            _frames.popitem(last=False)
    return df.copy(), float(meta[0])


_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock_for(symbol: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(symbol, threading.Lock())


def get_history(symbol: str, max_age_hours: float | None = None) -> PriceHistory:
    """Cached history for ``symbol``. Past the TTL the old copy is served while a new one is fetched.

    With ``max_age_hours`` the caller insists on that age and waits for the download.
    """
    ttl = config.PRICE_TTL_HOURS if max_age_hours is None else max_age_hours
    key = f"price:{symbol}"
    cached = _load(symbol)  # no lock: a download in progress must not hold up readers of the old copy
    if cached:
        refresh.touch("price", symbol)
        age = (time.time() - cached[1]) / 3600
        if age < ttl:
            return PriceHistory(symbol, cached[0], cached[1])
        if refresh.failing(key):  # no use in waiting for the source again
            return _outdated(symbol, cached)
        if max_age_hours is None and age < SERVE_STALE_HOURS:
            refresh.background(key, lambda: renew(symbol))
            return PriceHistory(symbol, cached[0], cached[1])
    h = _update(symbol, ttl)
    if cached:
        refresh.report(key, not h.stale)
    else:
        refresh.touch("price", symbol)  # only symbols that exist are kept fresh
    return h


def _outdated(symbol: str, cached: tuple[pd.DataFrame, float]) -> PriceHistory:
    return PriceHistory(symbol, cached[0], cached[1], stale=True,
                        notes=[f"{symbol}: 최신 데이터 갱신에 실패해 캐시된 데이터를 사용했습니다."])


def renew(symbol: str, margin_hours: float = 0) -> None:
    """Download again if the copy is within ``margin_hours`` of its TTL."""
    ttl = config.PRICE_TTL_HOURS - margin_hours
    with db.connect() as conn:
        meta = conn.execute("SELECT fetched_at FROM price_meta WHERE symbol = ?", (symbol,)).fetchone()
    if not meta or time.time() - meta[0] >= ttl * 3600:
        if _update(symbol, ttl).stale:
            raise DataNotFound(symbol, "refresh failed")


def _update(symbol: str, ttl: float) -> PriceHistory:
    with _lock_for(symbol):
        cached = _load(symbol)
        if cached and (time.time() - cached[1]) < ttl * 3600:  # another request was faster
            return PriceHistory(symbol, cached[0], cached[1])
        try:
            df = _download(symbol)
        except DataNotFound as e:
            if cached:
                log.warning("refresh failed for %s, using cache: %s", symbol, e.reason)
                return _outdated(symbol, cached)
            raise
        _save(symbol, df)
        return PriceHistory(symbol, df, time.time())


def versions(symbols: list[str]) -> tuple:
    """When each symbol was last fetched: changes exactly when a result computed from them would."""
    with db.connect() as conn:
        rows = dict(conn.execute(
            f"SELECT symbol, fetched_at FROM price_meta WHERE symbol IN ({','.join('?' * len(symbols))})", symbols))
    return tuple(rows.get(s) for s in symbols)


def get_many(symbols: list[str]) -> dict[str, PriceHistory]:
    """Fetch several symbols in parallel, for a backtest. Raises DataNotFound for the first failure.

    Waits for prices within the TTL, so that all symbols end on about the same day.
    """
    unique = list(dict.fromkeys(symbols))
    with ThreadPoolExecutor(max_workers=min(6, max(1, len(unique)))) as pool:
        results = list(pool.map(lambda s: get_history(s, config.PRICE_TTL_HOURS), unique))
    return dict(zip(unique, results))
