"""What Korean companies promise in their value-up plans (KIND "기업가치 제고 계획" filings).

The plan is free text the company wrote, next to a few boxes about its dividends. The text is kept as
filed, line by line; the targets are read from it when they are asked for (see ``targets``).
"""

from __future__ import annotations

import html as H
import re
import time
from dataclasses import dataclass
from datetime import date, timedelta

from . import kind_filings, kr_cancel, kr_finance, kr_returns, kr_screen, refresh

FIRST_YEAR = 2024  # the programme began in May 2024


def parse_list(page: str) -> list[dict]:
    """[{"code5", "id", "day", "title", "fix"}] without mere announcements that a plan will come."""
    out = []
    for row in page.split("<tr")[1:]:
        m = kind_filings.ROW.search(row)
        if m and "예고" not in m[3]:
            title = re.sub(r"\s+", " ", H.unescape(m[3])).strip()
            out.append({"code5": m[1], "id": m[2], "day": kind_filings.day_of(m[2]), "title": title, "fix": "[정정]" in row})
    return out


def _is_form(title: str) -> bool:
    return "제고 계획(자율공시)" in re.sub(r"\s+", " ", title)


def _lines(cell: str) -> str:
    text = H.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<br[^>]*>|</p>|</div>", "\n", re.sub(r"\s+", " ", cell))))
    return "\n".join(x for x in (re.sub(r"\s+", " ", line).strip() for line in text.split("\n")) if x)


def _percent(text: str) -> float | None:
    m = re.fullmatch(r"(-?[\d,]+(?:\.\d+)?)\s*%?", text.strip())
    return float(m[1].replace(",", "")) / 100 if m else None


def parse_document(page: str) -> dict:
    """``text`` and ``notes`` with their line breaks. ``high_dividend``: what the company says about the
    tax rule for generous payers, None in forms from before that rule."""
    out: dict = {"name": "", "text": "", "notes": "", "pbr_plan": "", "high_dividend": None, "payout": None, "growth": None}
    page = re.sub(r"<(script|style).*?</\1>", "", page, flags=re.S)
    for row in re.findall(r"<tr.*?</tr>", page, re.S):
        cells = re.findall(r"<t[dh].*?</t[dh]>", row, re.S)
        if len(cells) != 2:  # a corrected filing opens with a table of three columns
            continue
        label, value = re.sub(r"\s+", "", _lines(cells[0])), _lines(cells[1])
        if "계획서명칭" in label:
            out["name"] = value
        elif "주요내용" in label:
            out["text"] = value
        elif "PBR개선계획" in label:
            out["pbr_plan"] = value
        elif "투자판단과관련한중요사항" in label:
            out["notes"] = value
        elif "고배당기업여부" in label:
            out["high_dividend"] = value == "해당" if value in ("해당", "미해당") else None
        elif "배당성향(%)" in label:
            out["payout"] = _percent(value)
        elif "증가율(%)" in label:
            out["growth"] = _percent(value)
    if not out["text"]:
        raise ValueError("no text of the plan")
    return out


def _fetch_filing(filing: dict) -> dict:
    versions, page = kind_filings.document(filing["id"], _is_form)
    try:
        return {"chain": versions[0], "last": versions[-1], **parse_document(page)}
    except ValueError as e:
        raise kind_filings.Unusual(versions) from e


KIND = kind_filings.Kind("kvl:", "kvd:", 1, FIRST_YEAR,
                         lambda y: kind_filings.read_list("기업가치 제고 계획", y, parse_list), lambda f: _fetch_filing(f))


# --- reading targets out of the text -------------------------------------------------------------

