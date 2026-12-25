"""One table to find Korean companies: price, profitability, shareholder returns, structure.

Combines what the other modules already collect (KIND buybacks and dividends, Naver market
caps, WiseReport shareholders) with ``kr_finance``. Nothing here waits for a source: missing
parts are collected in the background and show up as None / "pending" until they arrive.

Ratios are fractions. None means unknown or meaningless (losses), never zero.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import date

from .. import db
from . import groups, kr_finance, kr_returns, refresh, symbols

log = logging.getLogger(__name__)

MARKETS = ["kospi", "kosdaq"]
SPAN = 3  # completed fiscal years to average over
RESULT_TTL = 300


def fiscal_years(today: date) -> list[int]:
    """The last ``SPAN`` years whose annual reports are out (they are filed by the end of March)."""
    last = today.year - (1 if today.month >= 4 else 2)
    return list(range(last - SPAN + 1, last + 1))


def _reported(rows: list[dict], today: date) -> list[dict]:
    """The last ``SPAN`` periods that ended over three months ago, by when their dividends are filed too.
    A company's own periods count: some close their books in March."""
    now = today.year * 12 + today.month
    return [r for r in rows if r["year"] * 12 + r["month"] + 3 < now][-SPAN:]


def _yearly(rows: list[dict]) -> bool:
    """Whether the periods are full years: some trusts close their books twice a year."""
    months = [r["year"] * 12 + r["month"] for r in rows]
    return all(b - a == 12 for a, b in zip(months, months[1:]))


def _own_shares(rows: list[dict], held: float | None = None) -> float:
    """What to multiply the recent earnings per share by before dividing them by the book value per share, for a
    company whose own shares are not known.
    The source counts the shares a company holds of itself in the first but not in the second, so the
    quotient is too low for a company with many of them. The yearly return on equity shows by how much; the
    smaller one of two years, as new shares within a year move it too. ``held``: the part it holds now, at
    most; what it has cancelled since the last report no longer counts."""
    found = []
    for a, b in zip(rows, rows[1:]):
        if (b["year"] - a["year"]) * 12 + b["month"] - a["month"] != 12 or None in (b.get("roe"), b.get("eps"), b.get("bps"), a.get("bps")):
            continue
        if b["eps"] and abs(b["roe"]) >= 2 and a["bps"] > 0 and b["bps"] > 0:  # rounding blurs smaller ones
            found.append(b["roe"] / 100 * (a["bps"] + b["bps"]) / 2 / b["eps"])
    return min(max(min(found[-2:], default=1.0), 1.0), 3.0 if held is None else 1 / (1 - min(held, 0.9)))


def _all_shares(rows: list[dict], u: dict) -> float:
    """Shares the source spreads the earnings over, as a multiple of the common ones: with the preferred ones, by
    the last annual report. Without any listed the rest is only common shares cancelled or issued since."""
    last = rows[-1] if rows else {}
    if not u.get("pref_cap") or not last.get("eps") or not last.get("net_income") or not u["price"]:
        return 1.0
    return min(max(last["net_income"] / last["eps"] / (u["market_cap"] / u["price"]), 1.0), 3.0)


def _since_listing(rows: list[dict], returns: dict[int, tuple[float, float]], listed: str | None) -> list[dict]:
    """The periods in which the company could return money to the public: all of them, or those that ended
    after it was listed. Filings from before that day mean that it only moved to another market, or that
    it paid its new shareholders for the year before. (One that moved and had returned nothing before
    cannot be told from a new one.) A first period of a few months counts only if money was returned in it."""
    if not listed:
        return rows if len(rows) == SPAN else []
    month = int(listed[:4]) * 12 + int(listed[5:7])
    paid = min((y for y, r in returns.items() if sum(r) > 0), default=9999)
    out = [r for r in rows if r["year"] * 12 + r["month"] >= month + 5 or r["year"] >= paid]
    # fewer periods than usual are fine only for a company that did not exist before them
    born = rows and month > (rows[0]["year"] - 1) * 12 + rows[0]["month"]
    return out if len(rows) == SPAN or born else []


