from datetime import date

import pytest

from app.data import kr_screen as S

U = {"code": "000001", "name": "가", "market": "kospi", "price": 100.0, "market_cap": 900.0, "pref_cap": 100.0}
YEARS = [2023, 2024, 2025]
TODAY = date(2026, 12, 25)


def _fin(roes, incomes, months=(12, 12, 12), eps=10.0, bps=200.0):
    return {"years": [{"year": y, "month": m, "roe": r, "net_income": n, "debt_ratio": 50.0}
                      for y, m, r, n in zip(YEARS, months, roes, incomes)], "recent": {"eps": eps, "bps": bps}}


def test_fiscal_years_wait_for_annual_reports():
    assert S.fiscal_years(date(2026, 12, 25)) == [2023, 2024, 2025]
    assert S.fiscal_years(date(2027, 2, 1)) == [2023, 2024, 2025]
    assert S.fiscal_years(date(2027, 4, 1)) == [2024, 2025, 2026]


def test_company_figures():
    c = S.company(U, _fin([8, 10, 12], [100, 100, 100]), {2023: (30, 0), 2025: (0, 60), 2022: (999, 999)}, TODAY)
    assert (c["pbr"], c["per"], c["roe_recent"], c["debt_ratio"]) == (0.5, 10.0, 0.05, 0.5)
    assert c["roe"] == pytest.approx(0.10)
    assert c["return_yield"] == pytest.approx(90 / 3 / 1000)  # preferred shares count in the denominator
    assert c["payout"] == pytest.approx(0.3)
    assert c["return_years"] == 2 and c["buyback_share"] == pytest.approx(1 / 3)


def test_unknown_is_none_not_zero():
    loss = S.company(U, _fin([1, -20, 3], [10, -200, 30], eps=-5.0), {}, TODAY)
    assert loss["per"] is None and loss["payout"] is None and loss["roe"] == pytest.approx(-16 / 300)
    assert loss["roe_recent"] == pytest.approx(-0.025)
    assert loss["return_yield"] == 0 and loss["buyback_share"] is None
    none = S.company(U, None, {2025: (10, 0)}, TODAY)
    assert none["pbr"] is none["roe"] is none["payout"] is none["debt_ratio"] is None
    assert none["return_yield"] is none["return_years"] is None
    half = S.company(U, _fin([1, 2, 3], [1, 1, 1], months=(12, 6, 12)), {}, TODAY)
    assert half["roe"] is None and half["payout"] is None
    gap = S.company(U, _fin([1, None, 3], [1, None, 1]), {2025: (1, 0)}, TODAY)
    assert gap["roe"] is None and gap["payout"] is None


def test_wiped_out_equity_has_no_roe():
    fin = _fin([30, 137, 391], [1, 1, 1])
    fin["years"][1]["debt_ratio"] = -1033.0
    c = S.company(U, fin, {}, TODAY)
    assert c["roe"] is None and c["debt_ratio"] == 0.5 and c["roe_recent"] == 0.05
    fin["years"][2]["debt_ratio"] = -5.0
    c = S.company(U, fin, {}, TODAY)
    assert c["debt_ratio"] is None and c["roe_recent"] is None


