import pytest

from app.data import kr_valueup as V


def _read(text, filed=2026):
    return {(t["metric"], t["low"], t["high"], t["limit"], t["year"], t["basis"]) for t in V.targets(text, filed)}


@pytest.mark.parametrize("line, want", [
    ("- 2030년까지 ROE 12% 달성", ("roe", 0.12, 0.12, "", 2030, None)),
    ("ROE : '28년 연결기준 8% 수준 지향", ("roe", 0.08, 0.08, "수준", 2028, None)),
    ("2028년 ROE 12~13%", ("roe", 0.12, 0.13, "", 2028, None)),
    ("'25~'27 ROE 3년 평균 20% 이상", ("roe", 0.2, 0.2, "이상", 2027, "여러 해 평균")),
    ("별도 배당성향 50%까지 확대", ("payout", 0.5, 0.5, "", None, "별도")),
    ("40% 이상의 배당성향 유지", ("payout", 0.4, 0.4, "이상", None, None)),
    ("① 주주환원율 50% 수준", ("return", 0.5, 0.5, "수준", None, None)),
    ("(목표) 별도 당기순이익 기준 주주환원율 80% 이상 지향", ("return", 0.8, 0.8, "이상", None, "별도")),
    ("- 최소 배당성향 25% 설정 이후 확대\n(별도 당기순이익 기준)", ("payout", 0.25, 0.25, "이상", None, "별도")),
    ("[별도 재무제표 기준]\n- 배당성향 30% 이상 유지", ("payout", 0.3, 0.3, "이상", None, "별도")),
    ("별도 재무제표의 당기순이익에서 비경상 손익을 뺀 금액을 바탕으로 앞으로 3년 동안 배당성향 30% 유지", ("payout", 0.3, 0.3, "", None, "별도")),
    ("배당성향 최대 40% 유지", ("payout", 0.4, 0.4, "이내", None, None)),
    ("최대 배당성향 40% 지향", ("payout", 0.4, 0.4, "이내", None, None)),
    ("배당성향 최소 25% 유지", ("payout", 0.25, 0.25, "이상", None, None)),
    ("최소 25%의 배당성향 유지", ("payout", 0.25, 0.25, "이상", None, None)),
    ("업계 최대 배당성향 40% 유지", ("payout", 0.4, 0.4, "", None, None)),
    ("업계최대 배당성향 40% 유지", ("payout", 0.4, 0.4, "", None, None)),
    ("역대 최대 40%의 배당성향 유지", ("payout", 0.4, 0.4, "", None, None)),
    ("배당성향 30%, 최대한 확대", ("payout", 0.3, 0.3, "", None, None)),
    ("별도 당기순이익의 30~40% 수준 주주환원율 유지", ("return", 0.3, 0.4, "수준", None, "별도")),
    ("주주환원율 30% 이상 유지\n- 별도 당기순이익 기준 30% 이상", ("return", 0.3, 0.3, "이상", None, "별도")),
    ("ROE 8% 이상 및 영업수지비율 130% 이상 달성", ("roe", 0.08, 0.08, "이상", None, None)),
    ("- ROE 향상: 2030년까지 ROE 12% 달성(지배주주 기준)", ("roe", 0.12, 0.12, "", 2030, None)),
    ("④ ROE 15% 달성(2030년)", ("roe", 0.15, 0.15, "", 2030, None)),
    ("'28년 목표\nROE 15%", ("roe", 0.15, 0.15, "", 2028, None)),
    ("Peer 평균을 상회하는 ROE 6% 이상 지향", ("roe", 0.06, 0.06, "이상", None, None)),
    ("FY2030 PBR 1.2배", ("pbr", 1.2, 1.2, "", 2030, None)),
])
def test_targets(line, want):
    assert _read(line) == {want}


@pytest.mark.parametrize("line", [
    "과거 10년 평균 ROE 6.9%",
    "'25년 매출 2조원, ROE 33.7%",
    "ROE를 COE spread 2% 이상 유지",
    "'24년 ROE 8.7% → 15.0%",
    "CET1 13% 초과 시 주주환원율 50% 이상 검토",
    "- 총주주환원율 '25년 35.0% 달성",
    "PBR 2027년 0.8배 & 2030년까지 1.0배",
    "일회성 자사주 매입 제외, 주주환원율 40.4% 달성",
    "평균을 상회할 경우 주주환원율 50%까지 확대",
    "부채비율 50% 이하 유지",
    "매출 성장률 10% 이상",
])
def test_no_target(line):
    assert _read(line) == set()


