"""How far a listed holding company has traded below the listed stakes it owns, week by week.

Today's stakes are priced back in time: discount = 1 - market cap / value of the listed stakes, both moved
by the split-adjusted prices. Stakes bought or sold on the way are not known, so this is an approximation;
where a large change is known, ``CHANGED`` starts the line after it and ``SOLD`` puts the shares back.
Shares the company cancelled in between are put back, as they were part of its market cap.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pandas as pd

from . import groups, kr_cancel, refresh
from .prices import DataNotFound, get_history, versions

YEARS = 3
NEAR = 0.8  # listed stakes ÷ market cap from which a company is followed
# company -> day from which today's stakes are about those it had, checked against news reports
CHANGED = {
    # the merger with SK E&S gave SK 49.8 million new SK이노베이션 shares, 36% -> 56%: listed 2024-11-20
    # https://www.newsis.com/view/NISX20240717_0002815405
    "034730": "2024-11-20",
    # LS전선 paid for 6.7 million new 가온전선 shares with LSCUS (board 2024-11-19), about 49% -> 82% by early 2025
    # https://view.asiae.co.kr/article/2024111915222142737
    "006260": "2025-01-02",
    # bought HS효성첨단소재 step by step, 23.3% in 2024 -> 30% by mid 2026
    # https://news.bizwatch.co.kr/article/industry/2026/11/24/0010
    "487570": "2026-06-30",
}
# (company, holding) -> [(day, shares given away then)]
SOLD = {
    # 18.05% of 두산로보틱스 through a price return swap: https://news.bizwatch.co.kr/article/industry/2025/12/23/0046
    ("000150", "454910"): [("2026-02-27", 11_700_000)],
    # LG에너지솔루션, twice: https://news.bizwatch.co.kr/article/industry/2025/11/04/0020
    # https://news.mtn.co.kr/article/2026102817471543055 (the day named beforehand; the stake has fallen since)
    ("051910", "373220"): [("2025-11-03", 5_750_000), ("2026-11-27", 6_535_939)],
    # 13.94% of SK바이오팜, 64.02% -> 50.08%: https://www.ibtomato.com/ExternalView.aspx?no=17612&type=1
    ("034730", "326030"): [("2026-03-30", 10_917_028)],
}
LARGE = 0.1  # share of the stakes from which a new listing changes what is being compared


def spun_off(df: pd.DataFrame) -> pd.Timestamp | None:
    """First day of trading after the company was last divided. Yahoo books a division as a split below
    one, or as an odd one after a long halt; the shareholders' other shares are missing before it."""
    close = df["close"]
    moved = close.diff().fillna(1) != 0
    out = None
    for day in df.index[(df["split"] != 1) & (df["split"] != 0)]:
        i = df.index.get_loc(day)
        before = moved.iloc[:i]
        halted = len(before) - (before.to_numpy().nonzero()[0].max() + 1 if before.any() else 0)
        if df["split"].iloc[i] < 0.97 or halted >= 12:
            later = moved.iloc[i:]
            out = later.index[later.to_numpy().argmax()] if later.any() else df.index[-1]
    return out


def _base(price: float | None, closes: pd.Series) -> float:
    """The price that today's value was computed with. Our closes may end on another day."""
    last = float(closes.iloc[-1])
    return price if price and 0.7 < price / last < 1.4 else last  # further off is a split only one of them knows


def history(cap: float, own: pd.DataFrame, stakes: list[dict], cancelled: list[tuple[str, float]] = (),
            price: float | None = None, changed: str | None = None, last: pd.Timestamp | None = None) -> dict | None:
    """{"start", "since", "dates", "discount"} of one company, weekly over the last ``YEARS`` years.

    ``stakes``: {"name", "value" (today), "closes", "price" (that value was computed with), "sold": [(day,
    shares given away)]}. ``cancelled``: (day, part of the shares) already carried out. ``since`` says why it
    starts later: "split" (its own division), "listed" (its own listing), "stakes" (``changed``: a large
    purchase) or the name of a large holding that was listed then. The last point holds today's values; it
    stands at ``last`` if our closes of the company end before that day. Pure function."""
    total = sum(s["value"] for s in stakes)
    if not total or not cap or own.empty:
        return None
    end = own.index[-1]
    start, since = end - pd.DateOffset(years=YEARS), None
    if own.index[0] > start:
        start, since = own.index[0], "listed"
    if (d := spun_off(own)) is not None and d > start:
        start, since = d, "split"
    if changed and pd.Timestamp(changed) > start:
        start, since = pd.Timestamp(changed), "stakes"
    for s in stakes:
        if s["value"] / total >= LARGE and s["closes"].index[0] > start:
            start, since = s["closes"].index[0], s["name"]
    close = own["close"][own.index >= start]
    if close.empty:  # the holding was listed after our last close of the company
        return None
    held = pd.Series(0.0, index=close.index)
    for s in stakes:
        value = s["value"] * s["closes"] / _base(s.get("price"), s["closes"])
        for day, shares in s.get("sold") or ():
            value = value + shares * s["closes"] * (s["closes"].index < pd.Timestamp(day))
        held += value.reindex(close.index, method="ffill").fillna(0.0)
    worth = cap * close / _base(price, own["close"])
    for day, part in cancelled:
        if part < 1:
            worth[worth.index < pd.Timestamp(day)] /= 1 - part
    end = max(close.index[-1], last) if last is not None else close.index[-1]
    worth[end], held[end] = cap, total
    gap = (1 - worth / held)[held > 0]
    weekly = gap.groupby(gap.index.to_period("W")).tail(1)
    if weekly.empty:
        return None
    out = {"start": weekly.index[0].strftime("%Y-%m-%d"), "since": since, "cap_change": None, "stakes_change": None,
           "dates": [d.strftime("%Y-%m-%d") for d in weekly.index], "discount": [round(float(x), 4) for x in weekly]}
    earlier = weekly.index[weekly.index <= weekly.index[-1] - pd.DateOffset(years=1)]
    if len(earlier):  # which of the two moved: a discount also narrows when the holdings fall
        out["cap_change"] = round(float(worth.iloc[-1] / worth[earlier[-1]] - 1), 4)
        out["stakes_change"] = round(float(held.iloc[-1] / held[earlier[-1]] - 1), 4)
    return out