def test_recent_roe_counts_a_companys_own_shares_once():
    fin = _fin([8, 10, 12], [1, 1, 1], eps=10.0, bps=200.0)
    assert S._own_shares(fin["years"]) == 1.0
    # a quarter of the shares held by the company: 100 earned per 1,000 of equity is 1 a share of 100, 13.33 of 75
    for r, eps, bps in zip(fin["years"], (0.8, 1.0, 1.2), (12.5, 40 / 3, 40 / 3)):
        r |= {"eps": eps, "bps": bps}
    assert S._own_shares(fin["years"]) == pytest.approx(1.2917, abs=1e-3)
    assert S.company(U, fin, {}, TODAY)["roe_recent"] == pytest.approx(0.05 * 1.2917, abs=1e-4)
    assert S._own_shares(fin["years"], 0.01) == pytest.approx(1.0101, abs=1e-4)  # cancelled since
    # nobody is paid for those shares: they count neither in the price of the earnings nor in that of the returns
    plain, own = (S.company(U, fin, {2024: (0, 90)}, TODAY, own=o) for o in (None, (0.25, 0.25)))
    assert own["per"] == pytest.approx(plain["pbr"] / own["roe_recent"]) and own["market_cap"] == plain["market_cap"]
    cap = U["market_cap"] + U["pref_cap"]
    assert own["return_yield"] == pytest.approx(plain["return_yield"] * cap / (cap - 0.25 * U["market_cap"]))
    unknown = S.company(U, fin, {2024: (0, 90)}, TODAY, own=(None, 0.01))  # estimated, up to the limit
    assert unknown["return_yield"] == plain["return_yield"] and unknown["roe_recent"] == pytest.approx(0.05 * 1.0101, abs=1e-5)
    # 9 common shares, and 12 that share the earnings: 2.25 of 12 are its own
    more = U | {"pref_shares": 3.0}
    assert S.company(more, fin, {}, TODAY, own=(0.25, 0.25))["roe_recent"] == pytest.approx(0.05 * 12 / 9.75)
    # the upper limit is a part of the common shares too: at most 0.9 of 12
    assert S.company(more, fin, {}, TODAY, own=(None, 0.1))["roe_recent"] == pytest.approx(0.05 * 12 / 11.1)
    fin["years"][1]["eps"] = 2.0  # one odd year is not trusted
    assert S._own_shares(fin["years"]) == 1.0


def test_payment_missing_from_the_table_is_unknown():
    fin = _fin([8, 10, 12], [100, 100, 100])
    for r in fin["years"]:
        r["dps"] = 50.0
    paid = {y: (0, 10) for y in YEARS}
    assert S.company(U, fin, paid, TODAY)["return_yield"] == pytest.approx(0.01)
    c = S.company(U, fin, paid | {2024: (40, 0)}, TODAY)
    assert c["return_yield"] is c["payout"] is c["return_years"] is c["buyback_share"] is None


def test_newly_listed_company_is_averaged_over_its_listed_years():
    def of(listed, paid, fin=None):
        c = S.company(U, fin or _fin([8, 10, 12], [100, 100, 100]), paid, TODAY, listed)
        return c["return_span"], c["return_years"], c["return_yield"] and round(c["return_yield"], 4), c["payout"]
    assert of("1999-01-01", {2025: (0, 60)}) == (3, 1, 0.02, 0.2)
    assert of("2025-05-22", {2025: (0, 60)}) == (1, 1, 0.06, 0.6)
    assert of("2025-02-05", {2024: (0, 30), 2025: (0, 60)}) == (2, 2, 0.045, 0.45)  # listed before the first payment
    assert of("2024-01-02", {y: (0, 30) for y in [2022, *YEARS]}) == (3, 3, 0.03, 0.3)  # only moved to another market
    assert of("2026-03-05", {}) == (0, None, None, None)  # not listed in any of the years
    assert of("2025-12-29", {}) == (0, None, None, None)  # nor for more than a few days
    assert of("2024-12-23", {2025: (0, 60)}) == (1, 1, 0.06, 0.6)
    assert of("2025-10-01", {2025: (0, 60)})[0] == 1  # a short first year in which it paid
    gap = _fin([8, 10, 12], [100, 100, 100])
    del gap["years"][1]  # 2024 is missing, but not needed
    assert of("2025-04-04", {2025: (0, 60)}, gap)[0] == 1
    halves = {"years": [{"year": 2025, "month": 6, "net_income": 1.0}, {"year": 2025, "month": 12, "net_income": 1.0}], "recent": {}}
    assert of("2025-03-04", {2025: (0, 60)}, halves)[1] is None  # books closed twice a year
    # a company split off in 2024 has no earlier results
    young = _fin([8, 10, 12], [100, 100, 100])
    young["years"] = young["years"][1:]
    assert of("2024-09-27", {2025: (0, 60)}, young) == (1, 1, 0.06, 0.6)
    assert of("2024-03-29", {2025: (0, 60)}, young) == (2, 1, 0.03, 0.3)
    assert of("1999-01-01", {2025: (0, 60)}, young) == of(None, {2025: (0, 60)}, young) == (None,) * 4
    # dividends from before the listing are not in the filings, and not needed
    private = _fin([8, 10, 12], [100, 100, 100])
    private["years"][0]["dps"] = 50.0
    assert of("2024-06-19", {2025: (0, 60)}, private)[0] == 2
    # books closed in March: the year that ended before the listing does not count
    march = _fin([8, 10, 12], [100, 100, 100], months=(3, 3, 3))
    assert of("2024-11-01", {2025: (0, 60)}, march)[0] == 1