_MARK = r"(?:[-–•·ㆍ○●□■▶►◆◇ㅇ※*√✓]|[①-⑳]|\(\d{1,2}\)|\[|<|\d{1,2}[.)](?!\d)|[가-하]\.|[ⅠⅡⅢⅣⅤ])"
_CUT = re.compile(rf"(?<!^)\s(?={_MARK}\s*\S)|(?<=[다요]\.)\s|\s(?=\((?:목표|이행|실적|기존|변경|현황)\))|\s/\s")
_PAST_HEAD = re.compile(r"이행\s*(현황|실적|평가|점검|사항|내역)|현황\s*(진단|분석)|진단|추진\s*(실적|현황)|목표\s*(초과\s*)?달성\s*(현황|여부)|초과\s*달성|재무\s*(실적|성과)|핵심\s*지표\s*현황|달성\s*현황")
_COMPANY_HEAD = re.compile(r"가칭|자회사|계열사|^\S*\s*(\(주\)|㈜|주식회사)\s*\S+$")  # what follows is about another company
_GOAL_HEAD = re.compile(r"목표|계획\s*수립|향후\s*계획|제고\s*계획\s*(\((?!.*기준)|(의\s*)?기본\s*방향|$)|Value-?up|정책|Target|추진\s*(계획|방향|전략)", re.I)
_HEAD = re.compile(rf"^(?:\d{{1,2}}[.)](?!\d)|[ⅠⅡⅢⅣⅤ]|□|■|○|▶|<|\[|【|[가-하]\.|\(\d\))")
_PAST = re.compile(r"조기\s*달성|초과\s*달성|달성\s*(완료|함|했|하였|\()|기록|완료|하락|개선\s*(추세|중)|\((이행|실적|현황|기존)\)|(이행|실적|현황|이행\s*평가)\s*[:：]|과거|에서\s*'?\d{2,4}\s*년|기제시|대비\s*(저|고)평가|였|했다|됐")
_WANT = re.compile(r"목표|지향|target|유지|추진|이상|이내|까지|상향|추구|확보|수준|달성|최소|환원율\s*:|확대", re.I)
_OTHER = re.compile(r"spread|스프레드|COE|Peer|업종|동종|경쟁사|가칭|자회사|검토|초과\s*시|경우|달성\s*시|충족\s*시|\d\s*(?:%|배)[^→]*→|준수율", re.I)
# words that make a target another measure than ours, and what to call it
_BASES = [("별도", "별도"), ("누적", "누적"), (r"\d\s*(개\s*)?년?\s*[도간]?\s*\)?\s*평균|평균\s*(ROE|PBR|배당|총?\s*주주\s*환원)", "여러 해 평균"), ("조정", "조정 이익"), ("잉여|FCF|영업현금", "현금흐름"),
          (r"비경상|일회성|특별(?!\s*배당)|경상|제외", "일회성 제외")]
_NAMES = {
    "roe": r"(?<![A-Za-z])ROE(?![A-Za-z-])|자기자본\s*이익률",
    "payout": r"(?<!총)배당\s*성향",
    "return": r"주주\s*환원\s*(?:율|성향|비율)",
    "pbr": r"(?<![A-Za-z])PBR",
}
_STOP = re.compile("|".join(_NAMES.values()) + r"|부채비율|이익률|매출|DPS|주당|자사주|자기주식|CET1|보통주자본|ROIC|DOE|TSR|시가배당|(?<!환원)(?<!정규직 )비율")
# a target that is changed: what an earlier filing said no longer stands, readable or not
_RAISED = re.compile(r"목표\s*(를|치를?|치)?\s*(상향|재설정|수정|변경|강화)|(상향|하향)\s*(조정|변경)|(으로|로)\s*(상향|재설정|변경)")
_DATED = re.compile(r"((?:20)?\d\d)[.\s]+(\d{1,2})[.\s]+(\d{1,2})[.\s]*(?:공시|제출)?\s*기준")
_N = r"(\d{1,3}(?:\.\d+)?)"


@dataclass
class Item:
    part: str
    past: bool  # stands in a part about the past
    base: str | None  # basis named by the heading above it
    year: int | None  # year named by the heading above it
    dated: tuple[int, int, int] | None  # the part repeats what was filed that day


_ONE = r"\d{1,3}(?:\.\d+)?\s*(?:%|배)(?:\s*(?:이상|수준))?"
# "ROE : '24~'26년 8%, '27년 이후 10%" and "주주환원율 연결기준 40% & 별도기준 50%"
_TWO = re.compile(rf"(?P<name>.*?(?:{'|'.join(_NAMES.values())})\s*:?\s*)(?P<a>'?\d\d(?:\d\d)?년?\s*~\s*'?\d\d(?:\d\d)?년\s*{_ONE}|(?:연결|별도)\s*기준\s*{_ONE})"
                  rf"\s*[,&/]\s*(?P<b>'?\d\d(?:\d\d)?년\s*(?:이후|부터|까지)?\s*{_ONE}|(?:연결|별도)\s*기준\s*{_ONE})(?P<rest>[^%]*|\s*\(.*\))", re.I)


