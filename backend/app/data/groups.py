"""Ownership and listing structure of the large Korean business groups.

* Ownership: WiseReport (Naver Finance's company pages) - the largest shareholder and related
  parties, plus reported holders of 5% or more. Cached in ``kv`` for ``OWN_TTL``.
* Market caps: Naver's market-cap list (common shares only). Cached for ``CAPS_TTL``.

``MEMBERS`` lists the listed affiliates shown per group. It was checked against the group field
of WiseReport's company pages on 2026-12-25; REITs, very small affiliates and companies whose
control has passed outside the group (Lotte Rental, Kakao Games) are left out.

Metrics:

* listed stakes: value of the stakes a company holds in listed affiliates of its own group,
  compared with its own market cap. Unlisted stakes, own business, debt and preferred shares are
  not included, so this is a pointer to a holding discount, not a full NAV.
* double counting: share of the group's combined market cap that is owned by other listed
  companies of the same group.
* look-through stake: the individuals' economic interest, following stakes through the listed
  affiliates: ``c = d + S c`` (d: direct stakes, S: intra-group stakes). Circular holdings are
  handled by solving the linear system. Stakes via the unlisted affiliates in ``UNLISTED`` are
  followed too (also in the two metrics above); others are not seen, so it is a lower bound.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import lxml.html
import numpy as np

from .. import db
from .kr_returns import NAVER_API, _http, _num

log = logging.getLogger(__name__)

WISE_URL = "https://navercomp.wisereport.co.kr/v2/company/c1070001.aspx"
OWN_TTL = 3 * 86400
CAPS_TTL = 6 * 3600
_VERSION = 1

GROUPS: dict[str, dict] = {
    "samsung": {"name": "삼성", "root": "028260", "members": [
        "028260", "032830", "005930", "207940", "0126Z0", "000810", "006400", "009150", "018260",
        "010140", "028050", "016360", "029780", "012750", "030000", "008770"]},
    "sk": {"name": "SK", "root": "034730", "members": [
        "034730", "402340", "000660", "017670", "096770", "361610", "326030", "011790", "001740",
        "006120", "285130", "302440", "018670"]},
    "hyundai": {"name": "현대자동차", "root": "012330", "members": [
        "012330", "005380", "000270", "086280", "307950", "000720", "064350", "004020", "011210",
        "214320", "001500", "004560"]},
    "lg": {"name": "LG", "root": "003550", "members": [
        "003550", "051910", "373220", "066570", "011070", "034220", "064400", "032640", "051900"]},
    "hanwha": {"name": "한화", "root": "000880", "members": [
        "000880", "012450", "042660", "272210", "009830", "088350", "082740", "003530", "000370",
        "0220W0", "489790", "452260"]},
    "hd": {"name": "HD현대", "root": "267250", "members": [
        "267250", "009540", "329180", "267260", "443060", "267270", "071970", "322000"]},
    "lotte": {"name": "롯데", "root": "004990", "members": [
        "004990", "011170", "020150", "004000", "023530", "280360", "005300", "071840", "286940"]},
    "kakao": {"name": "카카오", "root": "035720", "members": ["035720", "323410", "377300", "041510"]},
    "posco": {"name": "포스코", "root": "005490", "members": [
        "005490", "003670", "047050", "022100", "009520", "058430"]},
}
GROUP_OF = {c: g for g, v in GROUPS.items() for c in v["members"]}
KOSDAQ = {"041510", "009520"}

# Holder names in filings that differ from the listed name on Naver.
ALIASES = {
    "삼성생명보험": "032830", "삼성화재해상보험": "000810", "삼성SDS": "018260", "삼성에스디에스": "018260",
    "삼성증권": "016360", "에스케이스퀘어": "402340", "SK스퀘어": "402340", "에스케이": "034730", "SK": "034730",
    "에스케이이노베이션": "096770", "에스케이디스커버리": "006120", "에스케이케미칼": "285130",
    "에스케이텔레콤": "017670", "에스케이씨": "011790", "에스케이네트웍스": "001740", "에스케이하이닉스": "000660",
    "현대자동차": "005380", "현대차": "005380", "기아자동차": "000270", "엘지": "003550", "LG": "003550",
    "엘지화학": "051910", "엘지전자": "066570", "한화생명보험": "088350", "한화손해보험": "000370",
    "HD한국조선해양": "009540", "한국조선해양": "009540", "에이치디한국조선해양": "009540",
    "에이치디현대": "267250", "현대중공업지주": "267250",
    "포스코홀딩스": "005490", "POSCO홀딩스": "005490", "포스코": "005490", "롯데지주": "004990",
}
# Unlisted affiliates between listed ones: {name: [(owner, its stake %), ...]}, largest owner first. An
# owner is a listed code, another name in this table, or PEOPLE (the family's combined stake). The
# source of the filings has no page for unlisted companies, so these come from press reports checked on
# 2026-12-25. The diagram draws the largest owner; the metrics count all of them.
PEOPLE = "people"
UNLISTED: dict[str, list[tuple[str, float]]] = {
    "HD현대사이트솔루션": [("267250", 100.0)],
    "한화자산운용": [("088350", 100.0)],
    # Hanwha Solutions: 47.93% less the 9.7% whose sale (price return swap) was due on 2026-12-23
    "한화임팩트": [("한화에너지", 52.07), ("009830", 38.25)],
    "한화에너지": [(PEOPLE, 80.0)],  # 50 + 20 + 10; financial investors own the rest
}
UNLISTED_ALIASES = {"에이치디현대사이트솔루션": "HD현대사이트솔루션"}
_FOUNDATION = ("재단", "학원", "장학", "대학", "복지", "문화", "학술원")


# ------------------------------------------------------------------------------ fetch & parse

def _txt(el) -> str:
    return re.sub(r"\s+", " ", el.text_content()).strip()


def parse_ownership(html: str) -> dict:
    """{"major": [...], "others": [...], "major_total": %, "float": %} from the shareholder page."""
    doc = lxml.html.fromstring(html)

    def holders(table_id: str) -> list[dict]:
        out = []
        for tr in doc.xpath(f"//table[@id='{table_id}']//tbody/tr"):
            cells = [_txt(td) for td in tr.xpath("./td")]
            if len(cells) < 7:
                continue
            # (group,) holder, shares, stake %, last change, change, change %, reason
            name, shares, pct, day = cells[-7:-3]
            if name and re.fullmatch(r"-?[\d.,]+", pct):
                out.append({"name": name, "shares": _num(shares), "pct": _num(pct), "date": day})
        return out

    major_total = float_pct = None
    cells = [_txt(td) for td in doc.xpath("//table[@id='cTB711']//tbody/tr[1]/td")]
    if len(cells) >= 10:
        m = re.search(r"\(([\d.]+)%\)", cells[1])
        major_total = float(m.group(1)) if m else None
        m = re.search(r"([\d.]+)%", cells[9])
        float_pct = float(m.group(1)) if m else None
    return {"major": holders("cTB713_1"), "others": holders("cTB713_2") + holders("cTB713_3"),
            "major_total": major_total, "float": float_pct}


def _box(key: str) -> dict | None:
    raw = db.kv_get(key)
    if not raw:
        return None
    try:
        box = json.loads(raw)
    except ValueError:
        return None
    return box if box.get("v") == _VERSION else None


def _through_cache(key: str, ttl: float, fetch):
    """Fresh cache, else fetch, else whatever old copy exists."""
    box = _box(key)
    if box and time.time() - box["t"] < ttl:
        return box["data"]
    try:
        data = fetch()
    except Exception as e:  # noqa: BLE001 - network or layout problem
        if box:
            log.warning("refresh failed for %s, using the old copy: %s", key, e)
            return box["data"]
        raise
    db.kv_set(key, json.dumps({"v": _VERSION, "t": time.time(), "data": data}, ensure_ascii=False))
    return data


_wise = threading.Semaphore(3)  # at most 3 requests at a time to the source


def ownership(code: str) -> dict:
    def fetch() -> dict:
        with _wise:
            r = _http().get(WISE_URL, params={"cmp_cd": code}, timeout=20)
            time.sleep(0.15)
        r.raise_for_status()
        r.encoding = "utf-8"
        data = parse_ownership(r.text)
        if not data["major"] and not data["others"]:
            raise ValueError(f"no shareholder table for {code}")
        return data

    return _through_cache(f"own:{code}", OWN_TTL, fetch)


_caps_lock = threading.Lock()


def caps() -> dict[str, dict]:
    """{code: {"name", "cap"}} for every member (won, common shares)."""
    def fetch() -> dict:
        want = set(GROUP_OF)
        out: dict[str, dict] = {}
        for market, pages in (("KOSPI", 10), ("KOSDAQ", 5)):
            for page in range(1, pages + 1):
                r = _http().get(f"{NAVER_API}/{market}", params={"page": page, "pageSize": 100}, timeout=20)
                r.raise_for_status()
                stocks = r.json().get("stocks") or []
                for s in stocks:
                    if s.get("itemCode") in want:
                        out[s["itemCode"]] = {"name": s["stockName"], "cap": _num(s.get("marketValue")) * 1e8}
                if not stocks or not (want - set(out)):
                    break
                time.sleep(0.1)
        if len(out) < len(want) * 0.7:
            raise ValueError("market-cap list looks incomplete")
        return out

    with _caps_lock:
        return _through_cache("groups:caps", CAPS_TTL, fetch)


# ------------------------------------------------------------------------------------ analysis

def _kind(name: str) -> str:
    if name.startswith("국민연금"):
        return "institution"
    if any(w in name for w in _FOUNDATION):
        return "foundation"
    if re.search(r"\b(co|ltd|inc|corp|corporation|holdings|partners|llc|llp|pte|limited|company)\b", name, re.I):
        return "company"
    if re.fullmatch(r"[가-힣]{2,3}", name) or re.fullmatch(r"[A-Za-z][a-z]*( [A-Z][A-Za-z]*)+|[A-Z]+( [A-Z]+)+", name):
        return "person"
    return "company"


def _via(co: dict, codes: list[str], market: dict[str, dict]) -> dict | None:
    """The unlisted or outside company that is the largest holder of ``co``, with its largest listed owner if known."""
    top = max(co["holders"], key=lambda h: h["pct"], default=None)
    if not top or top["kind"] != "company" or top["pct"] < max(5, co["person"]):
        return None
    if top["name"] in ALIASES or any(top["name"] == m["name"] for m in market.values()):
        return None  # a listed affiliate whose own shareholder table could not be loaded
    owner, pct = next(((o, p) for o, p in UNLISTED.get(top["name"], []) if o in codes), (None, None))
    return {"name": top["name"], "pct": top["pct"], "owner": owner, "owner_pct": pct}


def _chain(names: list[str], codes: list[str]) -> list[dict]:
    """The unlisted companies to draw: ``names`` and the unlisted owners above them."""
    out: dict[str, dict] = {}
    for name in names:
        while name and name not in out:
            known = [(o, p) for o, p in UNLISTED.get(name, []) if o in codes or o in UNLISTED or o == PEOPLE]
            owner, pct = known[0] if known else (None, None)
            out[name] = {"name": name, "owner": owner, "pct": pct,
                         "others": [{"code": o, "pct": p} for o, p in known[1:] if o in codes]}
            name = owner if owner in UNLISTED else None
    return list(out.values())


def analyze(group: str, market: dict[str, dict], owners: dict[str, dict]) -> dict:
    """Combine market caps and shareholder tables into the group's structure. Pure function."""
    g = GROUPS[group]
    codes = [c for c in g["members"] if c in market and c in owners]
    by_name = {market[c]["name"]: c for c in codes} | {k: v for k, v in ALIASES.items() if v in codes}
    idx = {c: i for i, c in enumerate(codes)}
    n = len(codes)
    stakes = np.zeros((n, n))  # stakes[owned, owner]
    direct = np.zeros(n)
    between = {name: i for i, name in enumerate(UNLISTED)}
    via_stakes = np.zeros((n, len(between)))  # via_stakes[owned, unlisted owner]
    companies = {}
    people: dict[str, float] = {}

    for c in codes:
        own = owners[c]
        i = idx[c]
        person = foundation = affiliate = 0.0
        holders = []
        for h in own["major"]:
            h = h | {"name": UNLISTED_ALIASES.get(h["name"], h["name"])}
            code = by_name.get(h["name"])
            kind = "listed" if code and code != c else "self" if code == c else _kind(h["name"])
            pct = h["pct"] or 0.0
            if kind == "listed":
                stakes[i, idx[code]] += pct / 100
            elif kind == "person":
                person += pct
                people[h["name"]] = people.get(h["name"], 0.0) + pct / 100 * market[c]["cap"]
            elif kind == "foundation":
                foundation += pct
            elif kind == "company":
                affiliate += pct
                if h["name"] in between:
                    via_stakes[i, between[h["name"]]] += pct / 100
            if pct >= 0.1:
                holders.append({"name": market[code]["name"] if code else h["name"], "code": code,
                                "pct": pct, "kind": kind})
        direct[i] = person / 100
        holders.sort(key=lambda h: -h["pct"])
        nps = next((h["pct"] for h in own["others"] + own["major"] if h["name"].startswith("국민연금")), None)
        companies[c] = {
            "code": c, "symbol": f"{c}.{'KQ' if c in KOSDAQ else 'KS'}", "name": market[c]["name"],
            "cap": market[c]["cap"], "holders": holders[:8], "control": own["major_total"], "float": own["float"],
            "person": round(person, 2), "foundation": round(foundation, 2), "unlisted": round(affiliate, 2), "nps": nps,
        }

    cap = np.array([market[c]["cap"] for c in codes], dtype=float)
    # who stands behind the unlisted companies, following chains of them
    up = np.zeros((len(between), len(between)))
    up_listed = np.zeros((len(between), n))
    up_people = np.zeros(len(between))
    for name, holders_above in UNLISTED.items():
        for owner, pct in holders_above:
            if owner == PEOPLE:
                up_people[between[name]] = pct / 100
            elif owner in between:
                up[between[name], between[owner]] = pct / 100
            elif owner in idx:
                up_listed[between[name], idx[owner]] = pct / 100
    through = via_stakes @ np.linalg.inv(np.eye(len(between)) - up)
    economic = stakes + through @ up_listed  # stakes between listed companies, direct and via unlisted ones
    look = np.linalg.solve(np.eye(n) - economic, direct + through @ up_people) if n else direct
    held_value = economic * cap[:, None]  # value of the stake in row held by column
    listed_value = held_value.sum(axis=0)
    parent = {}
    for c in codes:
        i = idx[c]
        co = companies[c]
        j = int(np.argmax(stakes[i])) if n else 0
        parent[c] = codes[j] if n and stakes[i, j] >= 0.05 and c != g["root"] else None
        co["parent"] = parent[c]
        co["via"] = None if parent[c] or c == g["root"] else _via(co, codes, market)
        co["look_through"] = round(float(look[i]) * 100, 2)
        co["listed_stakes"] = round(float(listed_value[i]))
        co["listed_ratio"] = round(float(listed_value[i] / cap[i]), 4) if cap[i] else None
        co["holds"] = sorted(
            ({"code": o, "name": market[o]["name"], "pct": round(float(economic[idx[o], i]) * 100, 2),
              "value": round(float(held_value[idx[o], i]))} for o in codes if economic[idx[o], i] > 0),
            key=lambda x: -x["value"])

    for c in codes:  # layer in the diagram: 1 for a top company, +1 per listed parent
        level, cur, seen = 1, c, {c}
        while parent[cur] and parent[cur] not in seen:
            cur = parent[cur]
            seen.add(cur)
            level += 1
        companies[c]["level"] = level

    edges = [{"from": o["code"], "to": c, "pct": round(float(stakes[idx[c], idx[o["code"]]]) * 100, 2)}
             for c in codes for o in companies.values() if stakes[idx[c], idx[o["code"]]] > 0]
    total = float(cap.sum())
    top = max(people, key=people.get) if people else None
    return {
        "id": group, "name": g["name"], "root": g["root"], "companies": [companies[c] for c in codes],
        "edges": edges, "unlisted": _chain([c["via"]["name"] for c in companies.values() if c["via"]], codes),
        "loops": find_loops(codes, stakes), "missing": [c for c in g["members"] if c not in codes],
        "total_cap": total,
        "double_counted": round(float(held_value.sum()) / total, 4) if total else None,
        "head": top if top and people[top] / total >= 0.002 else None,
        "family_direct": round(float(direct @ cap) / total * 100, 2) if total else None,
        "family_look_through": round(float(look @ cap) / total * 100, 2) if total else None,
        "control": round(sum((companies[c]["control"] or 0) * companies[c]["cap"] for c in codes) / total, 2) if total else None,
    }