def test_half_a_list_of_listing_dates_is_refused(monkeypatch):
    import pandas as pd

    from app.data import symbols

    def tables(kospi):
        for market, n in (("KOSPI", kospi), ("KOSDAQ", 1800)):
            yield market, "", pd.DataFrame({"종목코드": [f"{market[-1]}{i:05}" for i in range(n)], "상장일": ["2020-01-02"] * n})
    monkeypatch.setattr(symbols, "_krx_tables", lambda: tables(800))
    assert len(symbols.fetch_listing_dates()) == 2600
    monkeypatch.setattr(symbols, "_krx_tables", lambda: tables(0))
    with pytest.raises(ValueError):
        symbols.fetch_listing_dates()


def test_each_company_uses_its_own_latest_reports():
    def fin(*periods):
        return {"years": [{"year": y, "month": m, "roe": y - 2000, "net_income": 10} for y, m in periods], "recent": {}}
    december = fin((2023, 12), (2024, 12), (2025, 12))
    # April: the new reports are due, but the source does not show them yet
    c = S.company(U, december, {2023: (0, 30)}, date(2027, 4, 2))
    assert c["years"] == YEARS and c["roe"] == pytest.approx(0.24) and c["return_yield"] == pytest.approx(0.01)
    # early March: the new year is shown before its dividends are filed
    c = S.company(U, fin((2023, 12), (2024, 12), (2025, 12), (2026, 12)), {}, date(2027, 3, 10))
    assert c["years"] == YEARS
    march = fin((2024, 3), (2025, 3), (2026, 3))
    assert S.company(U, march, {}, TODAY)["years"] == [2024, 2025, 2026]
    assert S.company(U, fin((2019, 12), (2020, 12), (2021, 12)), {}, TODAY)["roe"] is None  # stopped reporting
    assert S._span(date(2027, 4, 2)) == (2023, 2027) and S._span(date(2027, 1, 2)) == (2022, 2026)


def test_owner_table_missing_is_not_the_same_as_source_down(monkeypatch):
    def renew(code):
        raise ValueError("no table") if code == "1" else OSError("down")
    monkeypatch.setattr(S.groups, "renew_ownership", renew)
    monkeypatch.setattr(S, "_tried", {})
    with pytest.raises(OSError):
        S._collect_owners(["1", "2", "3", "4", "5", "6", "7"])
    assert list(S._tried) == ["1", "2", "3", "4", "5"]  # all of them wait before the next try


def _market(monkeypatch, fin, refreshing=False):
    chosen = [U | {"code": f"00000{i}"} for i in range(4)]
    monkeypatch.setattr(S, "_memo", None)
    monkeypatch.setattr(S.kr_returns, "status", lambda *a: {"ready": True, "refreshing": refreshing})
    monkeypatch.setattr(S.kr_returns, "load", lambda *a: {"universe": chosen, "treasury": [], "dividends": []})
    monkeypatch.setattr(S.kr_returns, "select_universe", lambda u, m: u)
    monkeypatch.setattr(S.kr_finance.collector, "start", lambda codes: None)
    monkeypatch.setattr(S.kr_finance, "cached", lambda codes: fin)
    monkeypatch.setattr(S.refresh, "background", lambda key, fn: True)
    monkeypatch.setattr(S, "listing_days", lambda codes: {"000009": "2000-01-04"})


