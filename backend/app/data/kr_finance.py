"""Yearly results of Korean listed companies (ROE, debt ratio, EPS, BPS, dividend per share).

Source: Naver Finance's company pages (consolidated statements), two requests per company: the
yearly statements, of which only reported years are kept (the page mixes in the analysts'
estimate), and the per-share figures of the last four quarters. Both change once a quarter, so
they are cached for a week; the daily part of PER and PBR is the price, which comes from elsewhere.
"""

from __future__ import annotations

import json
import logging
import threading
import time

from .. import db
from . import refresh
from .kr_returns import _http

log = logging.getLogger(__name__)

URL = "https://m.stock.naver.com/api/stock/{code}/"
TTL = 7 * 86400
PAUSE = 0.25  # seconds between requests while collecting many companies
_VERSION = 2
# row title on the page -> our field. Amounts come in units of 100 million won.
ROWS = {
    "매출액": ("revenue", 1e8), "영업이익": ("operating_income", 1e8), "지배주주순이익": ("net_income", 1e8),
    "ROE": ("roe", 1), "부채비율": ("debt_ratio", 1), "EPS": ("eps", 1), "BPS": ("bps", 1), "주당배당금": ("dps", 1),
}


def _num(text: str | None) -> float | None:
    try:
        return float((text or "").replace(",", "").removesuffix("원"))
    except ValueError:
        return None


def parse(data: dict) -> list[dict]:
    """[{"year", "month", field: value or None, ...}] of the reported years, oldest first."""
    info = data.get("financeInfo") or {}
    out = []
    for col in info.get("trTitleList") or []:
        key = str(col.get("key") or "")
        if col.get("isConsensus") != "N" or len(key) != 6:
            continue
        row: dict = {"year": int(key[:4]), "month": int(key[4:])}
        for r in info.get("rowList") or []:
            if r.get("title") in ROWS:
                field, unit = ROWS[r["title"]]
                v = _num((r["columns"].get(key) or {}).get("value"))
                row[field] = None if v is None else v * unit
        out.append(row)
    return sorted(out, key=lambda r: (r["year"], r["month"]))


def parse_recent(data: dict) -> dict:
    """{"eps", "bps"} over the last four quarters; None where the page has no figure."""
    info = {i.get("code"): i.get("value") for i in data.get("totalInfos") or []}
    return {"eps": _num(info.get("eps")), "bps": _num(info.get("bps"))}


def _get(code: str, page: str) -> dict:
    r = _http().get(URL.format(code=code) + page, timeout=15)
    r.raise_for_status()
    return r.json()


def _fetch(code: str, shares: float | None = None) -> dict:
    data = {"years": parse(_get(code, "finance/annual")), "recent": parse_recent(_get(code, "integration"))}
    old = _box(code) or {}
    if (old.get("years") and not data["years"]) or ((old.get("recent") or {}).get("bps") and not data["recent"]["bps"]):
        raise ValueError(f"empty answer for {code}")  # keep the good copy
    # the page shows three years only; keep earlier ones, needed while the newest is not out everywhere
    new = {(r["year"], r["month"]) for r in data["years"]}
    data["years"] = [r for r in old.get("years") or [] if (r["year"], r["month"]) not in new][-3:] + data["years"]
    data["years"].sort(key=lambda r: (r["year"], r["month"]))
    db.kv_set(f"krf:{code}", json.dumps({"v": _VERSION, "t": time.time(), "shares": shares, **data}))
    return data


def _box(code: str) -> dict | None:
    raw = db.kv_get(f"krf:{code}")
    box = json.loads(raw) if raw else None
    return box if box and box.get("v") == _VERSION else None


def split_since(box: dict | None, shares: float | None) -> bool:
    """Whether the share count has jumped since the figures were stored (a split or a large issue),
    so that they no longer match today's price."""
    before = (box or {}).get("shares")
    return bool(before and shares and not 0.8 < shares / before < 1.25)


def cached(codes: list[str] | None) -> dict[str, dict]:
    """{code: {"t", "shares", "years", "recent"}}: whatever is stored for these companies (None: all), without any request. One query for all of them."""
    with db.connect() as conn:
        rows = conn.execute("SELECT k, v FROM kv WHERE k >= 'krf:' AND k < 'krf;'").fetchall()
    want = None if codes is None else set(codes)
    boxes = {k[4:]: json.loads(v) for k, v in rows if want is None or k[4:] in want}
    return {c: b for c, b in boxes.items() if b.get("v") == _VERSION}


class _Collector:
    """Fetches missing and old companies one after another in a single background thread."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.done = self.total = 0
        self.last = 0.0

    def start(self, codes: dict[str, float | None]) -> None:
        """``codes``: {code: shares outstanding}."""
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            if time.time() - self.last < refresh.RETRY_AFTER:
                return
            boxes = cached(list(codes))
            todo = {c: n for c, n in codes.items()
                    if time.time() - boxes.get(c, {}).get("t", 0) > TTL or split_since(boxes.get(c), n)}
            if not todo:
                return
            self.done, self.total = 0, len(todo)
            self.thread = threading.Thread(target=self._run, args=(todo,), name="kr-finance", daemon=True)
            self.thread.start()

    def _run(self, todo: dict[str, float | None]) -> None:
        failures = 0
        for c, shares in todo.items():
            try:
                _fetch(c, shares)
                failures = 0
            except Exception as e:  # noqa: BLE001 - one company must not stop the rest
                log.warning("finance of %s failed: %s", c, e)
                failures += 1
                if failures >= 10:  # the source is down or refusing: try again later
                    break
            self.done += 1
            time.sleep(PAUSE)
        self.last = time.time()

    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()


collector = _Collector()