def find_loops(codes: list[str], stakes: np.ndarray, min_stake: float = 0.01) -> list[list[str]]:
    """Circular holdings (A owns B owns C owns A), each listed once, starting at its first code."""
    n = len(codes)
    owns = {i: [k for k in range(n) if k != i and stakes[k, i] >= min_stake] for i in range(n)}
    out: list[list[str]] = []

    def walk(start: int, path: list[int]) -> None:
        for k in owns[path[-1]]:
            if k == start:
                out.append([codes[p] for p in path])
            elif k > start and k not in path and len(path) < 5:
                walk(start, path + [k])

    for i in range(n):
        walk(i, [i])
    return out


def get(group: str) -> dict:
    market = caps()
    codes = [c for c in GROUPS[group]["members"] if c in market]

    def load(c: str):
        try:
            return ownership(c)
        except Exception as e:  # noqa: BLE001
            log.warning("ownership failed for %s: %s", c, e)
            return None

    with ThreadPoolExecutor(max_workers=3) as ex:
        owners = {c: o for c, o in zip(codes, ex.map(load, codes)) if o}
    if not owners:
        raise RuntimeError("지분 정보를 가져오지 못했습니다.")
    return analyze(group, market, owners)


_loading = threading.Lock()


def _ready(group: str) -> bool:
    return all(_box(f"own:{c}") for c in GROUPS[group]["members"])


