"""Share cancellations Korean listed companies have decided on (KIND "주식소각결정" filings).

A buyback only helps the remaining shareholders for good once the shares are cancelled. Each
filing says how many shares, their book value and the planned date. A decision is not yet a
cancellation, and nothing in the filing says when it was carried out.

The list of filings is read per year; the text of each one takes three more requests, so it is
collected in the background once and kept for good. A corrected filing replaces the earlier one.

Companies state the money on different bases (book value, market price, par value), so purchases
and cancellations are compared by number of shares, restated for later splits (Yahoo).
"""

from __future__ import annotations

import json
import logging
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from .. import db
from . import kind_filings, kr_returns, refresh
from .kr_returns import _http

log = logging.getLogger(__name__)

FIRST_YEAR = 2021
MARKETS = ["kospi", "kosdaq"]
# only the cancellation itself: options or purchases called off also change the number of shares
_WITHDRAWN = re.compile(r"(소각|이사회)\s*(결정|결의)?\s*(의|을|를)?\s*(철회|취소)")
_REDEEMED = re.compile(r"(상환전환우선주|전환상환우선주|상환우선주|상환주식|RCPS)[^.]{0,40}(상환|소각)(?!\s*대상이\s*아)")


def parse_list(page: str) -> list[dict]:
    """[{"code5", "id", "day", "fix": corrects an earlier one}], leaving out what a subsidiary decided and redeemed preferred shares."""
    out = []
    for row in page.split("<tr")[1:]:
        m = kind_filings.ROW.search(row)
        if m and "자회사" not in m[3] and "상환" not in m[3]:
            out.append({"code5": m[1], "id": m[2], "day": kind_filings.day_of(m[2]), "fix": "[정정]" in row})
    return out


def _is_form(title: str) -> bool:
    """Leaves out attachments, some of them added later."""
    return "소각" in title


def _num(text: str) -> float:
    text = text.replace(",", "").replace(" ", "")
    if text in ("", "-"):
        return 0.0
    if not re.fullmatch(r"\d+(\.\d+)?", text):
        raise ValueError(f"not a number: {text[:30]}")
    return float(text)


def _amount(text: str) -> float | None:
    """None when it cannot be read: shown as unknown, while the share counts still hold. Zero is a real
    answer, for shares the company was given."""
    try:
        return _num(text) if re.search(r"\d", text) else None
    except ValueError:
        return None


def parse_document(page: str) -> dict:
    """The figures of one filing. ``total``: common shares outstanding before the cancellation;
    ``reason``: why it was corrected; ``redeemed``: preferred shares paid back like a loan."""
    out: dict = {"common": 0.0, "preferred": 0.0, "total": 0.0, "amount": None, "method": "", "planned": None, "decided": None, "reason": "", "redeemed": False}
    rows = [c for c in kind_filings.cells(page) if len(c) >= 2]
    # a corrected filing opens with a table of what changed, under the same labels: skip to the form itself
    starts = [i for i, c in enumerate(rows) if len(c) == 3 and "소각할주식의종류" in c[0].replace(" ", "") and "보통" in c[1]]
    if not starts:
        raise ValueError("not the usual form")
    for cells in rows[:starts[-1]]:
        if "정정사유" in cells[0].replace(" ", ""):
            out["reason"] = cells[-1][:200]
    text = " ".join(cells[-1] for cells in rows[starts[-1]:])
    out["redeemed"] = bool(_REDEEMED.search(text))
    section = ""
    for cells in rows[starts[-1]:]:
        label, value = " ".join(cells[:-1]).replace(" ", ""), cells[-1]
        if re.match(r"\d+\.", label):
            section = label
        day = re.search(r"\d{4}-\d{2}-\d{2}", value)
        if "소각할주식의종류" in section:
            out["common" if "보통" in label else "preferred"] = _num(value)
        elif "발행주식총수" in section and "보통" in label:
            out["total"] = _num(value)
        elif "소각예정금액" in label:
            out["amount"] = _amount(value)
        elif "취득방법" in label:
            out["method"] = value
        elif "소각예정일" in label:
            out["planned"] = day and day[0]
        elif "이사회결의일" in label:
            out["decided"] = day and day[0]
    if not out["common"] and not out["preferred"] and not _WITHDRAWN.search(out["reason"]):
        raise ValueError("no share count in the filing")
    return out


def _fetch_list(year: int) -> list[dict]:
    return kind_filings.read_list("주식소각결정", year, parse_list)


def _fetch_filing(filing: dict) -> dict:
    versions, page = kind_filings.document(filing["id"], _is_form)
    try:
        return {"chain": versions[0], "last": versions[-1], **parse_document(page)}
    except ValueError as e:
        raise kind_filings.Unusual(versions) from e


