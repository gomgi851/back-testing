import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import main
from app.data import groups as G
from app.data import splitoffs as S

PAGE = """<html><body>
<table id="cTB711"><tbody><tr><td>3</td><td>1,000주<br>(30.50%)</td><td></td><td></td><td>1</td><td>100주<br>(8.00%)</td>
<td>5</td><td>1주<br>(0.01%)</td><td>6,000주</td><td>61.20%</td></tr></tbody></table>
<table id="cTB713_1"><tbody>
<tr><td>홍길동</td><td>홍길동</td><td>500</td><td>20.50</td><td>26/01/02</td><td>0</td><td>0.00</td><td>장내매수(+)</td></tr>
<tr><td>삼성생명보험</td><td>400</td><td>10.00</td><td>26/01/02</td><td>0</td><td>0.00</td><td>장내매수(+)</td></tr>
</tbody></table>
<table id="cTB713_2"><tbody><tr><td>검색된 데이터가 없습니다.</td></tr></tbody></table>
<table id="cTB713_3"><tbody><tr><td>국민연금공단</td><td>국민연금공단</td><td>100</td><td>8.00</td><td>26/01/02</td><td>0</td><td>0</td><td>-</td></tr></tbody></table>
</body></html>"""


def test_parse_ownership():
    o = G.parse_ownership(PAGE)
    assert o["major_total"] == 30.5 and o["float"] == 61.2
    assert [(h["name"], h["pct"]) for h in o["major"]] == [("홍길동", 20.5), ("삼성생명보험", 10.0)]
    assert [h["name"] for h in o["others"]] == ["국민연금공단"]


def test_holder_kinds():
    kinds = {n: G._kind(n) for n in ("이재용", "삼성문화재단", "씨케이", "이머니", "올품", "익산", "Secom Co Ltd", "Lotte Holdings", "Jose Munoz", "호텔롯데", "국민연금공단")}
    assert kinds == {"이재용": "person", "삼성문화재단": "foundation", "씨케이": "company", "이머니": "company", "올품": "company",
                     "익산": "company", "Secom Co Ltd": "company", "Lotte Holdings": "company",
                     "Jose Munoz": "person", "호텔롯데": "company", "국민연금공단": "institution"}


def _own(*major, total=0.0, flt=50.0):
    return {"major": [{"name": n, "shares": 0, "pct": p, "date": ""} for n, p in major], "others": [],
            "major_total": total, "float": flt}


def hyundai():
    market = {"012330": {"name": "현대모비스", "cap": 100.0}, "005380": {"name": "현대차", "cap": 200.0},
              "000270": {"name": "기아", "cap": 50.0}}
    owners = {"012330": _own(("기아", 20.0), ("정몽구", 10.0), total=30.0),
              "005380": _own(("현대모비스", 25.0), total=25.0),
              "000270": _own(("현대자동차", 40.0), total=40.0, flt=20.0)}
    return G.analyze("hyundai", market, owners)


def test_circular_holding_and_look_through():
    d = hyundai()
    assert d["loops"] == [["012330", "005380", "000270"]]
    c = {x["code"]: x for x in d["companies"]}
    # c1 = 0.1 + 0.2 c3, c2 = 0.25 c1, c3 = 0.4 c2
    c1 = 0.1 / (1 - 0.2 * 0.4 * 0.25)
    assert c["012330"]["look_through"] == pytest.approx(c1 * 100, abs=0.01)
    assert c["000270"]["look_through"] == pytest.approx(c1 * 10, abs=0.01)
    assert [c[k]["level"] for k in ("012330", "005380", "000270")] == [1, 2, 3]
    assert c["012330"]["listed_ratio"] == pytest.approx(0.5)  # 25% of 200 against a cap of 100
    assert d["double_counted"] == pytest.approx((20 + 50 + 20) / 350, abs=1e-4)
    assert d["head"] == "정몽구"