def _aims(part: str) -> list[str]:
    """A sentence that gives one measure two aims as two sentences; of a result and then an aim, the aim."""
    if (m := _TWO.fullmatch(part)) and not re.search(rf"달성|{_PAST.pattern}", part):
        return [m["name"] + m["a"], m["name"] + m["b"] + m["rest"]]
    done, comma, aim = part.rpartition(", ")
    if comma and re.search(rf"달성$|{_PAST.pattern}", done) and re.search(r"목표\s*\d", aim) and any(re.search(n, aim) for n in _NAMES.values()):
        return [aim]
    return [part]


def _items(text: str) -> list[Item]:
    for a, b in ((r"[`’‘´＇]", "'"), (r"[∼〜～]", "~"), ("％", "%"), (r"(환원율)\s*\(TSR\)", r"\1")):
        text = re.sub(a, b, text)
    lines: list[str] = []
    before = ""
    for line in text.split("\n"):
        # some filings break long lines: what starts without a mark goes on with the line before, and so
        # does a remark on the basis of the number above it
        if lines and re.match(r"\([^)]*(별도|연결|평균|조정|기준)[^)]*\)?$", line) or len(before) > 30 and not re.match(rf"{_MARK}|20\d\d|'\d\d", line) and not re.search(r"[.:]$", lines[-1]) \
                and not _DATED.match(line):
            lines[-1] += " " + line
        else:
            lines.append(line)
        before = line
    out: list[Item] = []
    past, other, base, year, dated = False, False, None, None, None
    for part in (a.strip() for line in lines for whole in (_aims(line) if _TWO.fullmatch(line) else [line])
                 for p in _CUT.split(whole) for a in _aims(p.strip())):
        if not part:
            continue
        if _HEAD.match(part) or re.match(r"\*.*기준\)?$", part) or (len(part) < 25 and not re.search(r"\d\s*(%|배)", part)):
            head = part[:45]
            if not part.startswith(":"):
                base = _basis(head) if "기준" in head and not re.search(r"\d\s*(%|배)", part) else None
                aims = re.search(r"까지|[~-]\s*(20|')\d\d|Target|년\s*(중기|중장기|재무)?\s*목표", head) and not re.search(r"수정|이행|\d\s*(%|배)", head)
                year = max(_years(head), default=None) if aims else None
                other = bool(_COMPANY_HEAD.search(head)) and not re.search(r"\d\s*(%|배)", part)
            if m := _DATED.search(head):
                dated = (int(m[1]) % 100, int(m[2]), int(m[3]))
            elif re.match(r"\d{1,2}[.)](?!\d)|[ⅠⅡⅢⅣⅤ□■]", part):
                dated = None
            if _PAST_HEAD.search(head) and not re.search(r"목표\s*(및|/)", head):
                past = True
            elif _GOAL_HEAD.search(head):
                past = False
        if not other:
            out.append(Item(part, past and not re.match(rf"{_MARK}?\s*\(?목표", part), base, year, dated))
    for item, after in zip(out, out[1:]):  # "- 별도 당기순이익 기준 30% 이상" below the number it is about
        if re.match(r"[-*※·]\s*\(?별도\s*(재무제표|당기순이익)", after.part) and not any(re.search(n, after.part) for n in _NAMES.values()):
            item.base = item.base or "별도"
    last = max((i.dated for i in out if i.dated), default=None)
    return [i for i in out if not i.dated or i.dated == last]  # of several versions the latest


def _basis(words: str) -> str | None:
    return next((name for pattern, name in _BASES if re.search(pattern, words)), None)


def _years(part: str) -> list[int]:
    """Years a sentence aims at; the year something starts or was filed is none."""
    part = re.sub(r"\((20\d\d|'\d\d)[^)]*(공시|기준)\)|(20|')\d\d\s*년?\s*(부터|결산부터)", "", part)
    found = [int(y) for y in re.findall(r"(?<![\d,.])(20[2-4]\d)(?![\d,])", part)]
    found += [2000 + int(y) for y in re.findall(r"(?:'|FY\s?'?)(\d\d)(?!\d)", part)]
    found += [2000 + int(y) for y in re.findall(r"(?:'|FY\s?'?|20)\d\d\s*년?\s*[~-]\s*'?(\d\d)(?=\s*년|\b)(?!\s*%)", part)]
    return sorted({y for y in found if 2020 <= y <= 2040})


