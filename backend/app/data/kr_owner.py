"""Changes of the largest shareholder, from the filings on KIND.

The shareholder tables of ``groups`` can lag behind by weeks when the largest shareholder changes:
the site they come from goes on listing the old one's side. The filing about the change names
everybody on both sides, so its new side is used until the table no longer starts with the old one.
"""

from __future__ import annotations

import re
import threading
import time
from datetime import date, timedelta

from . import kind_filings

FIRST_YEAR = 2026
RECENT = 365  # days for which a change is worth mentioning
_BEFORE, _AFTER = "변경전 최대주주", "변경후 최대주주"


def _is_form(title: str) -> bool:
    """Leaves out contracts that may lead to a change, and attachments."""
    return re.sub(r"\[[^\]]*\]|\([\d.]*\)|\s", "", title) == "최대주주변경"  # the filing's own title ends in its date


def clean(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\(\s*[주유]\s*\)|㈜|주식회사|유한회사", " ", name)).strip()


def _num(text: str) -> float:
    m = re.fullmatch(r"-?[\d,]+(\.\d+)?", text.strip())
    return float(m[0].replace(",", "")) if m else 0.0


def parse_list(page: str) -> list[dict]:
    return [{"code5": c, "id": i, "day": kind_filings.day_of(i), "title": title} for c, i, title in kind_filings.ROW.findall(page)]


def changes(rows: list[dict]) -> list[dict]:
    return [{k: r[k] for k in ("code5", "id", "day")} for r in rows if _is_form(r["title"])]


def parse_document(page: str) -> dict:
    """{"old", "new": the largest shareholders, "date", "total": % of the new side, "side": its members,
    "whole": whether they add up to it, "rest": everybody else in the filing}, as of after the change"""
    rows = kind_filings.cells(page)
    totals = [_num(r[-1]) for r in rows if len(r) >= 2 and r[-2].startswith("소유비율")]
    days = [m[0] for r in rows if len(r) >= 2 and re.match(r"\d+\.\s*변경(확인)?일자", r[0]) and (m := re.search(r"\d{4}-\d\d-\d\d", r[1]))]
    # name, relation, shares and % before, shares and % after, note
    people = [r for r in rows if len(r) >= 6 and r[1].startswith((_BEFORE, _AFTER))]
    old = ([clean(r[0]) for r in people if r[1] == _BEFORE]
           or [re.sub(r"\s*외\s.*", "", clean(r[-1])) for r in rows if len(r) >= 3 and r[-3] == "변경전" and r[-2].startswith("최대주주")])
    new = [clean(r[0]) for r in people if r[1] == _AFTER]
    if len(totals) != 2 or not days or not old or not new:
        raise ValueError("not the usual form")
    date.fromisoformat(days[0])  # raises for a day that does not exist
    # somebody on both sides is listed once, with the new relation in the note or not told at all
    named = [r for r in people if r[1].startswith(_AFTER)]
    noted = [r for r in people if r in named or re.search(r"변경\s*(전\s*/\s*)?후\s*최대주주", " ".join(r[6:]))]
    side = next((x for x in (noted, named, people) if abs(sum(_num(r[5]) for r in x) - totals[1]) <= 0.1), None)
    side = side or named, side is not None

    def after(rows: list[list[str]]) -> list[dict]:
        return [{"name": clean(r[0]), "shares": _num(r[4]), "before": _num(r[2]), "pct": _num(r[5])} for r in rows]

    return {"old": old[0], "new": new[0], "date": days[0], "total": totals[1], "whole": side[1],
            "side": sorted((h for h in after(side[0]) if h["pct"] > 0), key=lambda h: (h["name"] != new[0], -h["pct"])),
            "rest": after([r for r in people if r not in side[0]])}


_lists: dict[int, tuple[float, list[dict]]] = {}
_listing = threading.Lock()


def listed(year: int) -> list[dict]:
    """Every filing of the year about the largest shareholder; ``kr_control`` reads others of the same list at about the same time."""
    with _listing:
        hit = _lists.get(year)
        if not hit or time.time() - hit[0] > 900:
            hit = _lists[year] = time.time(), kind_filings.read_list("최대주주변경", year, parse_list)
        return hit[1]


def _fetch_filing(filing: dict) -> dict:
    versions, page = kind_filings.document(filing["id"], _is_form)
    try:
        return {"chain": versions[0], "last": versions[-1], **parse_document(page)}
    except ValueError as e:
        raise kind_filings.Unusual(versions) from e


KIND = kind_filings.Kind("mjl:", "mjd:", 1, FIRST_YEAR, lambda y: changes(listed(y)), lambda f: _fetch_filing(f))
_memo: tuple[int, dict[str, dict]] | None = None  # (collections finished when it was read, the changes)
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


def latest(filings: list[dict]) -> dict[str, dict]:
    """{first five letters of the code: the last change, as last corrected}, without companies that have a
    later filing which could not be read. Pure function."""
    events: dict[tuple[str, str], dict] = {}
    unread: dict[str, str] = {}
    for f in sorted(filings, key=lambda f: f["id"]):
        if f.get("unread"):
            unread[f["code5"]] = f["id"]
        else:
            events[f["code5"], f["chain"]] = f
    out: dict[str, dict] = {}
    for f in sorted(events.values(), key=lambda f: (f["date"], f["id"])):  # a correction can come after a later change
        out[f["code5"]] = f
    return {c: f for c, f in out.items() if unread.get(c, "") < f["id"]}


def change(code: str) -> dict | None:
    global _memo
    memo, now = _memo, _collected
    if not memo or memo[0] != now:
        memo = _memo = now, latest(list(kind_filings._load(KIND.texts, KIND.version).values()))
    return memo[1].get(code[:5])


def _lags(own: dict, change: dict) -> bool:
    """Whether the table still shows the side that was the largest before the change."""
    if not own["major"] or clean(own["major"][0]["name"]) != change["old"] or change["old"] == change["new"]:
        return False
    touched = max((h["date"] or "" for h in own["major"]), default="")  # "26/12/08"
    # traded since then and ahead again: the table is the newer one
    return touched <= change["date"][2:].replace("-", "/") or (own["major_total"] or 0) < change["total"]


def _replaced(own: dict, change: dict) -> dict:
    listed = own["major"] + own["others"]
    names = {clean(h["name"]): h["name"] for h in listed}
    by_shares: dict[float, list[str]] = {}
    for h in listed:
        if h["shares"]:
            by_shares.setdefault(h["shares"], []).append(h["name"])

    def in_table(h: dict) -> str | None:
        """The table's name of a holder: a filing may use the one in the passport. Then the count tells, if only one has it."""
        same = by_shares.get(h["before"], [])
        return names.get(h["name"]) or (same[0] if len(same) == 1 else None)

    day = change["date"][2:].replace("-", "/")

    def row(h: dict) -> dict:
        name = h["name"] if "(" in h["name"] else in_table(h) or h["name"]  # a fund may be listed under a person's name
        return {"name": name, "shares": h["shares"], "pct": h["pct"], "date": day}

    filed = {in_table(h) for h in change["side"] + change["rest"]}
    free, before = own["float"], own["major_total"]
    return own | {
        "major": [row(h) for h in change["side"]], "major_total": change["total"],
        "others": [row(h) for h in change["rest"] if h["pct"] > 0] + [h for h in listed if h["name"] not in filed],
        # what one side has more is no longer free, the rest (own shares) stays as it is
        "float": None if free is None or before is None else round(min(100.0, max(0.0, free + before - change["total"])), 2),
    }


def apply(own: dict, change: dict | None, today: date) -> dict:
    """The shareholder table with the change: the new side in place of the old one if the table lags behind,
    and a recent change under "change". Pure function."""
    if not change or not today - timedelta(days=RECENT) <= date.fromisoformat(change["date"]) <= today:
        return own
    if change["whole"] and _lags(own, change):
        own = _replaced(own, change)
    if change["old"] != change["new"]:
        own = own | {"change": {k: change[k] for k in ("old", "new", "date")}}
    return own
