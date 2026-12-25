"""Deals about the largest shareholder's stake, from the filings on KIND: contracts to sell it, and
pledges large enough to change the largest shareholder if they were enforced.

Every filing tells the whole state (a pledge filing sums up all pledges), so only a company's last
one about each of the two is read.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from . import kind_filings, kr_owner
from .kr_owner import _num, clean

FIRST_YEAR = 2025  # pledges run for a year or more
OVERDUE = 90  # days past the planned closing after which a sale without news is no longer shown
SILENT = 365  # the same for a sale without a planned day, from the filing on


def topic(title: str) -> str | None:
    flat = re.sub(r"\s", "", title)
    if "최대주주변경을수반하는" not in flat:
        return None
    return "sale" if "양수도계약" in flat else "pledge" if "담보제공계약" in flat else None


def last_ones(rows: list[dict]) -> list[dict]:
    """The last filing of each company about each topic. Pure function."""
    out: dict[tuple[str, str], dict] = {}
    for r in sorted(rows, key=lambda r: r["id"]):
        if t := topic(r["title"]):
            out[r["code5"], t] = {"code5": r["code5"], "id": r["id"], "day": r["day"], "topic": t, "ended": "해제" in r["title"]}
    return list(out.values())


def parse_document(page: str, topic: str, ended: bool) -> dict:
    """sale: {"buyer", "price" per share, "shares" and "pct" the buyer will hold, "due", "signed",
    "done": corrected because it was closed}; pledge: {"holder", "held",
    "pledged", "until"}. Raises ValueError for an unusual form."""
    if topic == "sale" and ended:
        return {}
    rows = kind_filings.cells(page)
    # a correction lists the old and new values first, under the same labels
    first = ("1. 계약 당사자", "1. 담보제공자", "1. 주식 담보계약")
    start = [i for i, r in enumerate(rows) if r and r[0].startswith(first)]
    if not start:
        raise ValueError("not the usual form")
    reason = next((r[-1] for r in rows[:start[-1]] if re.match(r"\d+\.\s*정정사유", r[0] if r else "")), "")
    rows = rows[start[-1]:]

    def value(label: str) -> str:
        """The cell after ``label``, which is without spaces and without a number in front."""
        for r in rows:
            for i, c in enumerate(r[:-1]):
                if re.sub(r"^[-\d.\s]+|\s", "", c).startswith(label):
                    return r[-1]
        return ""

    def day(text: str) -> str | None:
        m = re.search(r"\d{4}-\d\d-\d\d", text)
        return date.fromisoformat(m[0]).isoformat() if m else None

    if topic == "sale":
        out = {"buyer": clean(value("변경예정최대주주")), "price": _num(value("주당가액")) or None,
               "pct": _num(value("예정소유비율")) or None, "shares": _num(value("예정소유주식수")) or None, "due": day(value("변경예정일자")), "signed": day(value("계약일자")),
               "done": bool(re.search(r"완료(?!\s*(예정|일))", reason))}
        if len(out["buyer"]) < 2 or not out["signed"]:
            raise ValueError("no buyer or day in the filing")
        return out
    held = _num(value("소유주식수"))
    if ended and not value("담보제공주식총수") or not ended and not value("누적담보제공주식총수"):
        raise ValueError("no pledged shares in the filing")
    pledged = _num(value("담보제공주식총수" if ended else "누적담보제공주식총수"))
    if not held or (not ended and not pledged):
        raise ValueError("no share count in the filing")
    # number, creditor, debtor, purpose, amount, kind, shares, locked up, from, to, signed
    ends = [day(r[9]) for r in rows if len(r) == 11 and re.fullmatch(r"\d+", r[0])]
    return {"holder": clean(value("명칭")), "held": held, "pledged": pledged, "until": max(ends) if ends and all(ends) else None}


def _fetch_list(year: int) -> list[dict]:
    later = {(f["code5"], f["topic"]) for y in range(year + 1, date.today().year + 1) for f in last_ones(kr_owner.listed(y))}
    return [f for f in last_ones(kr_owner.listed(year)) if (f["code5"], f["topic"]) not in later]


def _fetch_filing(filing: dict) -> dict:
    versions, page = kind_filings.document(filing["id"], lambda t: topic(t) == filing["topic"])
    try:
        return {"chain": versions[0], "last": versions[-1], **parse_document(page, filing["topic"], filing["ended"])}
    except ValueError as e:
        raise kind_filings.Unusual(versions) from e


KIND = kind_filings.Kind("ctl:", "ctd:", 2, FIRST_YEAR, lambda y: _fetch_list(y), lambda f: _fetch_filing(f))
_memo: tuple[int, dict[str, dict[str, dict]]] | None = None  # (collections finished when it was read, the deals)
_collected = 0


def due(codes5: set[str]) -> bool:
    state = kind_filings.state(KIND, codes5, date.today())
    return bool(state["years"] or state["todo"])


def collect(codes5: set[str]) -> None:
    global _collected
    try:
        kind_filings.collect(KIND, codes5)
    finally:
        _collected += 1


def latest(filings: list[dict]) -> dict[str, dict[str, dict]]:
    """{first five letters of the code: {topic: the last filing}}; one that could not be read hides older ones. Pure function."""
    out: dict[str, dict[str, dict]] = {}
    for f in sorted(filings, key=lambda f: f["id"]):
        out.setdefault(f["code5"], {})[f["topic"]] = f
    return {c: {t: f for t, f in v.items() if not f.get("unread")} for c, v in out.items()}


def deals(code: str) -> dict[str, dict]:
    global _memo
    memo, now = _memo, _collected
    if not memo or memo[0] != now:
        memo = _memo = now, latest(list(kind_filings._load(KIND.texts, KIND.version).values()))
    return memo[1].get(code[:5], {})


def pending(deals: dict[str, dict], change: dict | None, today: date) -> dict:
    """{"sale", "pledge"} as far as they still stand; ``change`` is the last change of the largest shareholder. Pure function."""
    out = {}
    sale, pledge = deals.get("sale"), deals.get("pledge")
    changed = change["date"] if change else ""
    if sale and not sale["ended"] and not sale["done"] and changed < sale["signed"]:
        end = date.fromisoformat(sale["due"]) + timedelta(days=OVERDUE) if sale["due"] else date.fromisoformat(sale["day"]) + timedelta(days=SILENT)
        if today <= end:
            out["sale"] = {k: sale[k] for k in ("buyer", "price", "shares", "pct", "due", "signed")}
    # after a release the rest may be too little to change the largest shareholder: the filing does not tell in a fixed place
    if pledge and not pledge["ended"] and changed <= pledge["day"] and (not pledge["until"] or pledge["until"] >= today.isoformat()):
        out["pledge"] = {"ratio": min(1.0, pledge["pledged"] / pledge["held"]), "day": pledge["day"], "holder": pledge["holder"]}
    return out


def premium(sale: dict, quote: tuple[float, float] | None) -> float | None:
    """The contract's price as a multiple of today's; ``quote``: (price, number of shares). None if one is
    unknown or the number of shares has changed since (a split), as the prices are then not comparable. Pure function."""
    if not quote or not sale["price"] or not sale["shares"] or not sale["pct"]:
        return None
    price, shares = quote
    if not price or not 0.8 < sale["shares"] / (sale["pct"] / 100) / shares < 1.25:
        return None
    return sale["price"] / price