_KIND = kind_filings.Kind("kcl:", "kcd:", 2, FIRST_YEAR, lambda y: _fetch_list(y), lambda f: _fetch_filing(f))


def _state(codes5: set[str], today: date) -> dict:
    return kind_filings.state(_KIND, codes5, today)


def collect(codes5: set[str]) -> None:
    kind_filings.collect(_KIND, codes5)


def latest(filings: list[dict]) -> list[dict]:
    """One entry per decision, as last corrected, newest first. Redeemed preferred shares return nothing to
    shareholders and withdrawn decisions change nothing: both are left out. Pure function."""
    chains: dict[str, dict] = {}
    for f in sorted((f for f in filings if f.get("chain")), key=lambda f: f["id"]):
        first = chains.get(f["chain"])
        chains[f["chain"]] = f | {"day": first["day"] if first else f["day"], "changed": f["day"] if first or f.get("fix") else None}
    out = []
    for f in chains.values():
        if f.get("unread") or _WITHDRAWN.search(f["reason"]):
            continue
        if not f["common"] and (not f["preferred"] or f["redeemed"] or "장외" in f["method"]):
            continue
        out.append({"code5": f["code5"], "day": f["day"], "shares": f["common"], "preferred": f["preferred"],
                    "ratio": f["common"] / f["total"] if f["total"] else None if f["common"] else 0.0,
                    "amount": f["amount"], "method": f["method"], "planned": f["planned"],
                    "corrected": f["changed"], "id": f["id"]})
    return sorted(out, key=lambda e: e["day"], reverse=True)


def events(codes5: set[str]) -> dict:
    """{"events", "unread": how many filings per company, "complete", "refreshing"}; collects what is
    missing behind the scenes."""
    state = _state(codes5, date.today())
    if state["years"] or state["todo"]:
        refresh.background("cancellations", lambda: collect(codes5))
    unread: dict[str, int] = {}
    for f in state["unread"]:
        unread[f["code5"]] = unread.get(f["code5"], 0) + 1
    return {"events": latest([f for f in state["known"].values() if f["code5"] in codes5]), "unread": unread,
            "complete": state["complete"],
            "refreshing": bool(state["years"] or state["todo"]) and not refresh.failing("cancellations")}


_SPLITS = "kcs:3"


def _fetch_splits(symbol: str) -> dict:
    """``splits``: [[day, new shares per old one]] of the last ten years, spin-offs included;
    ``closes``: split-adjusted month-end prices, only for companies with a split."""
    r = _http().get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}", timeout=20,
                    params={"range": "10y", "interval": "1mo", "events": "split"})
    r.raise_for_status()
    got = r.json()["chart"]["result"][0]

    def day(t: float) -> str:
        return str(datetime.fromtimestamp(t, timezone(timedelta(hours=9))).date())
    found = sorted([day(s["date"]), s["numerator"] / s["denominator"]]
                   for s in ((got.get("events") or {}).get("splits") or {}).values() if s["numerator"] > 0 and s["denominator"] > 0)
    prices = (got["indicators"]["quote"][0].get("close") or []) if found else []
    return {"splits": found, "closes": {day(t)[:7]: c for t, c in zip(got.get("timestamp") or [], prices) if c}}


def collect_splits(symbols: list[str]) -> None:
    """Each company once a day. What fails keeps its earlier copy and has to wait a day as well, unless
    the source as a whole is down."""
    def one(symbol: str) -> tuple[str, dict | None]:
        try:
            return symbol, _fetch_splits(symbol)
        except Exception as e:  # noqa: BLE001
            log.warning("splits of %s not read: %s", symbol, e)
            return symbol, None

    with ThreadPoolExecutor(4) as pool:
        got = dict(pool.map(one, symbols))
    data = json.loads(db.kv_get(_SPLITS) or "{}")
    down = sum(v is None for v in got.values()) > max(3, len(symbols) * 0.1)
    for s, new in got.items():
        old = data.get(s, {})
        if new and old.get("splits") and not new["splits"]:
            new = None  # a split does not go away: the answer was incomplete
        if new or not down:
            data[s] = old | (new or {}) | {"t": time.time()}
    db.kv_set(_SPLITS, json.dumps(data))
    if down:
        raise RuntimeError("splits: the source does not answer as usual")


def splits(symbols: list[str]) -> tuple[dict[str, dict], bool]:
    """What is stored per symbol, and whether more is on its way: collected behind the scenes."""
    data = json.loads(db.kv_get(_SPLITS) or "{}")
    due = [s for s in symbols if time.time() - data.get(s, {}).get("t", 0) > 86400]
    if due:
        refresh.background("splits", lambda: collect_splits(due))
    missing = any("splits" not in data.get(s, {}) for s in due)
    return {s: v for s, v in data.items() if "splits" in v}, missing and not refresh.failing("splits")