def summary(h: dict) -> dict:
    """Now, a year ago, mean and range of the weeks; only the first when it reaches back less than a year. Pure
    function."""
    dates, gaps = pd.to_datetime(h["dates"]), h["discount"]
    ago = dates[-1] - pd.DateOffset(years=1)
    earlier = [g for d, g in zip(dates, gaps) if d <= ago]
    if not earlier:
        return {"now": gaps[-1], "year_ago": None, "mean": None, "low": None, "high": None}
    return {"now": gaps[-1], "year_ago": earlier[-1], "mean": round(sum(gaps) / len(gaps), 4), "low": min(gaps), "high": max(gaps)}


def carried_out(events: list[dict], shares: float | None, today: date) -> list[tuple[str, float]]:
    """(day, part) of the cancellations past their day. Within two months of it the share count must have
    fallen already: the market cap follows only when the smaller number is listed. Pure function."""
    out = []
    for e in events:
        if not e["planned"] or not e["ratio"] or e["planned"] > today.isoformat():
            continue
        late = e["planned"] > (today - timedelta(days=60)).isoformat()
        before = e["shares"] / e["ratio"]
        if late and shares and shares > before * (1 - e["ratio"] / 2):
            continue
        out.append((e["planned"], e["ratio"]))
    return out


_memo: dict[str, tuple[dict, tuple, float, dict]] = {}  # group -> (structure, versions of the rest, good until, result)
_locks: dict[str, threading.Lock] = {g: threading.Lock() for g in groups.GROUPS}
RETRY = 300  # look again after this long for prices that did not come


def get(group: str) -> dict:
    """{"companies": [...], "missing": names without prices}, computed again when a source has changed."""
    with _locks[group]:
        return _get(group)


def _get(group: str) -> dict:
    g = groups.get(group)
    symbol = {c["code"]: c["symbol"] for c in g["companies"]}
    followed = [c for c in g["companies"] if (c["listed_ratio"] or 0) >= NEAR]
    need = sorted({c["symbol"] for c in followed} | {symbol[h["code"]] for c in followed for h in c["holds"]})
    for s in need:
        refresh.touch("price", s)
    cancels = kr_cancel.overview()
    today = date.today()
    # taken before the prices are read: they may be renewed behind the scenes meanwhile
    key = (versions(need) if need else (), cancels.get("complete"), sum(len(c["events"]) for c in cancels.get("companies", [])), today)
    hit = _memo.get(group)
    if hit and hit[0] is g and hit[1] == key and time.time() < hit[2]:
        return hit[3]

    def load(s: str) -> pd.DataFrame | None:
        try:
            return get_history(s).df
        except DataNotFound:
            return None

    with ThreadPoolExecutor(max_workers=4) as ex:
        found = {s: df for s, df in zip(need, ex.map(load, need)) if df is not None and len(df)}
    events = {c["code"]: c["events"] for c in cancels.get("companies", [])}
    priced = {c["code"]: c.get("price") for c in g["companies"]}
    last = max((df.index[-1] for df in found.values()), default=None)
    rows, missing = [], set()
    for c in followed:
        lost = [h["name"] for h in c["holds"] if symbol[h["code"]] not in found]
        if c["symbol"] not in found or lost:
            missing.add(c["name"])
            continue
        stakes = [{"name": h["name"], "value": h["value"], "closes": found[symbol[h["code"]]]["close"],
                   "price": priced[h["code"]], "sold": SOLD.get((c["code"], h["code"]))} for h in c["holds"]]
        price = priced[c["code"]]
        h = history(c["cap"], found[c["symbol"]], stakes, carried_out(events.get(c["code"], []), c["cap"] / price if price else None, today),
                    price, CHANGED.get(c["code"]), last)  # one last day for all: some prices came a day later
        if h and max(h["discount"][-52:]) > 0:  # one that lately closed its discount stays in view
            top = c["holds"][0]
            rows.append({"code": c["code"], "symbol": c["symbol"], "name": c["name"], "cap": c["cap"], "stakes": c["listed_stakes"],
                         "top": {"name": top["name"], "share": round(top["value"] / c["listed_stakes"], 4)}} | h | summary(h))
    out = {"companies": sorted(rows, key=lambda r: -r["cap"]), "missing": sorted(missing)}
    _memo[group] = (g, key, time.time() + RETRY if missing else float("inf"), out)
    return out