def test_targets_know_their_part_of_the_text():
    text = "2. 이행현황\n□ 2025년 계획 이행현황\n- ROE 12.8%\n- PBR 0.7배\n3. Value-up 목표\n- ROE 13% 이상\n4. 2025년 이행 현황\n1) 주주환원 초과 달성\n- 주주환원율 57%"
    assert _read(text) == {("roe", 0.13, 0.13, "이상", None, None)}
    # a unit to be split off has its own numbers
    text = "- 2030년 재무 목표\n1) (주)새회사(가칭)\n: 영업이익률 30% 이상\n: ROE 25% 이상\n- 주주환원 확대\n1) 배당성향 30% 이상 유지"
    assert _read(text) == {("payout", 0.3, 0.3, "이상", None, None)}
    # said twice counts once and keeps the year; three different numbers cannot be told apart
    assert _read("- ROE 10% 이상 목표\n- 2027년 ROE 10% 이상 달성") == {("roe", 0.1, 0.1, "이상", 2027, None)}
    assert _read("- ROE 10% 이상 목표\n- 2027년 ROE 11% 달성\n- 2028년 ROE 12% 달성") == set()


def test_targets_that_were_changed():
    text = ("2. 기업가치 제고 목표 (2025.08.11 기준)\n- ROE 10% 이상 유지\n- 배당성향 25% 확대\n3. 이행현황\n- ROE 12.7%\n4. 목표강화\n- 배당성향 30%")
    assert {(m, low) for m, low, *_ in _read(text)} == {("roe", 0.1), ("payout", 0.3)}
    text = "① 주주환원율 : 50%\n※ 변경 내역\n25.02.06 제출 기준\n- 배당성향 28% 고정\n26.02.05 제출 기준\n- ROE 15% 유지"
    assert {(m, low) for m, low, *_ in _read(text)} == {("return", 0.5), ("roe", 0.15)}
    # changed in words we do not read: the old number is gone all the same
    plan = _filing("1", "2025-06-01", text="- ROE 12% 이상 목표\n- PBR 1배 목표")
    report = _filing("2", "2026-06-01", "기업가치 제고 계획(자율공시)(이행현황)", "- 합병에 따라 ROE 목표를 상향 조정")
    assert [t["metric"] for t in V.promise([report, plan])["targets"]] == ["pbr"]


def test_two_aims_or_a_result_and_an_aim_in_one_sentence():
    assert _read("3. 목표 설정\n- ROE : '24~'26년 8%, '27년 이후 10%", 2026) == {("roe", 0.08, 0.08, "", 2026, None), ("roe", 0.1, 0.1, "", 2027, None)}
    assert _read("- 2030년 주주환원율 연결기준 40% & 별도기준 50%\n(DPS 매년 10% 이상 성장)", 2026) \
        == {("return", 0.4, 0.4, "", 2030, None), ("return", 0.5, 0.5, "", 2030, "별도")}
    assert _read("- ROE : '25년 5.7% 달성, 합병으로 '30년 ROE 목표 15% 이상으로 상향", 2026) == {("roe", 0.15, 0.15, "이상", 2030, None)}
    assert _read("- ROE : '25년 5.7% 달성, 배당성향 20% 기록", 2026) == set()
    assert _read("- PBR : '23년 0.6배 → '25년 0.9배로 상승", 2026) == set()
    assert _read("- ROE 8% 달성, 2030년 ROE 목표 15% 이상", 2026) == {("roe", 0.15, 0.15, "이상", 2030, None)}
    assert _read("- ROE 연결기준 8% & 별도기준 10% 기록", 2026) == _read("- 영업이익 증가 → ROE 10% 달성", 2026) == set()
    assert len(_read("- 2030년 주주환원율 연결기준 40% / 별도기준 50%", 2026)) == 2
    assert V.cancel_promise("- TSR 제고를 위해 자사주 3% 소각 추진", 2026) == "TSR 제고를 위해 자사주 3% 소각 추진"
    assert V.cancel_promise("- 주주환원율(TSR) 35% 이상 범위 내 자사주 매입·소각 추진", 2026) is None
    # the plan is repeated under a heading about its progress
    text = "2. 이행현황\n□ '25년~'27년 기업가치 제고 계획('24년 8월 발표)\n- 총 주주환원율(TSR) 35% 이상\n- TSR 35%+ 범위 내 자사주 매입·소각 추진\n□ 주주환원 이행현황\n- 총주주환원율(TSR) '25년 35.0% 달성"
    assert _read(text, 2026) == {("return", 0.35, 0.35, "이상", 2027, None)} and V.cancel_promise(text, 2026) is None
    assert _read("2. 이행현황\n□ 기업가치 제고 계획(2025.08.25 기준)\n- ROE 12.8%", 2026) == set()


