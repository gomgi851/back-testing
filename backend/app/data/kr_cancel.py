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

import html as H
import json
import logging
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from .. import db
from . import kr_returns, refresh
from .kr_returns import KIND, _http, _kind_post, _pace

log = logging.getLogger(__name__)

FIRST_YEAR = 2021
MARKETS = ["kospi", "kosdaq"]
PAGE = 100  # the site never lists more at once
_VERSION = 2
# the search answers with an empty page unless every field of its form is sent
_FORM = dict.fromkeys(("disclosureType01", "disclosureType02", "pDisclosureType01", "pDisclosureType02", "searchCodeType",
                       "repIsuSrtCd", "allRepIsuSrtCd", "oldSearchCorpName", "disclosureType", "disTypevalue", "reportCd",
                       "searchCorpName", "business", "marketType", "settlementMonth", "securities", "submitOblgNm",
                       "enterprise", "reportNmPop"), "")
# only the cancellation itself: options or purchases called off also change the number of shares
_WITHDRAWN = re.compile(r"(소각|이사회)\s*(결정|결의)?\s*(의|을|를)?\s*(철회|취소)")
_REDEEMED = re.compile(r"(상환전환우선주|전환상환우선주|상환우선주|상환주식|RCPS)[^.]{0,40}(상환|소각)(?!\s*대상이\s*아)")
_ROW = re.compile(r"companysummary_open\('(\w{5})'.*?openDisclsViewer\('(\d{14})'[^>]*title='([^']*)'", re.S)


def parse_list(page: str) -> list[dict]:
    """[{"code5", "id", "day", "fix": corrects an earlier one}], leaving out what a subsidiary decided and redeemed preferred shares."""
    out = []
    for row in page.split("<tr")[1:]:
        m = _ROW.search(row)
        if m and "자회사" not in m[3] and "상환" not in m[3]:
            out.append({"code5": m[1], "id": m[2], "day": f"{m[2][:4]}-{m[2][4:6]}-{m[2][6:8]}", "fix": "[정정]" in row})
    return out


def parse_versions(page: str) -> list[str]:
    """Document numbers of a filing and its corrections, oldest first, without attachments added later."""
    return [n for n, title in re.findall(r"<option value=['\"]?(\d{14})[^>]*>([^<]*)", page) if "소각" in title]


def _cells(page: str) -> list[list[str]]:
    rows = re.findall(r"<tr.*?</tr>", re.sub(r"<(script|style).*?</\1>", "", page, flags=re.S), re.S)
    return [[re.sub(r"\s+", " ", H.unescape(re.sub(r"<[^>]+>", " ", c))).strip()
             for c in re.findall(r"<t[dh].*?</t[dh]>", r, re.S)] for r in rows]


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
    rows = [c for c in _cells(page) if len(c) >= 2]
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


def _get(url: str, **params) -> str:
    _pace("kind")
    r = _http().get(url, params=params or None, timeout=30, headers={"Referer": f"{KIND}/"})
    r.raise_for_status()
    if "charset" not in (r.headers.get("content-type") or "").lower():
        r.encoding = "utf-8"
    return r.text


def _fetch_list(year: int) -> list[dict]:
    out: list[dict] = []
    seen = 0
    for page in range(1, 40):
        html = _kind_post("/disclosure/details.do", _FORM | {
            "method": "searchDetailsSub", "forward": "details_sub", "currentPageSize": PAGE, "pageIndex": page,
            "orderMode": 1, "orderStat": "D", "reportNm": "주식소각결정", "reportNmTemp": "주식소각결정",
            "fromDate": f"{year}-01-01", "toDate": f"{year}-12-31",
        })
        total = re.search(r"전체\s*<em>([\d,]+)</em>", html)
        rows = html.count("openDisclsViewer(")
        if not total or (not rows and seen < int(total[1].replace(",", ""))):
            break
        out += parse_list(html)
        seen += rows
        if seen >= int(total[1].replace(",", "")):
            return out
    raise RuntimeError(f"incomplete list of {year}: {seen} filings")