def company(u: dict, fin: dict | None, returns: dict[int, tuple[float, float]], today: date,
            listed: str | None = None, own: tuple[float | None, float] | None = None) -> dict:
    """The figures of one company. ``returns``: {year: (buybacks, dividends)} in won. ``own``: the part of its
    shares it holds itself (None if unknown) and the most it can be. Those earn nothing for anyone, so they
    count neither in the earnings per share nor in what is paid for the returns. Pure function."""
    held, most = own or (None, None)
    held = None if held is None else min(held, 0.9)
    # dividends include those on preferred shares
    cap = u["market_cap"] * (1 - (held or 0.0)) + (u.get("pref_cap") or 0.0)
    recent = (fin or {}).get("recent") or {}
    eps, bps = recent.get("eps"), recent.get("bps")
    rows = _reported((fin or {}).get("years") or [], today)
    current = bool(rows) and rows[-1]["year"] >= today.year - 2
    full = current and len(rows) == SPAN and _yearly(rows)
    years = [r["year"] for r in rows] if full else fiscal_years(today)
    # with equity wiped out, return on equity and debt to equity lose their meaning
    sound = [(r.get("debt_ratio") or 0) >= 0 and (r.get("bps") is None or r["bps"] > 0) for r in rows]
    roes = [r.get("roe") for r in rows] if all(sound) else [None]
    recovering = not all(sound[-1:])  # equity is only just positive again: the ratio would be huge

    if eps is not None:
        eps *= _own_shares(rows, most) if held is None else 1 / (1 - held / _all_shares(rows, u))

    ends = [r["year"] * 12 + r["month"] for r in rows]
    regular = all(b - a >= 12 for a, b in zip(ends, ends[1:]))  # a year may be missing before the listing
    public = _since_listing(rows, returns, listed) if current and regular else []
    public = public if _yearly(public) else []
    fresh = not public and listed is not None and int(listed[:4]) >= fiscal_years(today)[-1]
    incomes = [r.get("net_income") for r in public]
    paid = [returns.get(r["year"], (0.0, 0.0)) for r in public]
    buyback = sum(b for b, _ in paid)
    dividend = sum(d for _, d in paid)
    total = buyback + dividend
    # KIND's table leaves out some trusts and funds: a payment it does not show is unknown, not zero
    known = bool(public) and all(d > 0 or not r.get("dps") for (_, d), r in zip(paid, public))
    income = sum(incomes) if public and None not in incomes else None
    debt = next((r.get("debt_ratio") for r in reversed(rows)), None)
    return {
        "code": u["code"], "symbol": f"{u['code']}.{'KS' if u['market'] == 'kospi' else 'KQ'}",
        "name": u["name"], "market": u["market"], "price": u["price"], "market_cap": u["market_cap"],
        "pbr": u["price"] / bps if bps and bps > 0 else None,
        "per": u["price"] / eps if eps and eps > 0 else None,
        "roe": sum(roes) / len(roes) / 100 if full and None not in roes else None,
        "roe_recent": eps / bps if not recovering and eps is not None and bps and bps > 0 else None,
        "debt_ratio": debt / 100 if debt is not None and debt >= 0 else None,
        "return_yield": total / len(public) / cap if known and cap > 0 else None,
        "payout": total / income if known and income and income > 0 else None,
        "return_years": sum(1 for p in paid if sum(p) > 0) if known else None,
        "return_span": len(public) if known else 0 if fresh else None,  # 0: listed too lately to tell
        "years": years,
        "buyback_share": buyback / total if known and total > 0 else None,
    }


def _owners() -> dict[str, dict]:
    """{code: {"t", "data"}}"""
    with db.connect() as conn:
        rows = conn.execute("SELECT k, v FROM kv WHERE k >= 'own:' AND k < 'own;'").fetchall()
    return {k[4:]: b for k, b in ((k, json.loads(v)) for k, v in rows) if b.get("v") == groups._VERSION}


def _held() -> dict[str, tuple[float | None, float]]:
    """{code: (the part of its shares that a company holds itself, None if unknown; the most it can be)}, as far
    as ``kr_treasury`` has read it."""
    with db.connect() as conn:
        rows = conn.execute("SELECT k, v FROM kv WHERE k >= 'tsy:' AND k < 'tsy;'").fetchall()
    out = {}
    for k, v in rows:
        try:
            b = json.loads(v)
            part = None if b["shares"] is None else b["shares"] / b["issued"]
            out[k[4:]] = (part, b["under"] + 0.0 if part is None else part)
        except (ValueError, KeyError, TypeError, ZeroDivisionError):  # one bad row must not stop the table
            log.warning("unusable row %s", k)
    return out


def _risk(code: str, owners: dict[str, dict], structures: dict[str, dict | None]) -> dict:
    """Which structure checks were possible, and those that need a look."""
    group = groups.GROUP_OF.get(code)
    structure = structures.get(group) if group else None
    own = owners.get(code)
    if not own and not structure:
        return {"scope": "pending", "group": group, "warnings": []}
    found = groups.signals(code, structure, own)
    return {"scope": "group" if structure else "float", "group": group,
            "warnings": [{k: s[k] for k in ("key", "title", "value")} for s in found if s["status"] == "warn"]}


LISTED_KEY = "krx:listed"
LISTED_AGE = 3 * 86400


def _collect_listed() -> None:
    db.kv_set(LISTED_KEY, json.dumps({"t": time.time(), "data": symbols.fetch_listing_dates()}))


def listing_days(codes: list[str]) -> dict[str, str]:
    """{code: listing day}, empty until it has been read once. Read again sooner when one of ``codes`` is new."""
    box = json.loads(db.kv_get(LISTED_KEY) or "{}")
    data = box.get("data") or {}
    if time.time() - box.get("t", 0) > (LISTED_AGE if all(c in data for c in codes) else 6 * 3600):
        refresh.background("listed", _collect_listed)
    return data


