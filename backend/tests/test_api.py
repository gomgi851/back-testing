

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from app import main
from app.data.prices import FX_SYMBOL, DataNotFound, PriceHistory


def fake_get_many(symbols):
    dates = pd.bdate_range("2018-01-01", periods=600)
    out = {}
    for i, s in enumerate(symbols):
        if s == "NOPE":
            raise DataNotFound(s)
        close = np.full(len(dates), 1200.0) if s == FX_SYMBOL else np.linspace(100, 150 + 10 * i, len(dates))
        df = pd.DataFrame({"close": close, "dividend": 0.0, "split": 1.0}, index=pd.DatetimeIndex(dates, name="d"))
        out[s] = PriceHistory(s, df, 0.0)
    return out


def client(monkeypatch):
    monkeypatch.setattr(main.prices, "get_many", fake_get_many)
    return TestClient(main.app)


BODY = {
    "portfolios": [{"name": "P", "allocations": [{"symbol": "005930", "weight": 60}, {"symbol": "aapl", "weight": 40}]}],
    "benchmarks": ["^KS11", "^GSPC"],
    "initial_amount": 1000000,
}


def test_backtest_endpoint(monkeypatch):
    with client(monkeypatch) as c:
        r = c.post("/api/backtest", json=BODY)
        assert r.status_code == 200, r.text
        j = r.json()
        assert [s["key"] for s in j["series"]] == ["p1", "^KS11", "^GSPC"]
        # 6-digit codes resolve to Yahoo symbols, lowercase is normalised
        assert {a["symbol"] for a in j["assets"]} == {"005930.KS", "AAPL"}
        assert j["meta"]["fx_used"] is True


def test_validation_messages_are_readable(monkeypatch):
    with client(monkeypatch) as c:
        bad = {**BODY, "portfolios": [{"name": "P", "allocations": [{"symbol": "AAPL", "weight": 50}]}]}
        r = c.post("/api/backtest", json=bad)
        assert r.status_code == 422
        assert "100%" in r.json()["detail"]

        r = c.post("/api/backtest", json={**BODY, "benchmarks": ["^FOO"]})
        assert r.status_code == 422


def test_unknown_symbol(monkeypatch):
    with client(monkeypatch) as c:
        r = c.post("/api/backtest", json={**BODY, "portfolios": [{"name": "P", "allocations": [{"symbol": "NOPE", "weight": 100}]}]})
        assert r.status_code == 400
        assert "NOPE" in r.json()["detail"]


def test_search_and_health(monkeypatch):
    with client(monkeypatch) as c:
        assert c.get("/api/health").json()["status"] == "ok"
        res = c.get("/api/search", params={"q": "삼성"}).json()
        assert res and res[0]["symbol"] == "005930.KS"
        res = c.get("/api/search", params={"q": "애플"}).json()
        assert res and res[0]["symbol"] == "AAPL"
        res = c.get("/api/search", params={"q": "하이닉스"}).json()
        assert res and res[0]["symbol"] == "000660.KS"  # the home listing, not its ADR


def test_dividends_endpoint_reports_actual_dps_and_profile(monkeypatch):
    dates = pd.bdate_range("2019-01-01", "2021-12-31")
    div = pd.Series(0.0, index=dates)
    div[dates[dates >= "2019-06-03"][0]] = 0.5  # adjusted; a 2:1 split follows in 2020
    div[dates[dates >= "2021-06-01"][0]] = 0.6
    split = pd.Series(1.0, index=dates)
    split[dates[dates >= "2020-08-31"][0]] = 2.0
    df = pd.DataFrame(
        {"close": 50.0, "dividend": div.to_numpy(), "split": split.to_numpy()}, index=pd.DatetimeIndex(dates, name="d")
    )

    def fake_history(s, max_age_hours=None):
        if s == "NOPE":
            raise DataNotFound(s)
        return PriceHistory(s, df, 0.0)

    monkeypatch.setattr(main.prices, "get_history", fake_history)
    with TestClient(main.app) as c:
        r = c.get("/api/dividends", params={"symbols": "ko,NOPE"})
        assert r.status_code == 200, r.text
        items = r.json()["items"]
        ko = items["KO"]
        assert ko["currency"] == "USD"
        h = ko["history"]
        assert [x["date"][:4] for x in h] == ["2021", "2019"]  # newest first
        assert h[1]["dps"] == 1.0 and h[1]["dps_adj"] == 0.5  # pre-split amount restored
        assert h[0]["dps"] == 0.6
        assert ko["profile"]["pays_dividends"] is True
        assert "error" in items["NOPE"]
        assert c.get("/api/dividends", params={"symbols": " , "}).status_code == 400


def test_kr_returns_endpoint_reports_progress_then_ranking(monkeypatch):
    state = {"ready": False}
    monkeypatch.setattr(main.kr_returns, "status",
                        lambda s, e, m: {"ready": True} if state["ready"] else {"ready": False, "done": 3, "total": 25, "step": "tr:kospi:2022", "error": None})
    monkeypatch.setattr(main.kr_returns, "load", lambda s, e, m: {
        "universe": [{"code": "005930", "name": "삼성전자", "market": "kospi", "price": 1, "market_cap": 900e12}],
        "treasury": [], "dividends": [{"kcode": "00593", "year": 2022, "total": 9e12, "payout": 30.0, "name": "삼성전자"}],
        "payments": {}})
    with client(monkeypatch) as c:
        r = c.get("/api/kr-returns", params={"start": 2022, "end": 2024})
        assert r.json()["status"] == "loading" and r.json()["total"] == 25
        state["ready"] = True
        body = c.get("/api/kr-returns", params={"start": 2022, "end": 2024, "markets": "kospi"}).json()
        assert body["status"] == "ready" and body["companies"][0]["name"] == "삼성전자"
        assert body["prev_window"]["start"] == 2021 and body["companies"][0]["prev_rank"] == 1
        assert c.get("/api/kr-returns", params={"start": 2001}).status_code == 400
        assert c.get("/api/kr-returns", params={"markets": "nyse"}).status_code == 400
        assert c.get("/api/kr-returns/abc").status_code == 400
        assert c.get("/api/kr-returns/005930", params={"start": 2022, "end": 2024}).json()["dividends"][0]["year"] == 2022


def test_value_endpoint(monkeypatch):
    monkeypatch.setattr(main.value, "get_many", lambda syms: {s: {"symbol": s, "available": False, "reason": "x"} for s in syms})
    with client(monkeypatch) as c:
        body = c.get("/api/value", params={"symbols": "AAPL"}).json()
        assert body["items"]["AAPL"]["available"] is False and body["items"]["AAPL"]["name"]
        assert c.get("/api/value", params={"symbols": ""}).status_code in (400, 422)
