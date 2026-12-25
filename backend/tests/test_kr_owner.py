from datetime import date

import pytest

from app.data import groups as G
from app.data import kr_owner as O

TODAY = date(2026, 12, 25)


def _page(rows, total=("20.71", "21.07"), day="2026-12-10"):
    head = [["1. 변경내용", "변경전", "최대주주등", "x"], ["소유비율(%)", total[0]], ["변경후", "최대주주등", "y"], ["소유비율(%)", total[1]],
            ["4. 변경일자", day], ["5. 변경확인일자", "2026-12-11"], ["성명(법인)명", "관계", "변경전", "변경후", "비고"]]
    return "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in head + rows)


OLD, OLD_SIDE, NEW, NEW_SIDE = "변경전 최대주주", "변경전 최대주주의 특수관계인", "변경후 최대주주", "변경후 최대주주의 특수관계인"
FILING = _page([
    ["(주)호반건설", OLD, "7,676,827", "11.50", "7,676,827", "11.50", "-"],
    ["(주)호반", OLD_SIDE, "99,000", "0.15", "99,000", "0.15", "-"],
    ["조원태", NEW, "3,866,745", "5.79", "4,191,745", "6.28", "-"],
    ["조에밀리리", NEW_SIDE, "3,839,470", "5.75", "3,839,470", "5.75", "-"],
    ["김현모 (대한항공자가보험)", NEW_SIDE, "1,516,129", "2.27", "1,516,129", "2.27", "-"],
    ["이수근", NEW_SIDE, "3", "0.00", "3", "0.00", "-"],
], total=("11.65", "14.30"))


def _h(name, shares, pct):
    return {"name": name, "shares": float(shares), "pct": pct, "date": None}


STALE = {"major": [_h("호반건설", 7676827, 11.5), _h("호반", 99000, 0.15)],
         "others": [_h("조원태", 3866745, 5.79), _h("조현민", 3839470, 5.75), _h("김현모", 1516129, 2.27), _h("국민연금공단", 3374820, 5.05)],
         "major_total": 11.65, "float": 88.35}


def test_document():
    d = O.parse_document(FILING)
    assert (d["old"], d["new"], d["date"], d["total"], d["whole"]) == ("호반건설", "조원태", "2026-12-10", 14.3, True)
    assert [(h["name"], h["pct"]) for h in d["side"]] == [("조원태", 6.28), ("조에밀리리", 5.75), ("김현모 (대한항공자가보험)", 2.27)]
    with pytest.raises(ValueError):
        O.parse_document(_page([["조원태", OLD, "1", "1", "1", "1", "-"]]))  # no new one
    with pytest.raises(ValueError):
        O.parse_document(FILING.replace("2026-12-10", "2026-02-30"))
    # people missing from the list, or a list on another base: nothing to replace a table with
    assert not O.parse_document(FILING.replace("14.30", "15.30"))["whole"]


def test_holders_on_both_sides():
    # sold in part: what is left is not in the old table
    d = O.parse_document(FILING.replace("<td>7,676,827</td><td>11.50</td><td>-</td>", "<td>1,000,000</td><td>1.50</td><td>-</td>")
                         .replace("<td>99,000</td><td>0.15</td><td>-</td>", "<td>0</td><td>0.00</td><td>-</td>"))
    left = O.apply(STALE, d, TODAY)["others"]
    assert [(h["name"], h["pct"]) for h in left] == [("호반건설", 1.5), ("국민연금공단", 5.05)]
    # told in the note, and the day only as the one on which it was noticed
    d = O.parse_document(_page([
        ["㈜카카오", OLD, "33,730,000", "37.93", "15,622,268", "14.68", "-"],
        ["김재영", OLD_SIDE, "5,389,214", "6.06", "5,389,214", "5.07", "변경전 및 변경후 최대주주의 특수관계인"],
        ["엘트리플에이인베스트먼트 유한회사", NEW, "-", "-", "35,566,086", "33.43", "-"],
    ], total=("44.0", "38.50"), day="-"))
    assert d["whole"] and [h["name"] for h in d["side"]] == ["엘트리플에이인베스트먼트", "김재영"] and d["date"] == "2026-12-11"
    # not told: the former largest shareholder is counted in the total
    d = O.parse_document(_page([
        ["구본준", OLD, "15,541,261", "20.37", "9,441,261", "12.38", "-"],
        ["구형모", NEW, "9,269,748", "12.15", "15,369,748", "20.15", "변경전 최대주주의 특수관계인"],
    ], total=("32.52", "32.53")))
    assert d["whole"] and [h["name"] for h in d["side"]] == ["구형모", "구본준"]
    # the old one only in the summary
    d = O.parse_document(_page([["아프로(주)", NEW, "1", "3.25", "2", "5.05", "-"]], total=("9.99", "5.05")).replace("<td>x</td>", "<td>오케이캐피탈(주) 외 2개사</td>"))
    assert d["old"] == "오케이캐피탈"