def targets(text: str, filed: int) -> list[dict]:
    """[{"metric", "low", "high", "limit", "year", "basis", "quote"}]: numbers the company names as its
    aim. Doubtful sentences are left out, the reader has the full text. Pure function."""
    return _read(text, filed)[0]


def _read(text: str, filed: int) -> tuple[list[dict], set[str]]:
    """The targets, and the metrics that were spoken of without being clear: different numbers that cannot
    be told apart, or a target changed in a sentence we do not read."""
    out: list[dict] = []
    unclear: set[str] = set()
    old: list[dict] = []
    for item in _items(text):
        part, base = item.part, item.base
        ahead = max(_years(part), default=0) > filed
        if _RAISED.search(part):
            unclear |= {m for m, names in _NAMES.items() if re.search(names, part)}
        gone = _PAST.search(part)
        if gone and ahead and re.fullmatch(r"달성\s*\(", gone[0]):
            gone = None  # "2030년까지 12% 달성(연결)"
        other = _OTHER.search(part)
        if other and other[0] == "Peer" and "상회하는" in part:
            other = None
        if "→" in part and not ahead and not re.search("목표|지향|이상|유지|추진|까지", part):
            continue  # "이익 증가 → ROE 10% 달성"
        if gone or other or (item.past and not ahead):
            continue  # what lies after the filing cannot be a result, wherever it stands
        for metric, names in _NAMES.items():
            said = list(re.finditer(names, part))
            if not said:
                continue
            # "ROE 향상: 2030년까지 ROE 12%": the one followed by the number
            name = next((a for a, b in zip(said, said[1:]) if re.search(r"\d\s*(%|배)", part[a.end():b.start()])), said[-1])
            unit = r"\s*배" if metric == "pbr" else r"\s*%(?!\s*[pP])"
            if len(said) > 1 and len(re.findall(rf"\d{unit}", part)) > 1:
                continue  # two aims in one sentence: whose year and basis is whose?
            after = part[name.end():]
            stop = _STOP.search(after)
            after = re.sub(r"(별도|연결)(\s*기준)?\s*$", "", after[:stop.start()]) if stop else after
            after = after[:60]
            clause = part[max(0, name.start() - 40):name.end()] + after
            years = _years(clause)
            if years and max(years) < filed:
                continue
            span = rf"{_N}\s*(?:%|배)?\s*[~-]\s*{_N}{unit}"
            found = re.findall(span, after) or [(v, v) for v in re.findall(rf"{_N}{unit}", after)]
            tail = re.search(rf"(?:{span}|{_N}{unit})(.{{0,8}})", after)
            if not found and metric in ("payout", "return"):  # "40% 이상의 배당성향"
                before = re.search(rf"(?:{_N}\s*%?\s*[~-]\s*)?{_N}\s*%\s*(이상|수준|이내)?\s*의?\s*(?:연결|별도|총)?\s*$", part[:name.start()])
                found, tail = ([(before[1] or before[2], before[2])], before) if before else ([], None)
            if len(found) != 1 or not tail:
                continue
            low, high = map(float, found[0])
            if "." in "".join(found[0]) and not (years and max(years) >= filed) \
                    and (not _WANT.search(part) or (part.endswith("달성") and not re.search("목표|이상", part))):
                continue  # a bare figure with decimals is a result, not an aim
            if high < low or (metric != "pbr" and high > 100):
                continue
            scale = 1 if metric == "pbr" else 100
            limit = (re.search(r"이상|이내|이하|수준", tail[0]) or [""])[0]
            # "배당성향 최대 40%", "최대 배당성향 40%", "최소 25%의 배당성향"
            lead = part[:tail.start()] if tail.string != after else after[:tail.start()]
            bound = re.search(r"(최대|최소)\s*(?:약\s*)?$", lead) or \
                re.search(r"(최대|최소)\s*(?:(?:연결|별도|총)\s*(?:기준\s*)?)?$", part[:name.start()])
            if bound and re.search(r"(업계|역대|사상|국내|동종)\s*$", bound.string[:bound.start()]):
                bound = None  # "the largest ever"
            if bound and limit in ("", "수준"):
                limit = "이내" if bound[1] == "최대" else "이상"
            # with one measure in the sentence, all of it speaks of that measure
            alone = not any(re.search(other, part) for m, other in _NAMES.items() if m != metric)
            basis = _basis(part if alone else clause) or base
            if not years and len(_years(part)) == 1:
                years = _years(part)
            if not years and item.year and item.year >= filed:
                years = [item.year]
            (old if item.dated else out).append({"metric": metric, "low": round(low / scale, 5), "high": round(high / scale, 5), "limit": limit,
                        "year": max(years) if years else None, "basis": basis, "quote": _quote(part)})
    out += [t for t in old if t["metric"] not in {x["metric"] for x in out}]
    # the same number said twice counts once; three different ones cannot be told apart
    seen: dict[str, dict[tuple, dict]] = {}
    for t in out:
        same = seen.setdefault(t["metric"], {}).setdefault((t["low"], t["high"]), t)
        if t["year"] and not same["year"]:
            seen[t["metric"]][(t["low"], t["high"])] = t
    many = {m for m, found in seen.items() if len(found) >= 3}
    return [t for m, found in seen.items() if m not in many for t in found.values()], unclear | many


