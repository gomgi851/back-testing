import json
import threading
import time

import pandas as pd
import pytest

from app import db
from app.data import groups as G
from app.data import prices, refresh, value


def _frame(close: float) -> pd.DataFrame:
    return pd.DataFrame({"close": [close, close], "dividend": 0.0, "split": 1.0},
                        index=pd.to_datetime(["2024-01-02", "2024-01-03"]))


def _age(symbol: str, hours: float) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE price_meta SET fetched_at = ? WHERE symbol = ?", (time.time() - hours * 3600, symbol))


@pytest.fixture(autouse=True)
def _clean():
    refresh._failed.clear()
    refresh._used.clear()
    yield
    refresh._stop.clear()


def _wait(check) -> None:
    for _ in range(200):
        if check():
            return
        time.sleep(0.01)
    raise AssertionError("not refreshed in time")


def test_old_prices_are_served_at_once_and_renewed_behind(monkeypatch):
    prices._save("AAA", _frame(1.0))
    _age("AAA", 20)
    gate = threading.Event()
    monkeypatch.setattr(prices, "_download", lambda s: gate.wait(5) and _frame(2.0))
    assert prices.get_history("AAA").df["close"].iloc[-1] == 1.0  # does not wait for the download
    assert prices.get_history("AAA").df["close"].iloc[-1] == 1.0  # nor behind one in progress
    gate.set()
    _wait(lambda: prices._load("AAA")[0]["close"].iloc[-1] == 2.0)


def test_very_old_or_explicitly_fresh_prices_wait(monkeypatch):
    monkeypatch.setattr(prices, "_download", lambda s: _frame(3.0))
    prices._save("BBB", _frame(1.0))
    _age("BBB", prices.SERVE_STALE_HOURS + 1)
    assert prices.get_history("BBB").df["close"].iloc[-1] == 3.0
    prices._save("BBB", _frame(1.0))
    _age("BBB", 2)
    assert prices.get_history("BBB", max_age_hours=1).df["close"].iloc[-1] == 3.0


def test_failed_refresh_is_not_repeated_at_once():
    calls = []

    def fail():
        calls.append(1)
        raise ValueError("down")

    assert refresh.background("x", fail)
    _wait(lambda: "x" in refresh._failed and "x" not in refresh._running)
    assert not refresh.background("x", fail) and len(calls) == 1


def test_recent_symbols_survive_a_restart_and_expire():
    db.kv_set("used", json.dumps({"price:OLD": time.time() - 30 * 86400, "price:KEPT": time.time() - 86400}))
    refresh._used.clear()
    refresh.touch("value", "NEW.KS")
    assert refresh.recent() == [("value", "NEW.KS"), ("price", "KEPT")]
    assert refresh.recent() == [("value", "NEW.KS"), ("price", "KEPT")]


def test_empty_answer_does_not_replace_good_statements(monkeypatch):
    db.kv_set("value:CCC", json.dumps({"v": value._CACHE_VERSION, "fetched_at": 0, "quote_type": "EQUITY", "years": {"2024": {"net_income": 1}}}))
    monkeypatch.setattr(value, "fetch_raw", lambda s: {"v": value._CACHE_VERSION, "fetched_at": time.time(), "quote_type": "EQUITY", "years": {"2024": {"equity": 5}}})
    with pytest.raises(ValueError):
        value._fetch("CCC")
    assert value._load("CCC")["years"]["2024"] == {"net_income": 1}  # far past the limit, still better than an error
    assert refresh.failing("value:CCC")


def test_group_result_is_reused_until_a_source_changes(monkeypatch):
    runs = []
    monkeypatch.setattr(G, "_compute", lambda g: runs.append(g) or {"missing": []})
    monkeypatch.setattr(G, "_results", {})
    G.get("lg"), G.get("lg")
    assert runs == ["lg"]
    G._through_cache("test:src", 60, lambda: 1)
    G.get("lg")
    assert runs == ["lg", "lg"]


def _down(symbol):
    raise prices.DataNotFound(symbol, "down")


def test_failed_renewal_is_reported_and_backtests_wait(monkeypatch):
    prices._save("DDD", _frame(1.0))
    _age("DDD", 20)
    monkeypatch.setattr(prices, "_download", _down)
    prices.get_history("DDD")
    _wait(lambda: refresh.failing("price:DDD"))
    h = prices.get_history("DDD")
    assert h.stale and "캐시된 데이터" in h.notes[0]
    refresh._failed.clear()
    monkeypatch.setattr(prices, "_download", lambda s: _frame(2.0))
    assert prices.get_many(["DDD"])["DDD"].df["close"].iloc[-1] == 2.0  # not the old copy


