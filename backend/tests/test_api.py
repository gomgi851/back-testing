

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