def _symbol(u: dict) -> str:
    return f"{u['code']}.{'KS' if u['market'] == 'kospi' else 'KQ'}"


def _today(shares: float, day: str, events: list[list]) -> float:
    """``shares`` counted on ``day``, in today's units."""
    for at, factor in events:
        if at > day:
            shares *= factor
    return shares


def _bought_today(e: dict, split: dict) -> float:
    """Shares of one purchase in today's units. When a split falls into the purchase period, companies
    report the count in old or in new shares: take the unit whose price fits the market price."""
    events = split["splits"]
    start, _, end = (e.get("period") or "").partition(" ~ ")
    units = [e["date"]] + [at for at, _ in events if e["date"] < at <= end]
    counts = [_today(e["executed_shares"], u, events) for u in units]
    market = [c for month, c in split["closes"].items() if start[:7] <= month <= end[:7]]
    if len(units) == 1 or not market or not e["amount"] or not e["executed_shares"]:
        return counts[0]
    price = sum(market) / len(market)
    return min(counts, key=lambda n: abs(math.log(e["amount"] / n / price)))


def summarize(companies: list[dict], treasury: list[dict], decisions: list[dict], unread: dict[str, int] | None = None,
              complete: bool = True, split: dict[str, dict] | None = None) -> list[dict]:
    """Per company since ``FIRST_YEAR``: money spent on its own shares next to what it decided to cancel.
    Only companies with either. ``pending``: some of its filings are not read yet. ``share``: shares
    cancelled ÷ shares bought; None until the splits of the company are known. Pure function."""
    unread, split = unread or {}, split or {}
    bought: dict[str, float] = {}
    purchases: dict[str, list[dict]] = {}
    for e in treasury:
        bought[e["kcode"]] = bought.get(e["kcode"], 0.0) + e["amount"]
        purchases.setdefault(e["kcode"], []).append(e)
    decided: dict[str, list[dict]] = {}
    for e in decisions:
        decided.setdefault(e["code5"], []).append(e)
    out = []
    for u in companies:
        k = u["code"][:5]
        mine, spent = decided.get(k, []), bought.get(k, 0.0)
        if not mine and not spent and k not in unread:
            continue
        left: float | None = 1.0
        for e in mine:  # each ratio refers to the shares left at the time
            left = None if left is None or e["ratio"] is None else left * (1 - min(e["ratio"], 1.0))
        amounts = [e["amount"] for e in mine]
        amount = None if None in amounts else sum(amounts)
        share = None
        if (factors := split.get(_symbol(u))) is not None and spent:
            got = sum(_bought_today(e, factors) for e in purchases[k])
            gone = sum(_today(e["shares"] + e["preferred"], e["corrected"] or e["day"], factors["splits"]) for e in mine)
            share = gone / got if got else None
        out.append({"code": u["code"], "symbol": _symbol(u), "name": u["name"],
                    "market": u["market"], "market_cap": u["market_cap"], "bought": spent, "cancelled": amount,
                    "share": share,
                    "ratio": None if left is None else 1 - left,
                    "preferred_only": bool(mine) and not any(e["shares"] for e in mine),
                    "pending": not complete or k in unread,
                    "events": [{x: v for x, v in e.items() if x != "code5"} for e in mine]})
    return out


_memo: tuple[float, dict] | None = None  # (valid until, result)


def overview() -> dict:
    """Every company of the shareholder-return universe that bought back or cancelled shares."""
    global _memo
    if _memo and time.time() < _memo[0]:
        return _memo[1]
    out = _overview()
    if out["status"] == "ready":
        _memo = (time.time() + 20, out)
    return out


def _overview() -> dict:
    end = date.today().year
    st = kr_returns.status(FIRST_YEAR, end, MARKETS)
    if not st["ready"]:
        return {"status": "loading", "error": st["error"]}
    data = kr_returns.load(FIRST_YEAR, end, MARKETS)
    companies = kr_returns.select_universe(data["universe"], MARKETS)
    found = events({u["code"][:5] for u in companies})
    failing = refresh.failing("cancellations")
    if not found["complete"] and not found["events"]:
        return {"status": "loading", "error": "source" if failing else None}
    active = {e["kcode"] for e in data["treasury"]} | {e["code5"] for e in found["events"]}
    split, more = splits([_symbol(u) for u in companies if u["code"][:5] in active])
    return {"status": "ready", "refreshing": found["refreshing"] or more, "paused": failing, "left": sum(found["unread"].values()),
            "since": FIRST_YEAR, "complete": found["complete"],
            "companies": summarize(companies, data["treasury"], found["events"], found["unread"], found["complete"], split)}
