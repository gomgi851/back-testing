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
    kinds = {n: G._kind(n) for n in ("이재용", "삼성문화재단", "Secom Co Ltd", "Lotte Holdings", "Jose Munoz", "호텔롯데", "국민연금공단")}
    assert kinds == {"이재용": "person", "삼성문화재단": "foundation", "Secom Co Ltd": "company", "Lotte Holdings": "company",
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
