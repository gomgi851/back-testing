"""Shares Korean listed companies hold of themselves, less what they have decided to cancel.

Since 2026-03-06 the commercial code wants a company to cancel its own shares unless its shareholders
allow it to keep them. Source: the company page of WiseReport (one request per company), which shows the
four largest holders with 5% or more, and the company itself however little it holds. When four others fill
the table, only an upper limit is known.

The page also gives the number of shares issued. A cancellation shows there first, so it tells which of the
decisions (``kr_cancel``) are still to come; the planned day alone does not.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import date, timedelta

import lxml.html

from .. import db
from . import groups, kr_cancel, kr_returns, kr_valueup, refresh

log = logging.getLogger(__name__)

URL = groups.WISE_URL.rsplit("/", 1)[0] + "/c1010001.aspx"
KEY = "tsy:"
TTL = 3 * 86400
PAUSE = 0.2  # seconds between requests
ROWS = 4  # of the table
OWNED = "기취득 자기주식"  # way of acquisition in a filing about shares already held; others are yet to be bought
SETTLING = 30  # days after a cancellation in which the holding may still be the old one


def _count(text: str) -> float:
    if not re.fullmatch(r"(\d+|\d{1,3}(,\d{3})+)(\.\d+)?", text):
        raise ValueError(f"not a number: {text!r}")  # must not pass for "holds none"
    return float(text.replace(",", ""))


def parse(page: str) -> dict:
    """{"shares": held by the company, None if not shown, "under": then the upper limit as a fraction,
    "issued": common shares}."""
    doc = lxml.html.fromstring(page)
    text = re.sub(r"\s+", " ", doc.text_content())
    issued = re.search(r"발행주식수\s*/\s*유동비율\s*([\d,]+)\s*주", text)
    rows = [[re.sub(r"\s+", " ", td.text_content()).strip() for td in tr.xpath("./td")]
            for tr in doc.xpath("//table[@id='cTB13']//tr")]
    rows = [r for r in rows if len(r) == 3]
    if not issued or not _count(issued[1]) or not rows or not any(r[0] for r in rows):
        raise ValueError("not the usual page")
    out: dict = {"shares": 0.0, "under": None, "issued": _count(issued[1])}
    own = next((r for r in rows if r[0] == "자사주"), None)
    if own:
        out["shares"] = _count(own[1])
    elif len(rows) >= ROWS and all(r[0] for r in rows):
        out |= {"shares": None, "under": _count(rows[-1][2]) / 100}
    return out


HISTORY = "tsyh:"  # company -> [[day, shares held, shares issued], ...], a row whenever either has changed


def _keep(code: str, now: dict) -> None:
    """The source shows only today's holding, so what it was before must be kept from now on."""
    if now["shares"] is None:
        return
    rows = json.loads(db.kv_get(HISTORY + code) or "[]")
    if not rows or rows[-1][1:] != [now["shares"], now["issued"]]:
        rows.append([time.strftime("%Y-%m-%d", time.localtime(now["t"])), now["shares"], now["issued"]])
        db.kv_set(HISTORY + code, json.dumps(rows))


def _fetch(code: str) -> None:
    with groups._wise:
        r = groups._http().get(URL, params={"cmp_cd": code}, timeout=20)
        time.sleep(PAUSE)
    r.raise_for_status()
    r.encoding = "utf-8"
    now = {"t": time.time(), **parse(r.text)}
    try:
        _keep(code, now)
    except (ValueError, TypeError, LookupError) as e:  # an unreadable history is left alone; today's figure counts more
        log.warning("history of own shares of %s not kept: %s", code, e)
    db.kv_set(KEY + code, json.dumps(now))


_tried: dict[str, float] = {}  # company whose page did not come -> when to ask again


def _collect(codes: list[str]) -> None:
    failed: list[str] = []  # in a row
    for c in codes:
        try:
            _fetch(c)
            failed = []
        except Exception as e:  # noqa: BLE001 - one company must not stop the rest
            failed.append(c)
            if len(failed) >= 5:  # the source is down or has a new layout: ``refresh`` tries again later
                for f in failed:
                    _tried.pop(f, None)
                raise
            _tried[c] = time.time() + (86400 if isinstance(e, ValueError) else 3600)
            log.warning("own shares of %s failed: %s", c, e)


