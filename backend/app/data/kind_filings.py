"""Lists and texts of one kind of KIND filing, collected once in the background and kept.

A search lists the filings of a year; the text of each one takes three more requests. Lists are
renewed, texts are not: a correction is a filing of its own.
"""

from __future__ import annotations

import html as H
import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from .. import db
from .kr_returns import KIND, _http, _kind_post, _pace

log = logging.getLogger(__name__)

PAGE = 100  # the site never lists more at once
# the search answers with an empty page unless every field of its form is sent
_FORM = dict.fromkeys(("disclosureType01", "disclosureType02", "pDisclosureType01", "pDisclosureType02", "searchCodeType",
                       "repIsuSrtCd", "allRepIsuSrtCd", "oldSearchCorpName", "disclosureType", "disTypevalue", "reportCd",
                       "searchCorpName", "business", "marketType", "settlementMonth", "securities", "submitOblgNm",
                       "enterprise", "reportNmPop"), "")
# company code, filing number, title
ROW = re.compile(r"companysummary_open\('(\w{5})'.*?openDisclsViewer\('(\d{14})'[^>]*title='([^']*)'", re.S)


def day_of(filing_id: str) -> str:
    return f"{filing_id[:4]}-{filing_id[4:6]}-{filing_id[6:8]}"


def cells(page: str) -> list[list[str]]:
    rows = re.findall(r"<tr.*?</tr>", re.sub(r"<(script|style).*?</\1>", "", page, flags=re.S), re.S)
    return [[re.sub(r"\s+", " ", H.unescape(re.sub(r"<[^>]+>", " ", c))).strip()
             for c in re.findall(r"<t[dh].*?</t[dh]>", r, re.S)] for r in rows]


def get(url: str, **params) -> str:
    _pace("kind")
    r = _http().get(url, params=params or None, timeout=30, headers={"Referer": f"{KIND}/"})
    r.raise_for_status()
    if "charset" not in (r.headers.get("content-type") or "").lower():
        r.encoding = "utf-8"
    return r.text


class Unusual(ValueError):
    """The filing came, but its text is not understood."""

    def __init__(self, versions: list[str]) -> None:
        super().__init__("not the usual form")
        self.versions = versions


@dataclass(frozen=True)
class Kind:
    """``lists`` and ``texts`` are key prefixes; ``fetch_list(year)`` gives [{"code5", "id", "day", ...}]
    and ``fetch(filing)`` the fields of one text with "chain" and "last", its first and latest version."""

    lists: str
    texts: str
    version: int
    first_year: int
    fetch_list: Callable[[int], list[dict]]
    fetch: Callable[[dict], dict]


def read_list(report: str, year: int, parse: Callable[[str], list[dict]]) -> list[dict]:
    """Every filing of the year whose name contains ``report``; raises unless the list is whole."""
    out: list[dict] = []
    seen = 0
    for page in range(1, 40):
        html = _kind_post("/disclosure/details.do", _FORM | {
            "method": "searchDetailsSub", "forward": "details_sub", "currentPageSize": PAGE, "pageIndex": page,
            "orderMode": 1, "orderStat": "D", "reportNm": report, "reportNmTemp": report,
            "fromDate": f"{year}-01-01", "toDate": f"{year}-12-31",
        })
        total = re.search(r"전체\s*<em>([\d,]+)</em>", html)
        rows = html.count("openDisclsViewer(")
        if not total or (not rows and seen < int(total[1].replace(",", ""))):
            break
        out += parse(html)
        seen += rows
        if seen >= int(total[1].replace(",", "")):
            return out
    raise RuntimeError(f"incomplete list of {year}: {seen} filings")


def document(filing_id: str, wanted: Callable[[str], bool]) -> tuple[list[str], str]:
    """(document numbers of the filing and its corrections, oldest first; text of the latest).
    ``wanted`` tells them by title from the attachments."""
    page = get(f"{KIND}/common/disclsviewer.do", method="search", acptno=filing_id)
    versions = parse_versions(page, wanted)
    if not versions:
        raise RuntimeError("no document in the answer")
    frame = get(f"{KIND}/common/disclsviewer.do", method="searchContents", docNo=versions[-1])
    url = re.search(re.escape(KIND) + r"/external/[\w/.]+\.htm", frame)
    if not url:
        raise RuntimeError("no document address in the answer")
    return versions, get(url[0])