def test_broken_lines():
    long = "- (변경) 2024년~2025년 별도 배당성향 최소 20% 이상으로 하고 이후 상향"
    assert _read(long + "\n2026년~2028년 연결 배당성향 25% 이상") == {("payout", 0.25, 0.25, "이상", 2028, None)}
    assert _read("- 회사는 안정적인 이익을 바탕으로 앞으로도 연결 기준\n배당성향 30% 이상을 유지") == {("payout", 0.3, 0.3, "이상", None, None)}


def test_cancel_promise():
    assert V.cancel_promise("3) 분할 후 총 3,000억원 규모의 자사주 매입/소각").startswith("분할")
    assert V.cancel_promise("- 주주환원\n: 보유 자사주 44,474주(0.11%) 전량 소각") == "보유 자사주 44,474주(0.11%) 전량 소각"
    assert V.cancel_promise("- '26~'28년 3년간 7,500억원 규모 자사주 매입/소각").startswith("'26")
    for weak in ("자사주 매입 및 소각 확대", "자사주 10% 소각 검토", "자회사 배당금(세후)의 30%를 자사주 매입/소각에 사용", "9월 자사주 소각 100억 진행", "이행평가 : 기보유 자사주 소각", "(현금배당 + 자사주 매입 및 소각) 45% 목표",
                 "857,117주 소각 완료", "특별 환원 실시(2,000억원 자사주 매입·소각)", "2027년까지 RCPS 소각 30억", "매각대금 10%를 활용하되 저평가 시 자사주 100억 소각", "배당 및 자사주 소각을 포함해 연결 당기순이익의 50%를 환원"):
        assert V.cancel_promise(weak) is None, weak


def _filing(i, day, title="기업가치 제고 계획(자율공시)", text="", **more):
    return {"id": i, "day": day, "code5": "00001", "title": title, "name": "", "text": text, "notes": "", "pbr_plan": "",
            "high_dividend": None, "chain": i, "last": i, **more}


def test_kind_of():
    assert V.kind_of(_filing("1", "2026-01-01")) == "plan"
    assert V.kind_of(_filing("1", "2026-01-01", "기업가치 제고 계획(자율공시)(2025년 이행현황)")) == "progress"
    assert V.kind_of(_filing("1", "2026-01-01", "기업가치 제고 계획(자율공시)(이행현황 및 2026년 계획)")) == "plan"
    assert V.kind_of(_filing("1", "2026-01-01", "기업가치 제고 계획(자율공시)(고배당기업 재공시)")) == "restated"
    assert V.kind_of(_filing("1", "2026-01-01", notes="첨부 없이 제출합니다")) == "short"


def test_restated_by_its_notes():
    assert V.kind_of(_filing("1", "2026-01-01", notes="2026년 1월 14일에 공시하였던 계획을 재공시합니다.")) == "restated"
    assert V.kind_of(_filing("1", "2026-01-01", notes="내용이 바뀌면 재공시할 예정입니다.")) == "plan"