def test_unlisted_company_between_two_listed_ones():
    market = {"267250": {"name": "HD현대", "cap": 100.0}, "267270": {"name": "HD건설기계", "cap": 50.0}}
    owners = {"267250": _own(("정몽준", 23.0), total=23.0), "267270": _own(("HD현대사이트솔루션", 36.0), total=36.0)}
    d = G.analyze("hd", market, owners)
    c = {x["code"]: x for x in d["companies"]}
    assert c["267270"]["via"] == {"name": "HD현대사이트솔루션", "pct": 36.0, "owner": "267250", "owner_pct": 100.0}
    assert c["267250"]["via"] is None and c["267270"]["parent"] is None
    assert d["unlisted"][0] == {"name": "HD현대사이트솔루션", "owner": "267250", "pct": 100.0, "others": [], "news": None}
    # 36% held through a wholly owned company counts like a direct stake
    assert c["267270"]["look_through"] == pytest.approx(23 * 0.36, abs=0.01)
    assert c["267250"]["holds"][0]["pct"] == 36.0 and d["double_counted"] == pytest.approx(18 / 150, abs=1e-4)
    assert d["edges"] == []
    s = {x["key"]: x for x in G.signals("267270", d, None)}
    assert s["duplicate"]["status"] == "warn" and s["duplicate"]["value"] == "HD현대 · 36.0% 보유 (HD현대사이트솔루션 경유)"


def test_outside_owner_has_no_listed_parent():
    market = {"028260": {"name": "삼성물산", "cap": 100.0}, "012750": {"name": "에스원", "cap": 10.0}}
    owners = {"028260": _own(("이재용", 22.0)), "012750": _own(("Secom Co Ltd", 28.8))}
    d = G.analyze("samsung", market, owners)
    c = {x["code"]: x for x in d["companies"]}
    assert c["012750"]["via"] == {"name": "Secom Co Ltd", "pct": 28.8, "owner": None, "owner_pct": None}
    s = {x["key"]: x for x in G.signals("012750", d, None)}
    assert s["duplicate"] | {"why": ""} == {"key": "duplicate", "title": "상장 모회사", "status": "ok", "value": "확인 안 됨 · 최대주주 Secom Co Ltd 28.8%", "why": ""}


def test_chain_of_unlisted_companies_up_to_the_family():
    market = {"000880": {"name": "한화", "cap": 100.0}, "082740": {"name": "한화엔진", "cap": 50.0},
              "009830": {"name": "한화솔루션", "cap": 40.0}}
    owners = {"000880": _own(("한화에너지", 20.0), ("김승연", 30.0)), "082740": _own(("한화임팩트", 40.0)),
              "009830": _own(("한화", 35.0))}
    d = G.analyze("hanwha", market, owners)
    c = {x["code"]: x for x in d["companies"]}
    drawn = [{k: v for k, v in u.items() if k != "news"} for u in d["unlisted"]]
    assert drawn == [{"name": "한화임팩트", "owner": "한화에너지", "pct": 52.07,
                              "others": [{"code": "009830", "pct": 38.25}]},
                             {"name": "한화에너지", "owner": "people", "pct": 80.0, "others": []}]
    assert c["000880"]["look_through"] == pytest.approx(30 + 20 * 0.8, abs=0.01)
    assert c["082740"]["look_through"] == pytest.approx(40 * (0.5207 * 0.8 + 0.3825 * 0.35 * 0.46), abs=0.01)
    assert c["009830"]["holds"] == [{"code": "082740", "name": "한화엔진", "pct": 15.3, "value": 8}]
    s = {x["key"]: x for x in G.signals("082740", d, None)}
    assert s["duplicate"]["status"] == "ok" and s["duplicate"]["value"] == "한화솔루션 · 15.3% 보유 (한화임팩트 경유)"


def test_treasury_stock_of_an_unlisted_owner_belongs_to_the_others():
    market = {"032190": {"name": "다우데이타", "cap": 100.0}}
    d = G.analyze("daou", market, {"032190": _own(("이머니", 31.56), ("김익래", 23.01), ("김동준", 6.53))})
    assert d["companies"][0]["look_through"] == pytest.approx(61.1, abs=0.01)
    assert d["unlisted"][0]["pct"] == 45.18  # drawn as reported


