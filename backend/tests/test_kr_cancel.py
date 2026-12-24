import json
from datetime import date

import pytest

from app import db
from app.data import kind_filings as F
from app.data import kr_cancel as K


def _row(*cells):
    return "<tr>" + "".join(f"<td><span>{c}</span></td>" for c in cells) + "</tr>"


def _form(common="3,997,715", preferred="-", planned="2026-12-28"):
    return "<table>" + "".join((
        _row("1. 소각할 주식의 종류와 수", "보통주식 (주)", common), _row("종류주식 (주)", preferred),
        _row("2. 발행주식 총수", "보통주식 (주)", "354,687,734"), _row("종류주식 (주)", "9"),
        _row("3. 1주당 가액(원)", "5,000"), _row("4. 소각예정금액(원)", "700,000,000,000"),
        _row("5. 소각을 위한 자기주식 취득 예정기간", "시작일", "2026-07-24"), _row("종료일", "2026-12-16"),
        _row("6. 소각할 주식의 취득방법", "장내매수"), _row("7. 소각 예정일", planned),
        _row("9. 이사회결의일(결정일)", "2026-07-23"), _row("- 사외이사 참석여부", "참석(명)", "7"))) + "</table>"


def test_document():
    d = K.parse_document(_form())
    assert d == {"common": 3997715.0, "preferred": 0.0, "total": 354687734.0, "amount": 7e11, "method": "장내매수",
                 "planned": "2026-12-28", "decided": "2026-07-23", "reason": "", "redeemed": False}
    assert K.parse_document(_form(planned="-"))["planned"] is None
    changes = "<table>" + _row("1. 소각할 주식의 종류와 수", "보통주식(주) 1 종류주식(주) 2", "3") + _row("7. 소각 예정일", "-", "2020-01-01") + "</table>"
    assert K.parse_document(changes + _form()) == d
    assert K.parse_document("<table>" + _row("3. 정정사유", "소각 결정 철회") + "</table>" + _form())["reason"] == "소각 결정 철회"
    assert K.parse_document(_form("-", "100") + "<table>" + _row("11. 기타", "상환전환우선주의 상환") + "</table>")["redeemed"]
    assert K.parse_document(_form().replace("700,000,000,000", "7천억(예정)"))["amount"] is None
    assert K.parse_document(_form().replace("700,000,000,000", "-"))["amount"] is None
    assert K.parse_document(_form().replace("700,000,000,000", "0"))["amount"] == 0
    note = _row("11. 기타", "발행 중인 종류주식은 상환전환우선주입니다. 보유 우선주를 없앱니다")
    assert not K.parse_document(_form("-", "100") + note)["redeemed"]
    gone = "<table>" + _row("3. 정정사유", "주식 소각 결정 철회") + "</table>" + _form("-")
    assert K.latest([_filing("2026a", "c1", "c1") | K.parse_document(gone)]) == []
    for bad in ("<table></table>", _form(common="-"), _form("약 1,000주", "5")):
        with pytest.raises(ValueError):
            K.parse_document(bad)


def _listed(code, number, title, mark=""):
    return (f"<tr><td><a onclick=\"companysummary_open('{code}'); return false;\">x</a></td>"
            f"<td><a onclick=\"openDisclsViewer('{number}','')\" title='{title}'>{mark}{title}</a></td></tr>")


def test_list_leaves_out_subsidiaries_and_redemptions():
    page = "<tbody>" + _listed("00001", "20261224000239", "주식 소각 결정") + _listed("00002", "20261224000240", "주식 소각 결정(자회사의 주요경영사항)") \
        + _listed("00003", "20261224000241", "주식소각 결정(상환전환우선주)")
    assert K.parse_list(page) == [{"code5": "00001", "id": "20261224000239", "day": "2026-12-24", "fix": False}]
    assert K.parse_list(_listed("00001", "20261224000239", "주식 소각 결정", "<font color='#FF8040'>[정정]</font>"))[0]["fix"]
    assert F.parse_versions("<option value='20260721004824|Y'>주식 소각 결정</option><option value=\"20261216002547\">[정정]주식소각 결정"
                            "</option><option value='20261224001569'>기타공개첨부서류</option>", K._is_form) == ["20260721004824", "20261216002547"]


def _filing(i, chain, last, common=10.0, **more):
    return {"id": i, "code5": "00001", "day": f"{i[:4]}-01-01", "chain": chain, "last": last, "common": common, "preferred": 0.0,
            "total": 100.0, "amount": 5.0, "method": "", "planned": None, "decided": None, "reason": "", "redeemed": False} | more