def _quote(part: str) -> str:
    return re.sub(r"^(\d{1,2}[.)](?!\d)\s*|[①-⑳]\s*|[^\w('\"\[<]+)+", "", part)


def cancel_promise(text: str, filed: int = 0) -> str | None:
    """The first sentence that promises to cancel shares, with a number or all of them."""
    items = _items(text)
    for i, item in enumerate(items):
        part, past = item.part, item.past or 0 < max(_years(item.part), default=9999) < filed
        # a share of income to be returned is no number of the cancellation
        own = re.sub(r"(TSR|환원율)((?!자사주|자기주식)[^\d]){0,14}\d+(\.\d+)?\s*%", "", part)
        own = re.sub(r"(순이익|배당금|재원|차익|대금|FCF|현금흐름|성향|CET1|비중)[^\d]{0,14}\d+(\.\d+)?(\s*%?\s*[~-]\s*\d+)?\s*%|\d+\s*%\s*(목표|지향)", "", own)
        if "소각" in part and not past and not _PAST.search(part) and not re.search(r"검토|(저평가|합병)\s*시", part) and not re.search(r"(달성|진행|시행|이행)$|실시\s*(\(|$)|RCPS|상환전환|우선주\s*(상환|소각)", part) \
                and re.search(r"\d\s*(만\s*)?(주|원|%)|\d\s*억|\d\s*조|전량|전부|절반|보유\s*(중인\s*)?(자사주|자기주식)\s*소각", own):
            if i and not re.search(r"주식|자사주|주\b", part):  # the line before says whose
                part = items[i - 1].part + " " + part
            if re.search(r"(또는|및|하고)$", part) and i + 1 < len(items):
                part += " " + _quote(items[i + 1].part)
            return _quote(part)
    return None


# --- next to what happened ------------------------------------------------------------------------

def kind_of(filing: dict) -> str:
    """"plan", or a filing that leans on an earlier plan: "progress" (a report on it), "restated" (filed
    again for the dividend tax rule), "short" (the tax rule allows a few lines instead of a plan)."""
    title = filing["title"] + " " + filing.get("name", "")
    if "이행" in title and not re.search(r"이행\s*(현황)?\s*(및|,|&)\s*.*계획", title):
        return "progress"
    notes = re.sub(r"\s", "", filing.get("notes", ""))
    if "재공시" in title or re.search(r"재공시(합니다|하는|함|입니다|건)", notes) or re.search(r"(기존|공시한|공시하였던)[^.]{0,40}(동일합니다|변동사항(은|이)?없)", notes):
        return "restated"
    return "short" if "첨부없이" in notes else "plan"


def promise(filings: list[dict]) -> dict | None:
    """What stands of a company's filings, newest first and corrections already merged. A new plan
    replaces the old one altogether; the other kinds only add to what was filed since the last plan. Pure
    function."""
    if not filings:
        return None
    top = filings[0]
    plan = next((i for i, f in enumerate(filings) if kind_of(f) == "plan"), len(filings) - 1)
    out: dict = {"filing": _ref(top), "high_dividend": top["high_dividend"], "targets": [], "cancel": None}
    have: set[str] = set()
    # a report corrected lately says more than one filed after the first version
    for f in sorted(filings[:plan + 1], key=lambda f: f.get("corrected") or f["day"], reverse=True):
        found, unclear = _read(f["text"], int(f["day"][:4]))
        out["targets"] += [t | {"filing": _ref(f)} for t in found if t["metric"] not in have]
        have |= {t["metric"] for t in found} | unclear
        if quote := cancel_promise(f["text"], int(f["day"][:4])):
            # a report repeats what was promised with the plan before it: count from the first time
            out["cancel"] = (out["cancel"] or {"quote": quote, "filing": _ref(f)}) | {"since": min(f["day"], (out["cancel"] or {"since": f["day"]})["since"])}
    return out


