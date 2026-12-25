from datetime import date

import pytest

from app.data import groups as G
from app.data import kr_control as C

TODAY = date(2026, 12, 25)


def _page(rows):
    return "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)


SALE = [
    ["3. 변경예정 최대주주 -변경 예정일자", "2026-10-30", "2026-12-30"],  # of the correction
    ["1. 계약 당사자", "-양도인", "박관호", "회사와의 관계", "변경 전 최대주주"], ["-양수인", "네오펄스㈜", "회사와의 관계", "변경예정 최대주주"],
    ["2. 계약 내역", "양수도 주식수(주)", "13,350,738"], ["1주당 가액(원)", "68,910"], ["양수도 대금(원)", "920,000,000,000"],
    ["3. 변경예정 최대주주", "네오펄스㈜"], ["-변경 예정일자", "2026-12-30"], ["-예정 소유주식수(주)", "13,663,791"], ["-예정 소유비율(%)", "40.25"], ["4. 계약일자", "2026-06-30"],
]


def _contract(n, end):
    return [str(n), "하나증권", "x", "y", "1", "z", "700,000", "미해당", "2026-01-01", end, "2026-01-01"]


PLEDGE = [
    ["1. 담보제공자(최대주주) 관련 사항 - 담보권 전부 실행시 소유 주식 수(주)", "1", "2"],
    ["1. 담보제공자(최대주주) 관련 사항"], ["- 명칭(성명, 법인명, 조합명, 단체명)", "엠와이에이치"],
    ["- 공시일 현재", "소유 주식 수(주)", "11,272,629"], ["지분율(%)", "17.54"], ["- 담보권 전부 실행시", "소유 주식 수(주)", "5,821,994"],
    ["4. 담보제공 내역", "누적 담보제공 계약 건수(건)", "2"], ["누적 담보제공 주식 총수(주)", "5,450,635"],
]
RELEASE = [
    ["1. 주식 담보계약 해소 내역"], ["- 해소된 담보제공 주식수(주)", "300"], ["담보제공 주식 총수(주)", "1,000", "700"],
    ["- 명칭(성명, 법인명, 조합명, 단체명)", "(주)휴림홀딩스"], ["- 소유 주식 수(주)", "1,000"],
]


def _filing(day="2026-12-22", ended=False, **fields):
    return {"code5": "00673", "id": day.replace("-", "") + "000001", "day": day, "ended": ended} | fields


def test_sale():
    d = C.parse_document(_page(SALE), "sale", False)
    assert d == {"buyer": "네오펄스", "price": 68910.0, "shares": 13663791.0, "pct": 40.25, "due": "2026-12-30", "signed": "2026-06-30", "done": False}
    for reason, done in (("잔금 지급 완료 및 거래 종결", True), ("거래종결 예정일 변경", False), ("잔금 지급 완료 예정일 변경", False)):
        assert C.parse_document(_page([["3. 정정사유", reason]] + SALE), "sale", False)["done"] is done
    assert C.parse_document("", "sale", True) == {}
    with pytest.raises(ValueError):
        C.parse_document(_page([["본문", "없음"]]), "sale", False)


def test_pledge():
    d = C.parse_document(_page(PLEDGE + [_contract(1, "2027-03-15"), _contract(2, "2027-06-07")]), "pledge", False)
    assert d == {"holder": "엠와이에이치", "held": 11272629.0, "pledged": 5450635.0, "until": "2027-06-07"}
    assert C.parse_document(_page(PLEDGE + [_contract(1, "2027-03-15"), _contract(2, "-")]), "pledge", False)["until"] is None  # open end
    assert C.parse_document(_page(RELEASE), "pledge", True)["pledged"] == 700
    assert C.parse_document(_page(RELEASE).replace("700<", "-<"), "pledge", True)["pledged"] == 0
    with pytest.raises(ValueError):  # a contract without the total is not "nothing pledged"
        C.parse_document(_page(PLEDGE[:-1]), "pledge", False)


def test_topics_and_last_filing():
    rows = [{"code5": "00673", "id": i, "day": "2026-01-01", "title": t} for i, t in [
        ("3", "최대주주 변경을 수반하는 주식 양수도 계약 해제ㆍ취소 등"), ("1", "최대주주 변경을 수반하는 주식양수도 계약 체결"),
        ("2", "최대주주 변경을 수반하는 주식 담보제공 계약 체결"), ("4", "최대주주변경")]]
    assert [(f["id"], f["topic"], f["ended"]) for f in C.last_ones(rows)] == [("3", "sale", True), ("2", "pledge", False)]
    old, new = {"code5": "00673", "id": "1", "topic": "pledge"}, {"code5": "00673", "id": "2", "topic": "pledge", "unread": True}
    assert C.latest([old, new]) == {"00673": {}}  # not the older one, which may be over


def test_older_years_give_only_what_is_not_told_later(monkeypatch):
    title = "최대주주 변경을 수반하는 주식 담보제공 계약 체결"
    rows = {2025: [{"code5": c, "id": "2025" + c, "day": "2025-05-01", "title": title} for c in ("00001", "00002")],
            2026: [{"code5": "00001", "id": "202600001", "day": "2026-05-01", "title": title}]}
    monkeypatch.setattr(C.kr_owner, "listed", lambda y: rows.get(y, []))
    assert [f["code5"] for f in C._fetch_list(2025)] == ["00002"] and len(C._fetch_list(2026)) == 1