def parse_versions(page: str, wanted: Callable[[str], bool]) -> list[str]:
    return [n for n, title in re.findall(r"<option value=['\"]?(\d{14})[^>]*>([^<]*)", page) if wanted(title)]


def _load(prefix: str, version: int) -> dict[str, dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT k, v FROM kv WHERE k >= ? AND k < ?", (prefix, prefix[:-1] + ";")).fetchall()
    boxes = {k[len(prefix):]: json.loads(v) for k, v in rows}
    return {k: b for k, b in boxes.items() if b.get("v") == version}


def list_due(year: int, box: dict | None, now: float) -> bool:
    if not box:
        return True
    # a past year is settled once it was read well after its last day
    settled = date.fromtimestamp(box["t"]) > date(year + 1, 1, 7)
    return now - box["t"] > (30 * 86400 if settled else 12 * 3600)


def state(kind: Kind, codes5: set[str], today: date) -> dict:
    """What is stored, and what is still to do for these companies."""
    now = time.time()
    lists, known = _load(kind.lists, kind.version), _load(kind.texts, kind.version)
    years = range(today.year, kind.first_year - 1, -1)
    listed = {f["id"]: f for y in years for f in lists.get(str(y), {}).get("data", []) if f["code5"] in codes5}
    known = {i: k | listed.get(i, {}) for i, k in known.items()}
    unread = [f for i, f in listed.items() if i not in known or known[i].get("unread")]
    return {
        "years": [y for y in years if list_due(y, lists.get(str(y)), now)],
        "todo": [f for f in unread if now > known.get(f["id"], {}).get("retry", 0)],
        "unread": unread, "known": known,
        "complete": all(str(y) in lists for y in years),  # without every list nobody can be said to have none
    }


STALE = 3 * 86400  # a list is renewed twice a day; one this old means that the source does not answer


def unread(kind: Kind, today: date) -> dict[str, str] | None:
    """{first five letters of the code: day of its latest filing not read}; None if the lists themselves are
    missing or out of date, so that nothing can be said about any company."""
    lists, known = _load(kind.lists, kind.version), _load(kind.texts, kind.version)
    years = [str(y) for y in range(kind.first_year, today.year + 1)]
    if any(y not in lists for y in years) or time.time() - lists[years[-1]]["t"] > STALE:
        return None
    # a later filing about the same topic tells the state by itself
    last: dict[tuple[str, str | None], dict] = {}
    for f in sorted((f for y in years for f in lists[y]["data"]), key=lambda f: f["id"]):
        last[f["code5"], f.get("topic")] = f
    out: dict[str, str] = {}
    for f in last.values():
        if f["id"] not in known or known[f["id"]].get("unread"):
            out[f["code5"]] = max(out.get(f["code5"], ""), f["day"])
    return out


def collect(kind: Kind, codes5: set[str]) -> None:
    """Read the lists that are due, then every filing not read yet, newest first."""
    today = date.today()
    trouble: Exception | None = None
    for y in state(kind, codes5, today)["years"]:
        try:
            db.kv_set(f"{kind.lists}{y}", json.dumps({"v": kind.version, "t": time.time(), "data": kind.fetch_list(y)}))
        except Exception as e:  # noqa: BLE001 - the filings of the other years can still be read
            trouble = e
    now = state(kind, codes5, today)
    down = 0
    for f in now["todo"]:
        try:
            data = kind.fetch(f)
            down = 0
        except Exception as e:  # noqa: BLE001
            log.warning("filing %s not read: %s", f["id"], e)
            down += 1
            tries = now["known"].get(f["id"], {}).get("tries", 0) + 1
            data = {"unread": True, "tries": tries, "retry": time.time() + min(3600 * 6 ** tries, 30 * 86400)}
            if isinstance(e, Unusual):
                data |= {"chain": e.versions[0], "last": e.versions[-1]}
        db.kv_set(f"{kind.texts}{f['id']}", json.dumps({"v": kind.version, **f, **data}, ensure_ascii=False))
        if down >= 5:
            raise RuntimeError("the source does not answer as usual")  # ``refresh`` tries again later
    if trouble:
        raise trouble