def test_a_correction_replaces_the_filing_it_corrects():
    out = K.latest([_filing("2026a", "c1", "c2", 20.0), _filing("2025a", "c1", "c1")])
    assert [(e["day"], e["shares"], e["ratio"], e["corrected"]) for e in out] == [("2025-01-01", 20.0, 0.2, "2026-01-01")]
    # the filing it corrects is not read yet, or older than the lists: still marked as a correction
    assert K.latest([_filing("2026a", "c1", "c2", fix=True)])[0]["corrected"] == "2026-01-01"
    for reason in ("주식매수선택권 부여 취소에 따른 소각 주식수 증가", "자기주식 처분 결정 취소에 따른 소각 수량 변경"):
        assert len(K.latest([_filing("2026a", "c1", "c2", reason=reason)])) == 1
    # withdrawn, or corrected into something not understood: the first version no longer counts
    assert K.latest([_filing("2025a", "c1", "c1"), _filing("2026a", "c1", "c2", reason="이사회 결의 철회")]) == []
    assert K.latest([_filing("2025a", "c1", "c1"), {"id": "2026a", "day": "2026-01-01", "chain": "c1", "last": "c2", "unread": True}]) == []


def test_preferred_shares_count_unless_redeemed():
    own = _filing("2024a", "c0", "c0", 0.0, preferred=9.0, method="기취득 자기주식")
    assert [(e["shares"], e["preferred"], e["ratio"]) for e in K.latest([own])] == [(0.0, 9.0, 0.0)]
    assert K.latest([own | {"redeemed": True}]) == K.latest([own | {"method": "장외매수"}]) == []


def _clear():
    with db.connect() as conn:
        conn.execute("DELETE FROM kv WHERE k LIKE 'kc_:%'")


YEAR = date.today().year


def _lists(year):
    return [{"code5": c, "id": f"{year}{c}", "day": f"{year}-02-01"} for c in ("00001", "00002")] if year == YEAR else []


def test_collect_reads_each_filing_once_and_waits_after_a_failure(monkeypatch):
    _clear()
    lists, read = [], []
    monkeypatch.setattr(K, "_fetch_list", lambda y: lists.append(y) or _lists(y))

    def filing(f):
        read.append(f["code5"])
        if f["code5"] == "00001":
            raise F.Unusual(["c1", "c2"])
        return _filing(f["id"], "c9", "c9", code5=f["code5"])
    monkeypatch.setattr(K, "_fetch_filing", filing)
    both = {"00001", "00002"}
    for _ in range(3):
        K.collect(both)
    assert len(lists) == YEAR - K.FIRST_YEAR + 1 and sorted(read) == ["00001", "00002"]
    found = K.events(both)
    assert found["unread"] == {"00001": 1} and not found["refreshing"] and found["complete"]
    monkeypatch.setattr(K.time, "time", lambda t=K.time.time(): t + 7 * 3600)
    assert [f["code5"] for f in K._state(both, date.today())["todo"]] == ["00001"]


def test_notice_pages_stop_the_collection_and_nothing_is_called_read(monkeypatch):
    _clear()
    many = [{"code5": f"{i:05d}", "id": f"{YEAR}{i:05d}", "day": f"{YEAR}-02-01"} for i in range(20)]
    monkeypatch.setattr(K, "_fetch_list", lambda y: many if y == YEAR else [])
    calls = []
    monkeypatch.setattr(F, "get", lambda url, **p: calls.append(1) or "<html>notice</html>")
    codes = {f["code5"] for f in many}
    with pytest.raises(RuntimeError):
        K.collect(codes)
    assert len(calls) == 5 and len(K._state(codes, date.today())["unread"]) == 20


def test_lists_must_be_whole(monkeypatch):
    _clear()
    monkeypatch.setattr(F, "_kind_post", lambda *a: "<tbody>")
    with pytest.raises(RuntimeError):
        K._fetch_list(2025)
    monkeypatch.setattr(F, "_kind_post", lambda *a: "전체 <em>1</em>" + _listed("00001", "20251224000239", "주식 소각 결정"))
    assert len(K._fetch_list(2025)) == 1
    monkeypatch.setattr(F, "_kind_post", lambda *a: "전체 <em>0</em>")
    assert K._fetch_list(2025) == []

    def fail_one(y):
        if y == YEAR - 1:
            raise OSError("down")
        return _lists(y)
    monkeypatch.setattr(K, "_fetch_list", fail_one)
    monkeypatch.setattr(K, "_fetch_filing", lambda f: _filing(f["id"], "c", "c", code5=f["code5"]))
    with pytest.raises(OSError):
        K.collect({"00001"})
    state = K._state({"00001"}, date.today())
    assert not state["complete"] and not state["unread"]  # the filings of the other years were read