def test_promise_builds_on_the_last_plan():
    old = _filing("1", "2024-06-01", text="- 2027년 배당성향 40% 이상")
    plan = _filing("2", "2025-06-01", text="- 2027년 ROE 10% 이상\n- 2028년까지 PBR 1배 달성\n- 보유 자사주 전량 소각")
    report = _filing("3", "2026-06-01", "기업가치 제고 계획(자율공시)(이행현황)", "- 2028년 ROE 12% 이상 목표", high_dividend=True)
    p = V.promise([report, plan, old])
    assert [(t["metric"], t["low"], t["filing"]["id"]) for t in p["targets"]] == [("roe", 0.12, "3"), ("pbr", 1.0, "2")]
    assert p["cancel"]["filing"]["id"] == "2" and p["high_dividend"] and p["filing"]["kind"] == "progress"
    assert [t["metric"] for t in V.promise([plan, old])["targets"]] == ["roe", "pbr"]  # a new plan replaces the old one
    assert V.promise([]) is None
    # what was filed in between counts too, and unclear numbers do not bring back the old ones
    again = _filing("2b", "2025-09-01", "기업가치 제고 계획(자율공시)(재공시)", "- 배당성향 40% 이상 유지\n- 자사주 전량 소각")
    base = _filing("2", "2025-06-01", text="- 배당성향 25% 이상 유지\n- ROE 10% 이상 목표")
    many = _filing("3", "2026-06-01", "기업가치 제고 계획(자율공시)(이행현황)", "- 2028년 ROE 12% 목표\n- 2029년 ROE 13% 목표\n- 2030년 ROE 14% 목표")
    p = V.promise([many, again, base])
    assert [(t["metric"], t["low"]) for t in p["targets"]] == [("payout", 0.4)]
    assert p["cancel"]["since"] == "2025-09-01"


def test_merge_keeps_the_last_correction():
    a, b = _filing("1", "2025-01-01"), _filing("2", "2025-02-01", chain="1")
    c = _filing("3", "2026-01-01")
    late = _filing("5", "2026-04-01", chain="1", fix=True)
    assert [(f["id"], f["day"], f["corrected"]) for f in V.merge([a, c, late])["00001"]] == [("3", "2026-01-01", None), ("5", "2025-01-01", "2026-04-01")]
    # the first filing may be missing from the lists
    assert V.merge([_filing("6", "2026-04-01", chain="20240601000001", fix=True)])["00001"][0]["day"] == "2024-06-01"
    unread = {"id": "4", "code5": "00001", "unread": True}
    assert [f["id"] for f in V.merge([c, a, unread, b])["00001"]] == ["3", "2"]
    assert V.merge([a, b | {"unread": True}]) == {}  # the old wording no longer stands


def test_results_and_gap():
    periods = [{"year": 2023, "roe": -5.0, "net_income": -10.0}, {"year": 2024, "roe": 8.0, "net_income": 100.0, "dps": 500.0},
               {"year": 2025, "roe": 10.0, "net_income": 200.0, "dps": 500.0}]
    y = V.results(periods, {2023: (5.0, 0.0), 2025: (20.0, 60.0)}, {2025: 0.31})
    assert y[0]["loss"] and y[0]["payout"] is None and y[0]["return"] is None
    assert V.results(periods, {}, {2025: 0.31})[2]["payout"] == 0.31
    assert y[1]["payout"] is None  # paid a dividend the table does not show
    assert (y[2]["payout"], y[2]["return"], y[2]["roe"]) == (0.3, 0.4, 0.1)  # the filed ratio divides by another income
    lost = V.results([{"year": 2025, "roe": 549.2, "net_income": -10.0, "bps": -50.0}], {})
    assert lost[0]["roe"] is None  # equity wiped out
    t = {"metric": "roe", "low": 0.12, "limit": "이상", "basis": None}
    assert V.gap(t, y) == pytest.approx(-0.02)
    p = t | {"metric": "pbr", "low": 0.5}
    assert V.gap(p, [], 0.4) == pytest.approx(-0.1) and V.gap(p, y, None) is None
    assert V.price_to_book(500, {"recent": {"bps": 1000}}) == 0.5 and V.price_to_book(500, {"recent": {"bps": -1}}) is None
    assert V.gap(t | {"basis": "별도"}, y) is None and V.gap(t | {"limit": "이내"}, y) is None
    assert V.gap(t | {"metric": "pbr"}, y) is None and V.gap(t, []) is None


def _page(text, *rows):
    row = lambda *c: "<tr>" + "".join(f"<td>{x}</td>" for x in c) + "</tr>"  # noqa: E731
    return "<table>" + row("정정사유", "2. 주요 내용", "새 내용") + row("1. 계획서 명칭", "계획") + row("2. 주요 내용", text) \
        + "".join(row(*r) for r in rows) + "</table>"