def test_one_source_down_does_not_stop_the_other(monkeypatch):
    asked = []
    monkeypatch.setattr(G.refresh, "background", lambda key, fetch: asked.append((key, fetch)))
    for s in (C, C.kr_owner):
        monkeypatch.setattr(s, "due", lambda codes5: True)
        monkeypatch.setattr(s, "collect", lambda codes5, s=s: asked.append(s))
    G._store("own:000001", {})
    G.renew_changes()
    assert [k for k, _ in asked] == ["largest shareholders", "control deals"]
    before = G._generation
    asked[1][1]()
    assert asked[-1] is C and G._generation == before + 1


def test_what_still_stands():
    sale = _filing(buyer="네오펄스", price=68910.0, shares=13663791.0, pct=40.25, due="2026-12-30", signed="2026-06-30", done=False)
    assert C.pending({"sale": sale | {"done": True}}, None, TODAY) == {}
    assert C.pending({"sale": sale}, None, TODAY)["sale"]["buyer"] == "네오펄스"
    assert C.pending({"sale": sale}, {"date": "2026-12-20"}, TODAY) == {}  # done
    assert C.pending({"sale": sale}, {"date": "2026-03-02"}, TODAY)  # an earlier change
    assert C.pending({"sale": sale | {"ended": True}}, None, TODAY) == {}
    assert C.pending({"sale": sale}, None, date(2027, 6, 1)) == {}  # long overdue
    assert C.pending({"sale": sale | {"due": None}}, None, date(2027, 6, 1))
    pledge = _filing(holder="엠와이에이치", held=1000.0, pledged=999.0, until="2027-06-07")
    assert C.pending({"pledge": pledge}, None, TODAY)["pledge"]["ratio"] == 0.999
    assert C.pending({"pledge": pledge}, {"date": "2026-12-23"}, TODAY) == {}  # of the former largest shareholder
    assert C.pending({"pledge": pledge}, None, date(2027, 6, 8)) == {}
    assert C.pending({"pledge": pledge | {"ended": True}}, None, TODAY) == {}


def test_premium():
    sale = {"price": 68910.0, "shares": 13663791.0, "pct": 40.25}
    assert C.premium(sale, (16630.0, 33950000.0)) == pytest.approx(4.14, abs=0.01)
    assert C.premium(sale, (3326.0, 169750000.0)) is None  # split five for one since then
    assert C.premium(sale, None) is None and C.premium(sale | {"price": None}, (16630.0, 33950000.0)) is None


def test_quote(monkeypatch):
    R = G.kr_returns
    monkeypatch.setattr(R, "_stale", lambda key: [{"code": "112040", "price": 16630.0, "market_cap": 564600000000.0}, {"code": "000001", "price": 0.0, "market_cap": 1.0}])
    monkeypatch.setattr(R, "stored_at", lambda key: R.time.time() - 3600)
    assert R.quote("112040") == (16630.0, pytest.approx(33950691, abs=1)) and R.quote("000001") is None and R.quote("999999") is None
    monkeypatch.setattr(R, "stored_at", lambda key: R.time.time() - 30 * 86400)
    assert R.quote("112040") is None


def test_signals():
    own = {"float": 60.0, "sale": {"buyer": "네오펄스", "price": 68910.0, "due": None}, "pledge": {"ratio": 0.999, "day": "2026-12-22"}}
    found = {s["key"]: s for s in G.signals("112040", None, own)}
    assert found["sale"]["value"] == "주당 68,910원" and "네오펄스" in found["sale"]["why"] and found["sale"]["status"] == "warn"
    for times, text in ((4.14, "4.1"), (1.078, "1.08")):
        now = G.signals("112040", None, {"sale": own["sale"] | {"times": times}})
        assert now[0]["value"] == f"주당 68,910원(현재가의 {text}배)"
    assert found["pledge"]["value"] == "가진 주식의 99% · 2026-12-22 공시" and found["pledge"]["status"] == "warn"


def test_companies_whose_filings_are_not_all_read(monkeypatch):
    import time

    from app.data import kind_filings

    lists = {"2025": {"t": 0, "data": [{"code5": "00001", "id": "a", "day": "2025-03-01"}, {"code5": "00002", "id": "b", "day": "2025-04-01"}]},
             "2026": {"t": time.time(), "data": [{"code5": "00002", "id": "c", "day": "2026-05-01"}]}}
    known = {"a": {"id": "a"}, "b": {"id": "b", "unread": True}}
    monkeypatch.setattr(kind_filings, "_load", lambda prefix, version: lists if prefix == C.KIND.lists else known)
    today = date(2026, 12, 25)
    assert kind_filings.unread(C.KIND, today) == {"00002": "2026-05-01"}
    known["c"] = {"id": "c"}
    assert kind_filings.unread(C.KIND, today) == {}  # the later filing tells the state
    assert kind_filings.unread(C.KIND, date(2027, 1, 1)) is None  # no list of the new year yet
    lists["2026"]["t"] -= 4 * 86400
    assert kind_filings.unread(C.KIND, today) is None

    own = {"major": [], "others": [], "major_total": 40.0, "float": 50.0}
    assert [s["status"] for s in G.signals("000020", None, own)] == ["ok"]
    for day in ("2026-05-01", None):
        assert G.signals("000020", None, own | {"unread": day})[0]["status"] == "unknown"