def _ref(f: dict) -> dict:
    return {"id": f["id"], "day": f["day"], "corrected": f.get("corrected"), "kind": kind_of(f)}


def merge(filings: list[dict]) -> dict[str, list[dict]]:
    """{company: filings, newest first}, a corrected filing only as last corrected but
    in the place of the first: correcting an old plan does not make it the current one. Pure function."""
    last: dict[str, dict] = {}
    for f in sorted((f for f in filings if f.get("chain")), key=lambda f: f["id"]):
        first = last.get(f["chain"])
        # the first one may lie before the lists; the number of its document holds the day too
        day = first["day"] if first else kind_filings.day_of(f["chain"]) if f.get("fix") else f["day"]
        last[f["chain"]] = f | {"day": day, "corrected": f["day"] if first or f.get("fix") else None}
    out: dict[str, list[dict]] = {}
    for f in sorted(last.values(), key=lambda f: (f["day"], f["id"]), reverse=True):
        if not f.get("unread"):
            out.setdefault(f["code5"], []).append(f)
    return out


def results(periods: list[dict], returns: dict[int, tuple[float, float]], filed: dict[int, float] | None = None) -> list[dict]:
    """[{"year", "roe", "payout", "return", "loss"}] of the reported fiscal years, as fractions of the net
    income of the parent's shareholders. ``returns``: {year: (buybacks, dividends)};
    ``filed``: {year: payout ratio as the company filed it}, used where the total is missing. Pure function."""
    out = []
    for r in periods:
        buyback, dividend = returns.get(r["year"], (0.0, 0.0))
        income = r.get("net_income")
        # with equity wiped out, return on equity loses its meaning
        sound = (r.get("bps") is None or r["bps"] > 0) and (r.get("debt_ratio") or 0) >= 0
        # KIND's table leaves out some companies: a dividend it does not show is unknown, not zero. The ratio in
        # the filing itself often divides by all income, minorities included, so it only fills in
        known = income is not None and income > 0 and (dividend > 0 or not r.get("dps"))
        payout = dividend / income if known and dividend else (filed or {}).get(r["year"], 0.0 if known else None) if income is None or income > 0 else None
        out.append({"year": r["year"], "roe": r["roe"] / 100 if sound and r.get("roe") is not None else None,
                    "payout": payout, "return": (buyback + dividend) / income if known else None,
                    "loss": income is not None and income <= 0})
    return out


def gap(target: dict, years: list[dict], pbr: float | None = None) -> float | None:
    """Latest result (for PBR: today's) less the lower end of the target; None where the two do not compare."""
    if target["basis"] or target["limit"] in ("이내", "이하"):
        return None
    actual = pbr if target["metric"] == "pbr" else years[-1].get(target["metric"]) if years else None
    return None if actual is None else actual - target["low"]


def price_to_book(price: float | None, fin: dict | None) -> float | None:
    """Today's price over the book value per share of the last quarter, as in the screener."""
    bps = ((fin or {}).get("recent") or {}).get("bps")
    return price / bps if price and bps and bps > 0 else None


def cancelled_since(day: str, company: dict | None, known: bool) -> dict | None:
    """{"count", "day", "ratio"} of the decisions since then, or shortly before: some decide first and
    write the plan around it; None while they are not all read.
    ``ratio`` is None when one of them is unknown. Pure function."""
    if not known or (company and company["pending"]):
        return None
    first = (date.fromisoformat(day) - timedelta(days=30)).isoformat()
    after = [e for e in (company or {}).get("events", []) if e["day"] >= first]
    left: float | None = 1.0
    for e in after:
        left = None if left is None or e["ratio"] is None else left * (1 - min(e["ratio"], 1.0))
    return {"count": len(after), "day": after[0]["day"] if after else None, "ratio": None if left is None else 1 - left}


_memo: tuple[float, dict] | None = None


