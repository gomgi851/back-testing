import json
from datetime import date

import pytest

from app.data import kr_treasury as T

TODAY = date(2026, 12, 25)


def _page(*holders, issued="1,000"):
    rows = "".join(f"<tr><td>{n}</td><td>{s}</td><td>{p}</td></tr>" for n, s, p in holders)
    return f"<div>발행주식수/유동비율 {issued}주 / 75.05%</div><table id='cTB13'><tr><th>주요주주</th></tr>{rows}</table>"


def test_table_of_holders():
    empty = ("", "", "")
    assert T.parse(_page(("자사주", "246", "24.63"), ("가", "230", "23.0"), empty, empty)) == {"shares": 246, "under": None, "issued": 1000}
    assert T.parse(_page(("가", "230", "23.0"), empty, empty, empty))["shares"] == 0  # it would be shown
    full = [("가", "230", "23.0"), ("나", "90", "9.0"), ("다", "85", "8.5"), ("라", "82", "8.22")]
    out = T.parse(_page(*full))
    assert out["shares"] is None and out["under"] == pytest.approx(0.0822)  # no room for it
    for odd in (_page(empty, empty), "<html><body>점검 중</body></html>"):
        with pytest.raises(ValueError):
            T.parse(odd)


def _e(shares, before, day="2026-03-10", planned="2027-03-31", method=T.OWNED):
    return {"shares": shares, "ratio": shares / before if before else None, "day": day, "planned": planned, "method": method}


def _own(shares, issued=1000.0):
    return {"shares": shares, "under": None, "issued": issued}


def test_decided_and_the_rest():
    p = T.position(_own(246.0), [_e(213.0, 1000.0)], True, TODAY)
    assert (p["ratio"], p["decided"], p["planned"], p["checking"]) == (0.246, 0.213, "2027-03-31", False)
    assert p["undecided"] == pytest.approx(0.033)
    # already gone from the shares issued, long ago
    assert T.position(_own(100.0), [_e(50.0, 1050.0, planned="2026-03-31")], True, TODAY)["undecided"] == 0.1
    # past its day but still among the shares issued
    late = T.position(_own(100.0), [_e(50.0, 1000.0, planned="2026-11-30")], True, TODAY)
    assert late["decided"] == late["undecided"] == 0.05
    # shares that are yet to be bought are not among those held
    assert T.position(_own(100.0), [_e(50.0, 1000.0, method="장내매수")], True, TODAY)["decided"] == 0
    assert T.position({"shares": None, "under": 0.08, "issued": 1000.0}, [_e(50.0, 1000.0)], True, TODAY)["undecided"] is None


def test_no_rest_while_the_figures_do_not_fit():
    def rest(own, events, known=True):
        p = T.position(own, events, known, TODAY)
        assert not p["checking"] or p["decided"] is p["planned"] is None
        return p["undecided"], p["checking"]
    assert rest(_own(30.0, 970.0), [_e(30.0, 1000.0, planned="2026-12-14")]) == (None, True)  # the holding may be the old one
    assert rest(_own(30.0), [_e(50.0, 1000.0)]) == (None, True)  # more than it holds
    assert rest(_own(30.0, 5000.0), [_e(50.0, 1000.0)]) == (None, True)  # split since
    assert rest(_own(30.0), [_e(50.0, None)]) == rest(_own(30.0), [], known=False) == (None, True)
    assert rest(_own(30.0), []) == (0.03, False)
    assert rest(_own(60.0), [_e(40.0, 1000.0, planned="2026-10-30")]) == (None, True)  # new shares may hide it
    assert rest(_own(30.0, 200.0), [_e(10.0, 1000.0, planned="2026-10-30")]) == (None, True)  # shares merged
    assert rest({"shares": None, "under": 0.08, "issued": 1000.0}, [_e(100.0, 1000.0)]) == (None, True)


def test_one_fall_is_one_cancellation():
    a, b = _e(15.0, 1000.0, planned="2026-10-30"), _e(20.0, 1000.0, planned="2026-12-10")
    p = T.position(_own(30.0, 985.0), [b, a], True, TODAY)
    assert (p["decided"] * 985, p["checking"]) == (pytest.approx(20), False)
    assert T.position(_own(10.0, 965.0), [_e(15.0, 1000.0, planned="2026-10-30"), _e(20.0, 1000.0, planned="2026-11-02")], True, TODAY)["decided"] == 0
    # shares bought for it take their part of the fall
    bought = _e(40.0, 1000.0, planned="2026-10-30", method="장내매수")
    assert T.position(_own(30.0, 960.0), [bought, b], True, TODAY)["decided"] * 960 == pytest.approx(20)
    # the second was filed after the first one's day, but from the same number of shares: only one has gone
    x, y = _e(20.0, 1000.0, planned="2026-11-01"), _e(10.0, 1000.0, day="2026-11-02", planned="2026-11-10")
    assert T.position(_own(60.0, 980.0), [x, y], True, TODAY)["checking"]
    assert T.position(_own(60.0, 970.0), [x, y], True, TODAY)["undecided"] == 60 / 970
    # KB: filed before the day of another, but its number of shares is already without that one
    kb = [_e(14.0, 373.0, day="2026-04-23", planned="2026-05-15"), _e(3.6, 359.0, day="2026-04-23", planned="2026-11-23", method="장내매수"),
          _e(4.1, 359.0, day="2026-07-23", planned="2026-11-23", method="장내매수")]
    assert not T.position(_own(5.0, 351.3), kb, True, TODAY)["checking"]
    # which of two on one day has gone cannot be told, in either order
    same = [_e(15.0, 1000.0, planned="2026-11-01"), _e(20.0, 1000.0, planned="2026-11-01", method="장내매수")]
    assert all(T.position(_own(45.0, 980.0), s, True, TODAY)["checking"] for s in (same, same[::-1]))
    # decided long ago, but for a day to come
    assert T.position(_own(50.0), [_e(40.0, 1000.0, day="2025-06-01")], True, TODAY)["decided"] == 0.04