class _Unusual(ValueError):
    """The filing came, but its text is not understood."""

    def __init__(self, versions: list[str]) -> None:
        super().__init__("not the usual form")
        self.versions = versions


def _fetch_filing(filing: dict) -> dict:
    versions = parse_versions(_get(f"{KIND}/common/disclsviewer.do", method="search", acptno=filing["id"]))
    if not versions:
        raise RuntimeError("no document in the answer")
    frame = _get(f"{KIND}/common/disclsviewer.do", method="searchContents", docNo=versions[-1])
    url = re.search(re.escape(KIND) + r"/external/[\w/.]+\.htm", frame)
    if not url:
        raise RuntimeError("no document address in the answer")
    try:
        return {"chain": versions[0], "last": versions[-1], **parse_document(_get(url[0]))}
    except ValueError as e:
        raise _Unusual(versions) from e


def _load(prefix: str) -> dict[str, dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT k, v FROM kv WHERE k >= ? AND k < ?", (prefix, prefix[:-1] + ";")).fetchall()
    boxes = {k[len(prefix):]: json.loads(v) for k, v in rows}
    return {k: b for k, b in boxes.items() if b.get("v") == _VERSION}


def _list_due(year: int, box: dict | None, now: float) -> bool:
    if not box:
        return True
    # a past year is settled once it was read well after its last day
    settled = date.fromtimestamp(box["t"]) > date(year + 1, 1, 7)
    return now - box["t"] > (30 * 86400 if settled else 12 * 3600)


def _state(codes5: set[str], today: date) -> dict:
    """What is stored, and what is still to do for these companies."""
    now = time.time()
    lists, known = _load("kcl:"), _load("kcd:")
    years = range(today.year, FIRST_YEAR - 1, -1)
    listed = {f["id"]: f for y in years for f in lists.get(str(y), {}).get("data", []) if f["code5"] in codes5}
    known = {i: k | listed.get(i, {}) for i, k in known.items()}
    unread = [f for i, f in listed.items() if i not in known or known[i].get("unread")]
    return {
        "years": [y for y in years if _list_due(y, lists.get(str(y)), now)],
        "todo": [f for f in unread if now > known.get(f["id"], {}).get("retry", 0)],
        "unread": unread, "known": known,
        "complete": all(str(y) in lists for y in years),  # without every list nobody can be said to have none
    }


def collect(codes5: set[str]) -> None:
    """Read the lists that are due, then every filing not read yet, newest first."""
    today = date.today()
    trouble: Exception | None = None
    for y in _state(codes5, today)["years"]:
        try:
            db.kv_set(f"kcl:{y}", json.dumps({"v": _VERSION, "t": time.time(), "data": _fetch_list(y)}))
        except Exception as e:  # noqa: BLE001 - the filings of the other years can still be read
            trouble = e
    state = _state(codes5, today)
    down = 0
    for f in state["todo"]:
        try:
            data = _fetch_filing(f)
            down = 0
        except Exception as e:  # noqa: BLE001
            log.warning("cancellation filing %s not read: %s", f["id"], e)
            down += 1
            tries = state["known"].get(f["id"], {}).get("tries", 0) + 1
            data = {"unread": True, "tries": tries, "retry": time.time() + min(3600 * 6 ** tries, 30 * 86400)}
            if isinstance(e, _Unusual):
                data |= {"chain": e.versions[0], "last": e.versions[-1]}
        db.kv_set(f"kcd:{f['id']}", json.dumps({"v": _VERSION, **f, **data}, ensure_ascii=False))
        if down >= 5:
            raise RuntimeError("the source does not answer as usual")  # ``refresh`` tries again later
    if trouble:
        raise trouble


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
            "since": FIRST_YEAR,
            "companies": summarize(companies, data["treasury"], found["events"], found["unread"], found["complete"], split)}