def test_list_leaves_out_contracts():
    row = "<tr><a onclick=\"companysummary_open('{}')\"></a><a onclick=\"openDisclsViewer('{}','')\" title='{}'></a></tr>"
    page = (row.format("18064", "20261211001183", "최대주주변경") + row.format("18064", "20261212000001", "[정정] 최대주주 변경")
            + row.format("00593", "20261213000001", "최대주주 변경을 수반하는 주식양수도 계약 체결"))
    assert [f["id"] for f in O.changes(O.parse_list(page))] == ["20261211001183", "20261212000001"]


def test_new_side_replaces_a_table_that_lags_behind():
    own = O.apply(STALE, O.parse_document(FILING), TODAY)
    # the name the table knows somebody by is kept, except for a fund listed under a person's name
    assert [h["name"] for h in own["major"]] == ["조원태", "조현민", "김현모 (대한항공자가보험)"]
    assert own["major"][0]["pct"] == 6.28 and own["major_total"] == 14.3 and own["float"] == 85.7
    assert [h["name"] for h in own["others"]] == ["호반건설", "호반", "국민연금공단"]  # nobody twice
    assert own["change"] == {"old": "호반건설", "new": "조원태", "date": "2026-12-10"}
    assert STALE["major"][0]["name"] == "호반건설" and "change" not in STALE  # the cached table is not touched
    d = G.analyze("hanjin", {"180640": {"name": "한진칼", "cap": 100.0}}, {"180640": own})
    assert d["head"] == "조원태" and d["companies"][0]["person"] == pytest.approx(12.03)
    assert next(s for s in G.signals("180640", d, own) if s["key"] == "owner")["value"] == "2026-12-10 · 호반건설 → 조원태"


def test_table_is_kept():
    change = O.parse_document(FILING)
    assert O.apply(STALE, None, TODAY) is STALE
    renewed = STALE | {"major": [_h("조원태", 5000000, 7.5)], "major_total": 22.0}
    assert O.apply(renewed, change, TODAY)["major"] == renewed["major"]
    assert O.apply(STALE, change | {"whole": False}, TODAY)["major"] == STALE["major"]
    for other_day in (date(2028, 1, 1), date(2026, 12, 9)):  # long ago, or not yet
        assert O.apply(STALE, change, other_day) is STALE
    # the old side has bought since then and is ahead again
    ahead = STALE | {"major": [_h("호반건설", 10700000, 16.0) | {"date": "26/12/22"}], "major_total": 16.0}
    assert O.apply(ahead, change, TODAY)["major"] == ahead["major"]


def test_only_the_same_holder_is_taken_out():
    change = O.parse_document(FILING)
    own = O.apply(STALE | {"others": STALE["others"] + [_h("다른회사", 3866745, 5.79), _h("또다른회사", 3839470, 5.75)]}, change, TODAY)
    left = [h["name"] for h in own["others"]]
    assert "다른회사" in left and "또다른회사" in left
    assert own["major"][1]["name"] == "조에밀리리"  # two have that count, so it does not tell who it is


def test_last_filing_counts():
    a = {"code5": "18064", "id": "20261104000730", "chain": "1", "date": "2026-11-03", "new": "호반건설"}
    b = {"code5": "18064", "id": "20261211001183", "chain": "2", "date": "2026-12-10", "new": "조원태"}
    assert O.latest([b, a])["18064"]["new"] == "조원태"
    assert O.latest([a, {"code5": "18064", "id": "20261211001183", "unread": True}]) == {}  # better none than an older one
    late = a | {"id": "20261220000001"}  # a correction of the first
    assert O.latest([a, b, late])["18064"]["new"] == "조원태"
    assert O.latest([a, late | {"new": "정정"}])["18064"]["new"] == "정정"


def test_form_titles():
    assert O._is_form("최대주주변경 (2026.12.11)") and O._is_form("[정정] 최대주주 변경")
    assert not O._is_form("최대주주 변경을 수반하는 주식 담보제공 계약 체결") and not O._is_form("최대주주변경 첨부서류")