def test_a_new_layout_stops_the_round(monkeypatch):
    def odd(code):
        asked.append(code)
        raise ValueError("not the usual page")
    asked = []
    monkeypatch.setattr(T, "_fetch", odd)
    monkeypatch.setattr(T, "_tried", {})
    with pytest.raises(ValueError):
        T._collect([str(i) for i in range(50)])
    assert len(asked) == 5 and not T._tried
    for text in ("N/A", ",0", "1,,0", "1,2"):
        with pytest.raises(ValueError):
            T.parse(_page(("자사주", text, "1.0")))


def test_only_changes_are_kept(monkeypatch):
    kv = {}
    monkeypatch.setattr(T.db, "kv_get", kv.get)
    monkeypatch.setattr(T.db, "kv_set", kv.__setitem__)
    for day, shares in enumerate((100.0, 100.0, None, 80.0)):
        T._keep("000000", {"t": 1.8e9 + day * 86400, "shares": shares, "issued": 1000.0})
    assert [r[1:] for r in json.loads(kv["tsyh:000000"])] == [[100.0, 1000.0], [80.0, 1000.0]]


def test_the_screen_stands_without_own_shares(monkeypatch):
    def broken():
        raise RuntimeError
    monkeypatch.setattr(T, "overview", broken)
    out = T.beside({"status": "ready", "refreshing": False, "companies": [{"code": "000000"}]})
    assert out["companies"][0]["own"] is None and not out["refreshing"]


def test_collecting(monkeypatch):
    monkeypatch.setattr(T, "_memo", None)
    u = [{"code": f"00000{i}", "name": str(i), "market": "kospi", "price": 10.0, "market_cap": 1e4} for i in range(3)]
    monkeypatch.setattr(T.kr_cancel, "overview", lambda: {"status": "ready", "complete": True, "refreshing": False, "left": 0, "companies": []})
    monkeypatch.setattr(T.kr_valueup, "overview", lambda: {"status": "loading", "error": None})
    monkeypatch.setattr(T.kr_returns, "_cached", lambda *a: u)
    monkeypatch.setattr(T.kr_returns, "select_universe", lambda x, m: x)
    asked = []
    monkeypatch.setattr(T.refresh, "background", lambda k, fn: asked.append(k))
    monkeypatch.setattr(T, "_stored", dict)
    assert T.overview()["status"] == "loading" and asked == ["own shares"]
    fresh = {"t": 9e9, "under": None, "issued": 1000.0}
    monkeypatch.setattr(T, "_stored", lambda: {"000000": fresh | {"shares": 100.0}, "000001": fresh | {"shares": 0.0}, "000002": fresh | {"shares": 5.0}})
    out = T.overview()
    assert [(c["code"], c["value"]) for c in out["companies"]] == [("000000", 1000.0), ("000002", 50.0)] and out["none"] == 1
    assert T.company("000001")["company"] is None
    screen = {"status": "ready", "refreshing": False, "companies": [{"code": c} for c in ("000000", "000001", "9")]}
    beside = T.beside(screen)
    assert [(c["own"], c["own_ratio"]) for c in beside["companies"]] == [(0.1, 0.1), (0.0, 0.0), (None, None)]
    assert "own" not in screen["companies"][0]  # that one is shared
    monkeypatch.setattr(T, "_memo", None)


def test_a_failing_history_does_not_stop_todays_figure(monkeypatch):
    import sqlite3
    from types import SimpleNamespace
    page = SimpleNamespace(raise_for_status=lambda: None, text=_page(("자사주", "246", "24.63")))
    monkeypatch.setattr(T.groups, "_http", lambda: SimpleNamespace(get=lambda *a, **k: page))
    monkeypatch.setattr(T, "PAUSE", 0)
    kv = {}

    def keep(k, v):
        if k.startswith(T.HISTORY):
            raise sqlite3.OperationalError("locked")
        kv[k] = v
    monkeypatch.setattr(T.db, "kv_get", kv.get)
    monkeypatch.setattr(T.db, "kv_set", keep)
    T._fetch("000000")
    assert json.loads(kv["tsy:000000"])["shares"] == 246
