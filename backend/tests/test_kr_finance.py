import time

import pytest

from app.data import kr_finance as F


def _page(values: dict[str, list[str]]) -> dict:
    keys = [("202412", "N"), ("202312", "N"), ("202612", "Y")]
    return {"financeInfo": {
        "trTitleList": [{"key": k, "isConsensus": c} for k, c in keys],
        "rowList": [{"title": t, "columns": {k: {"value": v} for (k, _), v in zip(keys, vs)}} for t, vs in values.items()]}}


def test_parse_keeps_reported_years_only():
    years = F.parse(_page({"ROE": ["9.03", "-4.15", "53.8"], "지배주주순이익": ["1,200", "-", "9"], "당좌비율": ["1", "1", "1"]}))
    assert years == [{"year": 2023, "month": 12, "roe": -4.15, "net_income": None},
                     {"year": 2024, "month": 12, "roe": 9.03, "net_income": 1.2e11}]
    assert F.parse_recent({"totalInfos": [{"code": "eps", "value": "31,809원"}, {"code": "bps", "value": "N/A"}]}) == {
        "eps": 31809.0, "bps": None}
    assert F.parse({}) == [] and F.parse({"financeInfo": None}) == []


class _Reply:
    def __init__(self, page):
        self.page = page

    def raise_for_status(self):
        pass

    def json(self):
        return self.page


def test_collect_store_and_keep_good_copy(monkeypatch):
    calls = []

    class Http:
        def get(self, url, timeout):
            calls.append(url)
            if "000002" in url:
                raise OSError("down")
            return _Reply(_page({"ROE": ["9", "8", "7"]}))

    monkeypatch.setattr(F, "_http", Http)
    monkeypatch.setattr(F, "PAUSE", 0)
    c = F._Collector()
    c.start({"000001": 100.0, "000002": 100.0})
    c.thread.join(5)
    assert (c.done, c.total) == (2, 2)
    assert list(F.cached(["000001", "000002"])) == ["000001"]
    c.last = 0
    c.start({"000001": 110.0})
    assert len(calls) == 3  # fresh: nothing to do
    c.last = 0
    c.start({"000001": 500.0})  # split 5 for 1
    c.thread.join(5)
    assert len(calls) == 5 and F.cached(["000001"])["000001"]["shares"] == 500.0
    monkeypatch.setattr(F, "_http", lambda: type("H", (), {"get": lambda s, u, timeout: _Reply({})})())
    with pytest.raises(ValueError):
        F._fetch("000001")
    assert F.cached(["000001"])["000001"]["years"][-1]["roe"] == 9


def test_collector_stops_when_the_source_is_down(monkeypatch):
    monkeypatch.setattr(F, "PAUSE", 0)
    monkeypatch.setattr(F, "_fetch", lambda c: (_ for _ in ()).throw(OSError("down")))
    c = F._Collector()
    c.start({f"9{i:05d}": None for i in range(50)})
    c.thread.join(5)
    assert c.done == 9 and time.time() - c.last < 5


def test_earlier_years_are_kept(monkeypatch):
    def page(*years):
        return {"financeInfo": {"trTitleList": [{"key": f"{y}12", "isConsensus": "N"} for y in years],
                                "rowList": [{"title": "ROE", "columns": {f"{y}12": {"value": str(len(years))} for y in years}}]}}
    monkeypatch.setattr(F, "_http", lambda: type("H", (), {"get": lambda s, u, timeout: _Reply(now)})())
    now = page(2023, 2024, 2025, 2022)
    F._fetch("000009")
    now = page(2024, 2025, 2026)
    assert [(r["year"], r["roe"]) for r in F._fetch("000009")["years"]] == [(2022, 4), (2023, 4), (2024, 3), (2025, 3), (2026, 3)]