def test_unknown_symbol_is_not_kept_fresh(monkeypatch):
    monkeypatch.setattr(prices, "_download", _down)
    with pytest.raises(prices.DataNotFound):
        prices.get_history("TYPO")
    assert "price:TYPO" not in refresh._used


def test_retries_get_rarer():
    t = time.time()
    for times, hours in ((1, 1 / 6), (2, 1), (3, 6), (9, 6)):
        refresh._failed["y"] = (t - hours * 3600 + 5, times)
        assert refresh.failing("y")
        refresh._failed["y"] = (t - hours * 3600 - 5, times)
        assert not refresh.failing("y")


def test_rounds_survive_a_database_error(monkeypatch):
    tries = []
    monkeypatch.setattr(refresh, "CYCLE", 0.01)
    monkeypatch.setattr(refresh, "recent", lambda: tries.append(1) or (_ for _ in ()).throw(OSError("locked")))
    refresh.start(lambda k, s: None, lambda: None)
    _wait(lambda: len(tries) > 2)
    refresh._stop.set()


def test_looks_are_kept_when_saving_fails(monkeypatch):
    refresh.touch("price", "EEE")
    monkeypatch.setattr(db, "kv_set", lambda k, v: (_ for _ in ()).throw(OSError("locked")))
    with pytest.raises(OSError):
        refresh.recent()
    assert "price:EEE" in refresh._used


def test_returned_table_can_be_changed():
    prices._save("FFF", _frame(1.0))
    prices.get_history("FFF").df.loc[:, "close"] = 9.0
    assert prices.get_history("FFF").df["close"].iloc[-1] == 1.0


def test_split_after_the_statements_restates_the_share_count():
    f = _frame(1.0)
    f.loc["2024-01-03", "split"] = 5.0
    raw = {"shares_outstanding": 10.0, "fetched_at": pd.Timestamp("2024-01-02 12:00").timestamp()}
    assert value._restate_shares(raw, f)["shares_outstanding"] == 50.0
    assert value._restate_shares(raw | {"fetched_at": pd.Timestamp("2024-01-04").timestamp()}, f)["shares_outstanding"] == 10.0


def test_old_split_studies_are_not_reused_forever(monkeypatch):
    from app.data import splitoffs as SO
    now = time.time()
    runs = []
    monkeypatch.setattr(SO, "_compute", lambda s: runs.append(1) or [])
    monkeypatch.setattr(SO, "_studies", None)
    monkeypatch.setattr(SO, "versions", lambda s: (now,) * len(s))
    SO.studies(), SO.studies()
    assert len(runs) == 1
    monkeypatch.setattr(SO, "versions", lambda s: (now - 86400,) * len(s))
    SO.studies(), SO.studies()
    assert len(runs) == 3


def test_shared_failure_does_not_skip_the_stocks():
    done = []
    refresh.touch("price", "EXTRA")
    refresh._round(lambda kind, symbol: done.append(symbol), lambda: (_ for _ in ()).throw(OSError("down")))
    assert "EXTRA" in done


def test_failed_filings_are_left_alone_for_a_while():
    from app.data import kr_returns as K
    calls = []

    def fail():
        calls.append(1)
        raise OSError("down")
    sync = K._Sync()
    for _ in range(3):
        sync.start([("tr:x:1", 2020, fail)], False)
        if sync.thread:
            sync.thread.join(5)
    assert len(calls) == 1 and sync.error


def test_market_list_without_preferred_shares_is_fetched_again():
    from app.data import kr_returns as K
    K._store("universe", [{"code": "000010"}])
    assert K._cached("universe", None) is None and K._stale("universe")
    K._store("universe", [{"code": "000010", "pref_cap": 0.0, "pref_shares": 0.0}])
    assert K._cached("universe", None)


def test_empty_answer_does_not_replace_filings():
    from app.data import kr_returns as K
    K._store("tr:y:1", [{"kcode": "1"}])
    sync = K._Sync()
    sync.start([("tr:y:1", 2020, lambda: [])], False)
    sync.thread.join(5)
    assert K._stale("tr:y:1") and sync.error


def test_requests_to_one_site_keep_their_distance_across_threads(monkeypatch):
    from app.data import kr_returns as K
    monkeypatch.setattr(K, "REQUEST_GAP", 0.05)
    at = []
    threads = [threading.Thread(target=lambda: (K._pace("test"), at.append(time.monotonic()))) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    at.sort()
    assert at[-1] - at[0] > 0.12