def test_chain_of_unlisted_owners_above_the_top_company():
    market = {"006800": {"name": "미래에셋증권", "cap": 100.0}}
    d = G.analyze("mirae", market, {"006800": _own(("미래에셋캐피탈", 35.0))})
    manager = 0.6291 + 0.3692 * 0.8321
    assert d["companies"][0]["look_through"] == pytest.approx(35 * (0.3432 + 0.2953 * manager), abs=0.01)
    assert [u["name"] for u in d["unlisted"]] == ["미래에셋캐피탈", "미래에셋자산운용", "미래에셋컨설팅"]
    d = G.analyze("dl", {"000210": {"name": "DL", "cap": 100.0}}, {"000210": _own(("대림", 48.27))})
    assert d["companies"][0]["person"] == 0 and d["companies"][0]["unlisted"] == 48.27
    assert d["head"] == "이해욱" and d["companies"][0]["via"]["name"] == "대림"
    assert [u["name"] for u in d["unlisted"]] == ["대림"]
    s = {x["key"]: x for x in G.signals("000210", d, None)}
    assert (s["duplicate"]["status"], s["duplicate"]["value"]) == ("ok", "없음")
    assert s["gap"]["value"] == "지배 0.0% · 실질 25.2%"


def test_notable_unlisted_companies():
    market = {"000660": {"name": "SK하이닉스", "cap": 100.0}}
    d = G.analyze("sk", market, {"000660": _own(("최태원", 10.0))})
    drawn = {u["name"]: u for u in d["unlisted"]}
    assert (drawn["솔리다임"]["owner"], drawn["AI컴퍼니"]["owner"]) == ("AI컴퍼니", "000660")
    assert drawn["솔리다임"]["news"]["status"] == "상장 중단"
    assert drawn["SK온"]["owner"] is None  # its owner is not in the market list here
    assert d["companies"][0]["look_through"] == 10.0  # drawing them changes no metric


def test_issues_list_flagged_companies_only():
    market = {"000670": {"name": "영풍", "cap": 10.0}, "010130": {"name": "고려아연", "cap": 100.0}}
    d = G.analyze("youngpoong", market, {"000670": _own(("장세준", 20.0)), "010130": _own(("와이피씨", 25.0))})
    assert G._issues(d) == [{"code": "010130", "name": "고려아연", "status": "경영권 분쟁"}]  # YPC's news has no status
    d = G.analyze("sk", {"034730": {"name": "SK", "cap": 1.0}}, {"034730": _own(("최태원", 18.0))})
    assert {"code": None, "name": "솔리다임", "status": "상장 중단"} in G._issues(d)


def test_unlisted_tables_are_consistent():
    codes = {c for g in G.GROUPS.values() for c in g["members"]}
    for name, owners in G.UNLISTED.items():
        assert owners and all(o in codes or o in G.UNLISTED or o == G.PEOPLE for o, _ in owners), name
        assert sum(p or 0 for _, p in owners) <= 100
    assert all(n in G.UNLISTED for names in G.NOTABLE.values() for n in names)
    assert set(G.NEWS) <= set(G.UNLISTED) | codes and all(v[3].startswith("https://") for v in G.NEWS.values())


def test_missing_parent_table_does_not_turn_the_parent_into_a_person():
    market = {"000150": {"name": "두산", "cap": 100.0}, "034020": {"name": "두산에너빌리티", "cap": 300.0}}
    d = G.analyze("doosan", market, {"034020": _own(("두산", 30.0), ("박정원", 1.0))})
    assert d["head"] == "박정원" and d["companies"][0]["person"] == 1.0
    assert "000150" in d["missing"]


def test_via_owner_with_unconfirmed_stake():
    market = {"096770": {"name": "SK이노베이션", "cap": 100.0}, "361610": {"name": "자회사", "cap": 10.0}}
    d = G.analyze("sk", market, {"096770": _own(("최태원", 10.0)), "361610": _own(("SK온", 50.0))})
    s = {x["key"]: x for x in G.signals("361610", d, None)}
    assert s["duplicate"]["value"] == "SK이노베이션 · 지분율 미확인 (SK온 경유)"


def test_contested_company_held_through_a_new_subsidiary():
    market = {"000670": {"name": "영풍", "cap": 10.0}, "010130": {"name": "고려아연", "cap": 100.0}}
    d = G.analyze("youngpoong", market, {"000670": _own(("장세준", 20.0)), "010130": _own(("와이피씨", 25.0))})
    c = {x["code"]: x for x in d["companies"]}
    assert c["010130"]["via"]["owner"] == "000670" and c["010130"]["look_through"] == pytest.approx(5.0)
    assert c["010130"]["news"]["status"] == "경영권 분쟁" and c["000670"]["news"] is None