def test_past_year_is_read_again_after_new_year():
    at = K.time.mktime((2026, 12, 31, 12, 0, 0, 0, 0, -1))
    assert F.list_due(2026, {"t": at}, at + 13 * 3600)
    later = K.time.mktime((2027, 1, 10, 12, 0, 0, 0, 0, -1))
    assert not F.list_due(2026, {"t": later}, later + 86400)


def _bought(kcode, day, shares):
    return {"kcode": kcode, "date": day, "amount": 100.0, "executed_shares": shares}


def test_summary_sets_purchases_next_to_cancellations():
    def u(code):
        return {"code": code, "name": code, "market": "kospi", "market_cap": 1.0}
    e = {"day": "2026-01-01", "shares": 1, "preferred": 1, "method": "", "planned": None, "corrected": None, "id": "x"}
    rows = K.summarize([u("000010"), u("000020"), u("000030"), u("000040")],
                       [_bought("00001", "2022-01-01", 1), _bought("00001", "2025-01-01", 5), _bought("00002", "2025-01-01", 5)],
                       [e | {"code5": "00001", "ratio": 0.1, "amount": 50.0}, e | {"code5": "00001", "ratio": 0.5, "amount": None},
                        e | {"code5": "00003", "ratio": 0.2, "amount": 30.0}],
                       split={"000010.KS": {"splits": [["2024-01-01", 5.0]], "closes": {}}, "000020.KS": {"splits": [], "closes": {}}})
    # counted in shares of today: 4 cancelled of 1 × 5 + 5 bought
    assert [(r["code"], r["share"], round(r["ratio"], 4)) for r in rows] == [
        ("000010", 0.4, 0.55), ("000020", 0.0, 0.0), ("000030", None, 0.2)]
    rows = K.summarize([u("000010"), u("000040")], [], [], {"00004": 1})
    assert [(r["code"], r["pending"]) for r in rows] == [("000040", True)]
    row = K.summarize([u("000010")], [_bought("00001", "2025-01-01", 1)], [], {}, False)[0]
    assert row["pending"] and row["share"] is None  # splits not known yet


@pytest.mark.parametrize("amount, today", [(8_000_000.0, 50.0), (1_600_000.0, 10.0)])
def test_purchase_across_a_split_is_counted_in_the_unit_its_price_shows(amount, today):
    split = {"splits": [["2022-04-13", 5.0]], "closes": {"2022-03": 170_000.0, "2022-06": 150_000.0, "2024-01": 1.0}}
    e = _bought("00001", "2022-03-15", 10) | {"amount": amount, "period": "2022-03-15 ~ 2022-09-16"}
    assert K._bought_today(e, split) == today
    assert K._bought_today(e, split | {"closes": {}}) == 50.0


def test_splits_are_asked_once_a_day_and_never_lost(monkeypatch):
    _clear()
    asked = []
    full = {"splits": [["2024-01-01", 5.0]], "closes": {"2024-01": 1.0}}
    answers = {"A": full, "B": full}

    def fetch(s):
        asked.append(s)
        if s not in answers:
            raise OSError("not found")
        return answers[s]
    monkeypatch.setattr(K, "_fetch_splits", fetch)
    monkeypatch.setattr(K.refresh, "background", lambda key, job: job())
    K.splits(["A", "B", "C"])
    for _ in range(3):  # the unknown symbol waits for its day like the others
        data, more = K.splits(["A", "B", "C"])
    assert asked == ["A", "B", "C"] and data.keys() == {"A", "B"} and not more
    answers["A"] = {"splits": [], "closes": {}}
    del answers["B"]
    monkeypatch.setattr(K.time, "time", lambda t=K.time.time(): t + 90000)
    K.splits(["A", "B"])
    data, _ = K.splits(["A", "B"])
    assert data["A"]["splits"] == data["B"]["splits"] == full["splits"] and len(asked) == 5
    many = [f"D{i}" for i in range(5)]  # the source is down: nothing is marked as asked
    with pytest.raises(RuntimeError):
        K.collect_splits(many)
    assert not set(many) & json.loads(db.kv_get(K._SPLITS)).keys()