def test_screen_says_when_prices_are_being_renewed_or_figures_never_came(monkeypatch):
    fin = {f"00000{i}": _fin([8, 8, 8], [1, 1, 1]) | {"t": 1.0} for i in range(4)}
    own = {"t": 9e9, "data": {"major": [], "others": [], "major_total": 40.0, "float": 60.0}}
    monkeypatch.setattr(S, "_owners", lambda: {c: own for c in fin})
    _market(monkeypatch, fin, refreshing=True)
    out = S.screen(TODAY)
    assert out["status"] == "ready" and out["refreshing"]
    _market(monkeypatch, fin)
    assert not S.screen(TODAY)["refreshing"]
    _market(monkeypatch, fin | {"000000": fin["000000"] | {"shares": 1.8}})  # now 9 shares: split 5 for 1
    assert [c["pbr"] for c in S.screen(TODAY)["companies"]] == [None, 0.5, 0.5, 0.5]
    _market(monkeypatch, {})
    out = S.screen(TODAY)
    assert out["status"] == "loading" and out["error"]
    monkeypatch.setattr(S, "_memo", None)


def test_group_failure_does_not_take_the_table_down(monkeypatch):
    fin = {f"00000{i}": _fin([8, 8, 8], [1, 1, 1]) | {"t": 1.0} for i in range(4)}
    _market(monkeypatch, fin)
    monkeypatch.setattr(S, "_owners", lambda: {})
    monkeypatch.setattr(S.groups, "GROUP_OF", {"000001": "x"})
    monkeypatch.setattr(S.groups, "_ready", lambda g: True)
    monkeypatch.setattr(S.groups, "get", lambda g: (_ for _ in ()).throw(OSError("down")))
    assert S.screen(TODAY)["status"] == "ready"
    monkeypatch.setattr(S, "_memo", None)


def test_risk_scope(monkeypatch):
    own = {"major": [], "others": [], "major_total": 75.0, "float": 25.0}
    r = S._risk("999990", {"999990": own}, {})
    assert r["scope"] == "float" and [w["key"] for w in r["warnings"]] == ["float"]
    assert not r["unread"] and S._risk("999990", {"999990": own | {"unread": None}}, {})["unread"]
    assert S._risk("999980", {}, {}) == {"scope": "pending", "group": None, "warnings": [], "unread": True}


def test_dividend_listed_a_year_late():
    from app.data.kr_returns import settle_years
    row = {"kcode": "00001", "year": 2026, "month": "12", "dps": 100.0}

    def years(rows, *a):
        return [r["year"] for r in settle_years(rows, *a)[0]]
    late = date(2027, 2, 5)
    moved, confirmed = settle_years([row], TODAY)
    assert moved[0]["year"] == 2025
    assert years([row], late) == [2026]  # the period has ended: no longer certain by itself
    assert years([row], late, None, confirmed) == [2025]  # but it was
    # the next dividend is late again: the first one moves out of its way
    assert years([row | {"year": 2027, "dps": 120.0}, row, row | {"year": 2024}], late, None, confirmed) == [2024, 2025, 2026]
    assert years([row, row | {"year": 2025}], TODAY) == [2025, 2026]
    assert years([row | {"month": "03"}], TODAY) == [2026]
    # yearly results settle it, unless they do not show the listed year yet
    assert years([row], late, {"00001": {2025: 100.0, 2026: 130.0}}) == [2025]
    assert years([row], late, {"00001": {2025: 100.0, 2026: None}}) == [2026]
    assert years([row], late, {"00001": {2025: 100.0, 2026: 100.0}}) == [2026]


def test_company_filings_say_when_they_are_still_being_read(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    monkeypatch.setattr(main.kr_returns, "status", lambda *a: {"ready": False, "error": None})
    assert TestClient(main.app).get("/api/kr-returns/005930?start=2024&end=2025").json()["status"] == "loading"