def _stored() -> dict[str, dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT k, v FROM kv WHERE k >= 'tsy:' AND k < 'tsy;'").fetchall()
    return {k[len(KEY):]: json.loads(v) for k, v in rows}


def position(own: dict, events: list[dict], known: bool, today: date) -> dict:
    """{"ratio", "decided", "undecided", "planned", "checking"}: parts of the shares issued that the company
    holds, has decided to cancel but not cancelled yet, and the rest. ``checking``: the two do not fit together
    (yet), so neither part is known. ``known``: all its filings are read. Pure function."""
    issued, held = own["issued"], own["shares"]
    since = (today - timedelta(days=550)).isoformat()
    settling = (today - timedelta(days=SETTLING)).isoformat()
    decided, planned, checking = 0.0, None, not known
    gone: list[tuple[str, float, float]] = []  # (day, shares, shares issued before) of the cancellations seen there
    left: set[str] = set()  # days of those not seen there
    for e in sorted((e for e in events if e["shares"]), key=lambda e: (e["planned"] or e["day"], e["day"], e["shares"])):
        due = e["planned"] or e["day"]
        if due < since:
            continue
        mine = e["method"] == OWNED
        if not e["ratio"]:
            checking |= mine
            continue
        before = e["shares"] / e["ratio"]  # shares issued when it was decided
        # what went since then, without that of others: one fall must not stand for two cancellations. The
        # number in a filing tells whether another one was still to come; its day may be earlier all the same
        fall = before - issued - sum(n for day, n, base in gone if before > base - n / 2
                                     and (day >= e["day"] or abs(before - base) < base * 1e-4))
        if fall > e["shares"] / 2:
            gone.append((due, e["shares"], before))
            checking |= mine and due >= settling  # perhaps not gone from the holding yet
            continue
        left.add(due)
        if mine:
            decided += e["shares"]
            planned = min(filter(None, (planned, e["planned"])), default=None)
            # long past its day: new shares may hide it. Many new ones: a split, nothing can be compared
            checking |= due < settling or issued > before * 1.05
    checking |= any(day in left for day, _, _ in gone)  # of two on one day, which one went is a guess
    # far fewer shares than the cancellations explain: shares were merged
    counts = [(e["day"], e["shares"] / e["ratio"]) for e in events if e["shares"] and e["ratio"] and (e["planned"] or e["day"]) >= since]
    checking |= any(b - issued - sum(n for day, n, _ in gone if day >= d) > b * 0.3 for d, b in counts)
    limit = held if held is not None else own["under"] * issued
    checking |= decided > limit * 1.002
    rest = None if held is None or checking else max(held - decided, 0.0) / issued
    return {"ratio": None if held is None else held / issued, "decided": None if checking else decided / issued,
            "undecided": rest, "planned": None if checking else planned, "checking": checking}


_memo: tuple[float, dict] | None = None
_lock = threading.Lock()


def overview() -> dict:
    """Every company of the shareholder-return universe that holds shares of itself, or may."""
    global _memo
    with _lock:
        if _memo and time.time() < _memo[0]:
            return _memo[1]
        out, settled = _overview()
        if out["status"] == "ready":
            _memo = (time.time() + (300 if settled else 15), out)
        return out


def _overview() -> tuple[dict, bool]:
    cancelled = kr_cancel.overview()
    if cancelled["status"] != "ready":
        return {"status": "loading", "done": 0, "total": 0, "error": cancelled["error"]}, False
    universe = kr_returns.select_universe(kr_returns._cached("universe", None) or kr_returns._stale("universe") or [], kr_cancel.MARKETS)
    stored, now = _stored(), time.time()
    due = [u["code"] for u in universe if now - stored.get(u["code"], {}).get("t", 0) > TTL and now > _tried.get(u["code"], 0)]
    if due:  # those never read first
        refresh.background("own shares", lambda: _collect(sorted(due, key=lambda c: stored.get(c, {}).get("t", 0))))
    failing = refresh.failing("own shares")
    have = [u for u in universe if u["code"] in stored]
    if not have or len(have) < len(universe) * 0.9:  # a part of the list would pass for the whole
        return {"status": "loading", "done": len(have), "total": len(universe), "error": "source" if failing or universe and not due else None}, False
    decisions = {c["code"]: c for c in cancelled["companies"]}
    plans = kr_valueup.overview()
    if plans["status"] != "ready":
        plans = {"companies": [], "refreshing": not plans["error"], "left": 1, "none": None}
    unread = {c["code"] for c in plans["companies"] if c["pending"]}
    promised = {c["code"]: c["cancel"]["quote"] for c in plans["companies"] if c["cancel"]}
    companies = []
    for u in have:
        own, filed = stored[u["code"]], decisions.get(u["code"])
        if own["shares"] == 0:
            continue
        p = position(own, (filed or {}).get("events", []), bool(cancelled["complete"]) and not (filed or {}).get("pending"), date.today())
        companies.append({"code": u["code"], "symbol": kr_cancel._symbol(u), "name": u["name"], "market": u["market"],
                          "market_cap": u["market_cap"], "shares": own["shares"], "under": own["under"], **p,
                          "value": None if p["undecided"] is None else p["undecided"] * own["issued"] * u["price"],
                          "promise": promised.get(u["code"]),
                          "promise_known": u["code"] in promised or plans["none"] is not None and u["code"] not in unread})
    busy = bool(due) and not failing or cancelled["refreshing"] or plans["refreshing"]
    return {"status": "ready", "refreshing": busy, "none": len(have) - len(companies),
            "read_at": min(stored[u["code"]]["t"] for u in have), "companies": companies, "read": [u["code"] for u in have]}, not (busy or due or cancelled["left"] or plans["left"])


def beside(screen: dict) -> dict:
    """The table of ``kr_screen`` with what each company holds of itself: "own" is the part without a decision
    to cancel it, 0 when it holds none, None when unknown."""
    if screen["status"] != "ready":
        return screen
    try:
        out = overview()
    except Exception as e:  # noqa: BLE001 - the table must not depend on this one column
        log.warning("own shares beside the screen failed: %s", e)
        out = {"status": "loading", "error": "source"}
    ready = out["status"] == "ready"
    held = {c["code"]: c for c in out["companies"]} if ready else {}
    read = set(out["read"]) if ready else set()

    def add(c: dict) -> dict:
        h = held.get(c["code"])
        if h:
            return c | {"own": h["undecided"], "own_ratio": h["ratio"], "own_under": h["under"], "own_checking": h["checking"]}
        none = 0.0 if c["code"] in read else None
        return c | {"own": none, "own_ratio": none, "own_under": None, "own_checking": False}

    waiting = out["refreshing"] if ready else not out["error"]
    return screen | {"refreshing": screen["refreshing"] or waiting, "companies": [add(c) for c in screen["companies"]]}


def company(code: str) -> dict:
    """One company; ``company`` is None when it holds no shares of itself or is not covered."""
    out = overview()
    if out["status"] != "ready":
        return out
    return {k: out[k] for k in ("status", "refreshing")} | {"company": next((c for c in out["companies"] if c["code"] == code), None)}
