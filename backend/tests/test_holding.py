from datetime import date

import pandas as pd
import pytest

from app.data import holding as D


def _df(closes, start="2024-01-01", splits=None):
    days = pd.bdate_range(start, periods=len(closes))
    return pd.DataFrame({"close": [float(c) for c in closes], "split": [(splits or {}).get(i, 1.0) for i in range(len(closes))]}, index=days)


def _s(name, value, closes, **more):
    return {"name": name, "value": value, "closes": closes, **more}


def test_discount_moves_with_prices():
    own = _df([100] * 10 + [50] * 10)
    child = _df([10] * 10 + [20] * 10)["close"]
    h = D.history(100.0, own, [_s("가", 200.0, child)])  # today 100 against 200
    assert h["discount"][-1] == 0.5 and h["since"] == "listed"
    assert h["discount"][0] == pytest.approx(1 - 200 / 100)  # then 200 against 100: a premium
    assert D.summary(h) == {"now": 0.5, "year_ago": None, "mean": None, "low": None, "high": None}


def test_a_year_of_change():
    own = _df([50] * 200 + [100] * 200)
    h = D.history(100.0, own, [_s("가", 200.0, _df([10] * 400)["close"])])
    s = D.summary(h)
    assert (s["now"], s["year_ago"], s["low"], s["high"]) == (0.5, 0.75, 0.5, 0.75)
    assert (h["cap_change"], h["stakes_change"]) == (1.0, 0.0)


def test_starts_when_a_large_holding_was_listed():
    own, old, new = _df([100] * 60), _df([10] * 60)["close"], _df([10] * 60)["close"].iloc[30:]
    h = D.history(100.0, own, [_s("가", 100.0, old), _s("나", 100.0, new)])
    assert h["since"] == "나" and h["start"] >= new.index[0].strftime("%Y-%m-%d")
    small = D.history(100.0, own, [_s("가", 190.0, old), _s("나", 5.0, new)])
    assert small["since"] == "listed" and small["dates"][0] < h["dates"][0]


def test_starts_after_its_own_division():
    halt = list(range(100, 120)) + [119] * 15 + [90, 91, 92, 93, 94]
    own = _df(halt, splits={34: 0.76})
    assert D.spun_off(own) == own.index[35]  # not the days before trading resumed
    assert D.spun_off(_df(range(100, 140), splits={20: 5.0})) is None  # an ordinary split
    odd = _df(halt, splits={34: 3.04})  # divided and split at once
    assert D.spun_off(odd) == odd.index[35]
    h = D.history(100.0, own, [_s("가", 200.0, _df([10] * 40)["close"])])
    assert h["since"] == "split" and h["dates"][0] >= own.index[35].strftime("%Y-%m-%d")


def test_cancelled_shares_counted_until_they_were_gone():
    own, child = _df([100] * 20), _df([10] * 20)["close"]
    day = own.index[10].strftime("%Y-%m-%d")
    h = D.history(80.0, own, [_s("가", 200.0, child)], [(day, 0.2)])
    assert h["discount"][0] == 0.5 and h["discount"][-1] == 0.6


def test_cancellation_waits_for_the_share_count():
    e = [{"planned": "2026-12-10", "ratio": 0.2, "shares": 20.0}, {"planned": "2026-01-10", "ratio": 0.1, "shares": 10.0},
         {"planned": "2027-03-31", "ratio": 0.2, "shares": 20.0}, {"planned": None, "ratio": 0.2, "shares": 20.0}]
    today = date(2026, 12, 25)
    assert D.carried_out(e, 100.0, today) == [("2026-01-10", 0.1)]  # still 100 shares: not listed yet
    assert D.carried_out(e, 80.0, today) == [("2026-12-10", 0.2), ("2026-01-10", 0.1)]


def test_prices_that_end_on_different_days():
    own, child = _df([100] * 20), _df([10] * 20 + [11])["close"]
    h = D.history(100.0, own, [_s("가", 220.0, child, price=11.0)], price=100.0)
    assert h["discount"][0] == 0.5 and h["discount"][-1] == round(1 - 100 / 220, 4)  # today's values last
    late = _df([10] * 3, start="2024-06-03")["close"]
    assert D.history(100.0, own, [_s("가", 200.0, late)]) is None  # listed after our last close


def test_known_changes_of_stakes():
    own, child = _df([100] * 60), _df([10] * 60)["close"]
    day = own.index[30].strftime("%Y-%m-%d")
    h = D.history(100.0, own, [_s("가", 200.0, child)], changed=day)
    assert h["since"] == "stakes" and h["start"] >= day
    h = D.history(100.0, own, [_s("가", 200.0, child, sold=[(day, 20)])])
    assert h["discount"][0] == 0.75 and h["discount"][-1] == 0.5
    h = D.history(100.0, own, [_s("가", 200.0, child, sold=[(own.index[10].strftime("%Y-%m-%d"), 20), (day, 20)])])
    assert h["discount"][0] == round(1 - 100 / 600, 4) and 0.75 in h["discount"]


def test_todays_values_do_not_replace_last_week():
    own, child = _df([100] * 20), _df([10] * 20 + [12])["close"]  # 20 days end on a Friday
    h = D.history(100.0, own, [_s("가", 240.0, child, price=12.0)], price=100.0, last=child.index[-1])
    assert h["discount"][-2:] == [0.5, round(1 - 100 / 240, 4)]
    assert h["dates"][-2:] == [own.index[-1].strftime("%Y-%m-%d"), child.index[-1].strftime("%Y-%m-%d")]


def test_nothing_held():
    assert D.history(100.0, _df([1, 2]), []) is None


def test_group(monkeypatch):
    company = {"code": "000001", "symbol": "000001.KS", "name": "모", "cap": 100.0, "listed_ratio": 2.0, "listed_stakes": 200.0,
               "holds": [{"code": "000002", "name": "자", "pct": 50.0, "value": 200.0}]}
    child = {"code": "000002", "symbol": "000002.KS", "name": "자", "cap": 400.0, "listed_ratio": 0.0, "listed_stakes": 0.0, "holds": []}
    g = {"companies": [company, child]}
    prices = {"000001.KS": _df([100] * 20), "000002.KS": _df([10] * 20)}
    calls = []

    def load(s):
        calls.append(s)
        if s not in prices:
            raise D.DataNotFound(s)
        return type("H", (), {"df": prices[s]})

    monkeypatch.setattr(D, "_memo", {})
    monkeypatch.setattr(D.groups, "get", lambda x: g)
    monkeypatch.setattr(D, "_locks", {"x": D.threading.Lock()})
    monkeypatch.setattr(D.kr_cancel, "overview", lambda: {"status": "loading", "error": None})
    monkeypatch.setattr(D, "get_history", load)
    monkeypatch.setattr(D, "versions", lambda need: tuple(1.0 for _ in need))
    monkeypatch.setattr(D.refresh, "touch", lambda *a: None)
    out = D.get("x")
    assert [(c["name"], c["now"]) for c in out["companies"]] == [("모", 0.5)] and out["missing"] == []
    assert D.get("x") is out and len(calls) == 2
    D._memo.clear()
    del prices["000002.KS"]
    assert D.get("x") == {"companies": [], "missing": ["모"]}
    before = len(calls)
    assert D.get("x")["missing"] and len(calls) == before  # not asked again at once