def test_parse_document_and_list():
    d = V.parse_document(_page("1. 목표<br/>- ROE&nbsp;10%", ("고배당기업 여부", "해당"), ("배당성향(%)", "41.5"), ("이익배당금액 증가율(%)", "-")))
    assert (d["name"], d["text"], d["high_dividend"], d["payout"], d["growth"]) == ("계획", "1. 목표\n- ROE 10%", True, 0.415, None)
    with pytest.raises(ValueError):
        V.parse_document(_page(""))
    row = ("<tr><td><a onclick=\"companysummary_open('00001'); return false;\">x</a></td>"
           "<td><a onclick=\"openDisclsViewer('{0}','')\" title='{1}'>{2}{1}</a></td></tr>")
    page = row.format("20260601000001", "기업가치 제고 계획(자율공시)", "<font>[정정]</font>") + row.format("20260601000002", "기업가치 제고 계획 예고(안내공시)", "")
    assert [(f["id"], f["day"], f["fix"]) for f in V.parse_list(page)] == [("20260601000001", "2026-06-01", True)]


def test_cancel_promise_in_pieces():
    assert V.cancel_promise("- 분할존속회사가 취득할 자기주식의\n전량 소각") == "분할존속회사가 취득할 자기주식의 전량 소각"
    assert V.cancel_promise("'25년 3월 자사주 105만주 소각", 2026) is None


def test_cancelled_since():
    just = [{"day": "2025-12-20", "ratio": 0.1}]
    assert V.cancelled_since("2026-01-01", {"pending": False, "events": just}, True)["count"] == 1  # decided first, then written down
    e = [{"day": "2026-05-01", "ratio": 0.1}, {"day": "2026-02-01", "ratio": 0.5}, {"day": "2025-01-01", "ratio": 0.2}]
    assert V.cancelled_since("2026-01-01", {"pending": False, "events": e}, True) == {"count": 2, "day": "2026-05-01", "ratio": pytest.approx(0.55)}
    assert V.cancelled_since("2026-01-01", None, True)["count"] == 0
    assert V.cancelled_since("2026-01-01", None, False) is None  # not read is not none
    assert V.cancelled_since("2026-01-01", {"pending": True, "events": e}, True) is None
    assert V.cancelled_since("2026-01-01", {"pending": False, "events": [{"day": "2026-05-01", "ratio": None}]}, True)["ratio"] is None


@pytest.fixture()
def world(monkeypatch):
    """Two companies of which the first filed a plan."""
    who = [{"code": c, "name": n, "market": "KOSPI", "market_cap": 1e12, "price": 1000.0} for c, n in (("000010", "가"), ("000020", "나"))]
    f = _filing("20260601000001", "2026-06-01", text="- ROE 10% 이상 목표\n- 보유 자사주 전량 소각") | {"code5": "00001"}
    state = {"years": [], "todo": [], "unread": [], "known": {f["id"]: f}, "complete": True}
    cancel = {"status": "ready", "complete": True, "left": 0, "companies": []}
    monkeypatch.setattr(V, "_memo", None)
    monkeypatch.setattr(V.kr_returns, "status", lambda *a: {"ready": True, "error": None})
    monkeypatch.setattr(V.kr_returns, "load", lambda *a: {"universe": who, "treasury": [], "dividends": []})
    monkeypatch.setattr(V.kr_returns, "select_universe", lambda u, m: u)
    monkeypatch.setattr(V.kind_filings, "state", lambda *a: state)
    monkeypatch.setattr(V.kr_finance, "cached", lambda codes: {})
    monkeypatch.setattr(V.kr_cancel, "overview", lambda: cancel)
    monkeypatch.setattr(V.kr_cancel, "_symbol", lambda u: u["code"] + ".KS")
    monkeypatch.setattr(V.refresh, "background", lambda *a: None)
    return state, cancel


def test_overview_and_company(world):
    out = V.overview()
    assert out["none"] == 1 and [c["code"] for c in out["companies"]] == ["000010"] and "filings" not in out and "covered" not in out
    assert out["companies"][0]["cancel"]["after"]["count"] == 0
    one = V.company("000010")
    assert one["company"]["text"].startswith("- ROE") and one["covered"]
    none, other = V.company("000020"), V.company("123456")
    assert none["company"] is None and none["covered"] and none["complete"]
    assert other["company"] is None and not other["covered"]


def test_what_is_not_read_is_not_called_none(world):
    state, cancel = world
    state["complete"] = False
    cancel.clear()
    cancel["status"] = "loading"
    out = V.overview()
    assert out["none"] is None and out["companies"][0]["pending"] and out["companies"][0]["cancel"]["after"] is None
    assert not V.company("000020")["complete"]