def test_listed_owner_without_data_is_not_drawn_as_unlisted():
    market = {"000880": {"name": "한화", "cap": 10.0}, "088350": {"name": "한화생명", "cap": 10.0},
              "000370": {"name": "한화손해보험", "cap": 5.0}}
    owners = {"000880": _own(("김승연", 12.0)), "000370": _own(("한화생명보험", 51.0))}
    c = {x["code"]: x for x in G.analyze("hanwha", market, owners)["companies"]}
    assert c["000370"]["via"] is None


def test_signals():
    s = {x["key"]: x for x in G.signals("000270", hyundai(), _own(flt=20.0))}
    assert s["loop"]["status"] == s["duplicate"]["status"] == s["float"]["status"] == s["gap"]["status"] == "warn"
    assert s["holding"]["status"] == "ok" and "split" not in s
    assert G.signals("051910", None, None)[0]["key"] == "split"


def test_group_members_belong_to_one_group():
    codes = [c for g in G.GROUPS.values() for c in g["members"]]
    assert len(codes) == len(set(codes))
    assert all(g["root"] in g["members"] for g in G.GROUPS.values())


def _series(start, end, a, b):
    idx = pd.bdate_range(start, end)
    return pd.Series(np.linspace(a, b, len(idx)), index=idx)


def test_physical_split_compares_with_kospi_from_the_day_before():
    case = next(c for c in S.CASES if c.id == "lgchem")
    parent = _series("2020-01-01", "2024-12-31", 100, 100)
    kospi = _series("2020-01-01", "2024-12-31", 100, 200)
    r = S.study(case, {case.parent: parent, case.child: _series("2022-01-27", "2024-12-31", 50, 100), S.KOSPI: kospi})
    assert r["base_date"] == "2020-09-16"
    assert r["returns"]["y1"]["holder"] == 0 and r["returns"]["y1"]["excess"] < 0
    assert r["child_return"] == 1.0
    assert r["chart"]["holder"][0] == r["chart"]["kospi"][0] == 100


def test_spinoff_counts_the_shares_received():
    case = next(c for c in S.CASES if c.id == "skt")
    relisted = pd.Timestamp(case.spin.relisted)
    idx = pd.bdate_range("2021-01-01", "2022-12-30")
    parent = pd.Series(np.where(idx < relisted, 70_000.0, 60_000.0), index=idx)
    child = pd.Series(65_000.0, index=idx[idx >= relisted])
    v = S.holder_value(case, {case.parent: parent, case.child: child})
    assert v.iloc[0] == pytest.approx(309_500)
    assert v.iloc[-1] == pytest.approx(5 * (0.6073625 * 60_000 + 0.3926375 * 65_000))
    assert S.spin_note("017670.KS", idx[0], idx[-1]) and not S.spin_note("017670.KS", relisted, idx[-1])


def test_endpoints(monkeypatch):
    monkeypatch.setattr(main.groups, "get", lambda g: {"id": g})
    monkeypatch.setattr(main.groups, "risk", lambda s: {"symbol": s, "signals": []} if s.endswith(".KS") else None)
    with TestClient(main.app) as c:
        assert c.get("/api/groups/sk").json() == {"id": "sk"}
        assert c.get("/api/groups/nope").status_code == 404
        assert list(c.get("/api/kr-risk", params={"symbols": "005930.KS,AAPL"}).json()["items"]) == ["005930.KS"]


def _h(name, pct):
    return {"name": name, "shares": 1.0, "pct": pct, "date": None}


def test_airline_merger_owner_name():
    # filings from before the merger still name 아시아나항공 as the owner, which 대한항공 now is
    market = {"003490": {"name": "대한항공", "cap": 100.0}, "298690": {"name": "에어부산", "cap": 10.0}}
    owners = {"003490": {"major": [], "others": [], "major_total": None, "float": 50.0},
              "298690": {"major": [_h("아시아나항공", 58.4)], "others": [], "major_total": 58.4, "float": 41.6}}
    d = G.analyze("hanjin", market, owners)
    assert next(c for c in d["companies"] if c["code"] == "298690")["parent"] == "003490"