def _load_all() -> None:
    if not _loading.acquire(blocking=False):
        return
    try:
        for g in GROUPS:
            get(g)
    except Exception as e:  # noqa: BLE001
        log.warning("loading group structures failed: %s", e)
    finally:
        _loading.release()


def overview() -> dict:
    """Headline numbers per group; groups not loaded yet are fetched in the background."""
    rows, waiting = [], False
    for g, v in GROUPS.items():
        if not _box("groups:caps") or not _ready(g):
            waiting = True
            rows.append({"id": g, "name": v["name"], "ready": False})
            continue
        d = get(g)
        root = next((c for c in d["companies"] if c["code"] == d["root"]), None)
        rows.append({k: d[k] for k in ("id", "name", "total_cap", "double_counted", "head", "family_direct",
                                       "family_look_through", "control")}
                    | {"ready": True, "listed": len(d["companies"]), "loops": len(d["loops"]),
                       "root": root and {k: root[k] for k in ("code", "symbol", "name", "cap", "listed_stakes", "listed_ratio")}})
    if waiting and not _loading.locked():
        threading.Thread(target=_load_all, name="groups", daemon=True).start()
    return {"groups": rows, "loading": waiting}


# ------------------------------------------------------------------------------- risk signals

def signals(code: str, structure: dict | None, own: dict | None) -> list[dict]:
    """Korean-market warning signs for one company: ``status`` is "ok" or "warn". Pure function."""
    from .splitoffs import CASES

    out: list[dict] = []

    def add(key: str, title: str, warn: bool, value: str, why: str) -> None:
        out.append({"key": key, "title": title, "status": "warn" if warn else "ok", "value": value, "why": why})

    as_parent = [c for c in CASES if c.kind == "physical" and c.parent.startswith(code)]
    as_child = [c for c in CASES if c.kind == "physical" and c.child and c.child.startswith(code)]
    if as_parent or as_child:
        names = ", ".join(f"{c.child_name}({c.announced[:4]}{', 상장' if c.listed else ', 비상장'})" for c in as_parent)
        value = f"떼어낸 사업: {names}" if as_parent else f"모회사에서 분할 후 {as_child[0].listed[:4]}년 상장"
        add("split", "물적분할 이력", True, value,
            "핵심 사업을 100% 자회사로 떼어내 상장하면, 기존 주주는 새 주식을 받지 못하고 그 사업에서 갖는 몫도 줄어들 수 있어요.")

    co = next((c for c in structure["companies"] if c["code"] == code), None) if structure else None
    if co and structure:
        names = {c["code"]: c["name"] for c in structure["companies"]}
        parent = co["parent"]
        pct = next((h["pct"] for h in co["holders"] if h["code"] == parent), 0.0) if parent else 0.0
        value = f"{names[parent]} · {pct:.1f}% 보유" if parent else "없음"
        via = co["via"]
        if via and via["owner"]:
            pct = via["pct"] * via["owner_pct"] / 100
            value = f"{names[via['owner']]} · {pct:.1f}% 보유 ({via['name']} 경유)"
        elif via:
            value = f"확인 안 됨 · 최대주주 {via['name']} {via['pct']:.1f}%"
        add("duplicate", "상장 모회사", pct >= 20, value,
            "모회사와 자회사가 함께 상장되면 같은 이익이 두 번 거래되고, 두 회사 주주의 이해가 엇갈릴 수 있어요.")
        ratio = co["listed_ratio"] or 0.0
        add("holding", "상장 계열사 지분", ratio >= 0.5, f"시가총액의 {ratio * 100:.0f}%",
            "가진 상장 지분에 비해 시가총액이 작으면 지주사 할인을 받고 있다는 뜻이에요. 싸 보여도 오래 이어질 수 있어요.")
        gap = (co["control"] or 0.0) - co["look_through"]
        if structure["head"]:
            add("gap", "소유와 지배의 차이", gap >= 20,
                f"지배 {co['control'] or 0:.1f}% · 실질 {co['look_through']:.1f}%",
                "총수 쪽이 실제 가진 몫보다 훨씬 큰 의결권을 쓰면, 일반주주와 이해가 갈릴 여지가 커요.")
        loops = [loop for loop in structure["loops"] if code in loop]
        if loops:
            add("loop", "순환출자", True, " → ".join(names[c] for c in loops[0] + loops[0][:1]),
                "계열사끼리 고리 모양으로 지분을 갖고 있어, 적은 지분으로 그룹 전체를 지배하는 구조예요.")
    if own and own.get("float") is not None:
        add("float", "유동주식 비율", own["float"] < 30, f"{own['float']:.1f}%",
            "시장에서 실제로 거래되는 주식이 적으면 일반주주의 목소리가 작고 주가 변동도 커지기 쉬워요.")
    return out


def risk(symbol: str) -> dict | None:
    """Signals for a Korean symbol such as "005930.KS"; None for other markets."""
    m = re.fullmatch(r"(\w{6})\.(KS|KQ)", symbol)
    if not m:
        return None
    code = m.group(1)
    group = GROUP_OF.get(code)
    structure = own = None
    try:
        own = ownership(code)
    except Exception as e:  # noqa: BLE001 - ETFs and preferred shares have no table
        log.info("no ownership for %s: %s", code, e)
    if group:
        try:
            structure = get(group)
        except Exception as e:  # noqa: BLE001
            log.warning("group structure failed for %s: %s", group, e)
    if not own and not structure:
        return None
    return {"symbol": symbol, "group": group, "group_name": GROUPS[group]["name"] if group else None,
            "signals": signals(code, structure, own)}