OWN_AGE = 14 * 86400  # shareholders change slowly; group members are renewed more often by ``groups``
_tried: dict[str, float] = {}  # company whose shareholder table did not come -> when to ask again


def _collect_owners(codes: list[str]) -> None:
    down = 0
    for c in codes:
        try:
            groups.renew_ownership(c)
            down = 0
        except ValueError as e:  # trusts have no such table
            log.info("no ownership for %s: %s", c, e)
            _tried[c] = time.time() + 86400
        except Exception as e:  # noqa: BLE001
            down += 1
            if down >= 5:
                raise  # the source is down: ``refresh`` tries again later
            _tried[c] = time.time() + 3600
            log.warning("ownership of %s failed: %s", c, e)


_memo: tuple[float, dict] | None = None  # (valid until, result)
_lock = threading.Lock()


def screen(today: date | None = None) -> dict:
    """Every company of the shareholder-return universe with its figures, or the progress so far."""
    global _memo
    if _memo and time.time() < _memo[0]:
        return _memo[1]
    today = today or date.today()
    st = kr_returns.status(*_span(today), MARKETS)
    if not st["ready"]:
        return {"status": "loading", **st}
    with _lock:
        if _memo and time.time() < _memo[0]:
            return _memo[1]
        out, settled = _build(today, st["refreshing"])
        if out["status"] == "ready":  # while parts are still arriving, look again soon
            _memo = (time.time() + (RESULT_TTL if settled else 10), out)
    return out


def _span(today: date) -> tuple[int, int]:
    """Years of filings to read: one more on either side, as companies differ in their latest report."""
    years = fiscal_years(today)
    return years[0] - 1, min(years[-1] + 1, today.year)


def _build(today: date, repricing: bool) -> tuple[dict, bool]:
    data = kr_returns.load(*_span(today), MARKETS)
    chosen = kr_returns.select_universe(data["universe"], MARKETS)
    codes = [u["code"] for u in chosen]
    shares = {u["code"]: u["market_cap"] / u["price"] if u["price"] else None for u in chosen}
    kr_finance.collector.start(shares)
    fin = kr_finance.cached(codes)
    collecting = kr_finance.collector.running()
    if collecting and len(fin) < len(codes) * 0.9:
        return {"status": "loading", "ready": False, "done": len(fin), "total": len(codes), "step": "finance",
                "error": None}, False
    if len(fin) < len(codes) / 2:  # a list without figures would look like "nothing found"
        return {"status": "loading", "ready": False, "done": len(fin), "total": len(codes), "step": "finance",
                "error": "source"}, False
    for c, box in fin.items():
        if kr_finance.split_since(box, shares[c]):
            fin[c] = box | {"recent": {}}

    owners = _owners()
    now = time.time()
    missing = [c for c in codes if c not in owners and now > _tried.get(c, 0.0)]
    # every collected copy was made on the same day, so they also grow old together: a part at a time
    old = sorted((c for c in codes if c in owners and now - owners[c]["t"] > OWN_AGE and now > _tried.get(c, 0.0)), key=lambda c: owners[c]["t"])[:60]
    if missing or old:
        refresh.background("owners", lambda: _collect_owners(missing + old))
    listed = listing_days(codes)
    asking = bool(missing) and not refresh.failing("owners") or not listed and not refresh.failing("listed")
    structures: dict[str, dict | None] = {}
    for g in {groups.GROUP_OF[c] for c in codes if c in groups.GROUP_OF}:
        try:
            structures[g] = groups.get(g) if groups._ready(g) else None
        except Exception as e:  # noqa: BLE001 - its members are then checked like any other company
            log.warning("structure of %s failed: %s", g, e)
            structures[g] = None

    returns: dict[str, dict[int, list[float]]] = {}
    for r in data["treasury"]:
        returns.setdefault(r["kcode"], {}).setdefault(int(r["date"][:4]), [0.0, 0.0])[0] += r["amount"]
    for r in data["dividends"]:
        returns.setdefault(r["kcode"], {}).setdefault(r["year"], [0.0, 0.0])[1] += r["total"]
    tables = {c: b["data"] for c, b in owners.items()}
    held = _held()
    companies = [company(u, fin.get(u["code"]), {y: tuple(v) for y, v in returns.get(u["code"][:5], {}).items()}, today,
                         listed.get(u["code"]), held.get(u["code"]))
                 | {"risk": _risk(u["code"], tables, structures)} for u in chosen]
    out = {
        "status": "ready", "refreshing": repricing or collecting or asking, "years": fiscal_years(today),
        "priced_at": kr_returns.stored_at("universe"),
        "coverage": {"universe": len(codes), "finance": sum(c["pbr"] is not None for c in companies),
                     "ownership": sum(c["risk"]["scope"] != "pending" for c in companies)},
        "finance_from": min((b["t"] for b in fin.values()), default=None),
        "companies": companies,
    }
    return out, not (repricing or collecting or asking)