def _all() -> dict:
    """Like ``overview``, with the filings themselves under "filings"."""
    global _memo
    if _memo and time.time() < _memo[0]:
        return _memo[1]
    today = date.today()
    span = kr_screen._span(today)
    st = kr_returns.status(*span, kr_screen.MARKETS)
    if not st["ready"]:
        return {"status": "loading", "error": st["error"]}
    data = kr_returns.load(*span, kr_screen.MARKETS)
    universe = kr_returns.select_universe(data["universe"], kr_screen.MARKETS)
    codes5 = {u["code"][:5] for u in universe}
    state = kind_filings.state(KIND, codes5, today)
    if state["years"] or state["todo"]:
        refresh.background("valueup", lambda: kind_filings.collect(KIND, codes5))
    failing = refresh.failing("valueup")
    filings = merge([f for f in state["known"].values() if f["code5"] in codes5])
    if not state["complete"] and not filings:
        return {"status": "loading", "error": "source" if failing else None}
    unread = {f["code5"] for f in state["unread"]}
    fin = kr_finance.cached([u["code"] for u in universe])
    cancelled = kr_cancel.overview()
    decisions = {c["code"]: c for c in cancelled.get("companies", [])}
    known = bool(cancelled.get("complete"))
    returns: dict[str, dict[int, list[float]]] = {}
    ratios: dict[str, dict[int, float]] = {}
    for e in data["treasury"]:
        returns.setdefault(e["kcode"], {}).setdefault(int(e["date"][:4]), [0.0, 0.0])[0] += e["amount"]
    for r in data["dividends"]:
        returns.setdefault(r["kcode"], {}).setdefault(r["year"], [0.0, 0.0])[1] += r["total"]
        if r.get("payout") and r["payout"] > 0:
            ratios.setdefault(r["kcode"], {})[r["year"]] = r["payout"] / 100
    companies = []
    for u in universe:
        k = u["code"][:5]
        said = promise(filings.get(k, []))
        if not said and k not in unread:
            continue
        periods = kr_screen._reported((fin.get(u["code"]) or {}).get("years") or [], today)
        years = results(periods if kr_screen._yearly(periods) else [], {y: tuple(v) for y, v in returns.get(k, {}).items()}, ratios.get(k))
        out = {"code": u["code"], "symbol": kr_cancel._symbol(u), "name": u["name"], "market": u["market"],
               "market_cap": u["market_cap"], "years": years, "pbr": price_to_book(u.get("price"), fin.get(u["code"])), "pending": k in unread or not state["complete"]}
        if said:
            said["targets"] = [t | {"gap": gap(t, years, out["pbr"])} for t in said["targets"]]
            if said["cancel"]:
                said["cancel"]["after"] = cancelled_since(said["cancel"]["since"], decisions.get(u["code"]), known)
        companies.append(out | (said or {"filing": None, "high_dividend": None, "targets": [], "cancel": None}))
    out = {"status": "ready", "refreshing": bool(state["years"] or state["todo"]) and not failing, "paused": failing,
           "left": len(state["unread"]), "none": len(universe) - len(companies) if state["complete"] else None, "priced_at": kr_returns.stored_at("universe"), "companies": companies, "filings": filings, "complete": state["complete"], "covered": {u["code"] for u in universe}}
    settled = state["complete"] and not state["unread"] and known and not cancelled["left"]
    _memo = (time.time() + (120 if settled else 20), out)
    return out


def overview() -> dict:
    """Every company of the shareholder-return universe that filed a plan: targets next to results."""
    return {k: v for k, v in _all().items() if k not in ("filings", "covered", "complete")}


def company(code: str) -> dict:
    """One company with the words of its latest filing and links to the others. ``company`` is None when it
    filed nothing (``complete``), its list is not read yet, or it is not among ours (``covered``)."""
    out = _all()
    if out["status"] != "ready":
        return out
    found = next((c for c in out["companies"] if c["code"] == code), None)
    filed = out["filings"].get(code[:5], [])
    if found and filed:
        found = found | {"text": filed[0]["text"], "notes": filed[0]["notes"], "pbr_plan": filed[0]["pbr_plan"],
                         "filed": [_ref(f) | {"title": f["title"]} for f in filed]}
    return {k: out[k] for k in ("status", "refreshing", "complete")} | {"covered": code in out["covered"], "company": found}
