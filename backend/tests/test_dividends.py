import datetime as dt
import json
import time

import numpy as np
import pandas as pd
import pytest

from app.data import fundamentals as F
from app.data.fundamentals import join_quarters, parse_wise, recent, shares_by_year, summarize
from app.data.prices import PriceHistory
from app.engine.backtest import run_backtest
from app.engine.dividends import asset_profile
from app.schemas import BacktestRequest


def quarterly_world(years=range(2014, 2025), dps0=0.25, growth=0.10, price=100.0):
    """A stock paying a growing quarterly dividend (mid Feb/May/Aug/Nov)."""
    dates = pd.bdate_range(f"{years[0]}-01-01", f"{years[-1]}-12-31")
    div = pd.Series(0.0, index=dates)
    for k, y in enumerate(years):
        for m in (2, 5, 8, 11):
            d = dates[dates >= pd.Timestamp(y, m, 15)][0]
            div[d] = dps0 * (1 + growth) ** k
    df = pd.DataFrame({"close": price, "dividend": div.to_numpy(), "split": 1.0}, index=pd.DatetimeIndex(dates, name="d"))
    return df


def test_asset_profile_frequency_growth_streak_and_yield():
    df = quarterly_world()
    p = asset_profile(df, df.index[-1])
    assert p["frequency"] == "분기배당" and p["payments_last_year"] == 4
    assert p["growth_5y"] == pytest.approx(0.10, rel=1e-6)
    assert p["growth_10y"] == pytest.approx(0.10, rel=1e-6)
    assert p["increase_streak"] == 10  # 2015..2024 each rose over the year before
    assert p["cuts_10y"] == 0
    last = 4 * 0.25 * 1.1**10
    assert p["annual_dps"]["2024"] == pytest.approx(last)
    assert p["ttm_dps"] == pytest.approx(last)
    assert p["current_yield"] == pytest.approx(last / 100)


def test_a_year_is_full_only_when_its_last_ex_dates_have_passed():
    df = quarterly_world(growth=0.0)
    df.loc["2024-12-27", "dividend"] = 0.25
    assert asset_profile(df, pd.Timestamp("2024-12-24"))["last_full_year"] == 2023
    p = asset_profile(df, pd.Timestamp("2024-12-30"))  # the last trading day in Korea
    assert p["last_full_year"] == 2024 and p["payments_last_year"] == 5


def test_asset_profile_detects_cut():
    df = quarterly_world(growth=0.0)
    df.loc[df.index.year == 2023, "dividend"] *= 0.5
    p = asset_profile(df, df.index[-1])
    assert p["cuts_10y"] == 1
    assert p["increase_streak"] == 1  # 2024 back up after the 2023 cut
    assert p["no_cut_streak"] == 1


def test_portfolio_dividend_stats_forward_yoc_and_alt_mode():
    df = quarterly_world(years=range(2018, 2025), growth=0.0)  # $1.00/yr on a $100 stock = 1%
    world = {"KO": PriceHistory("KO", df, 0.0)}
    provider = lambda syms: {s: world[s] for s in syms}  # noqa: E731
    req = BacktestRequest(
        portfolios=[{"name": "P", "allocations": [{"symbol": "KO", "weight": 100}]}],
        benchmarks=[],
        initial_amount=10_000,
        dividends="cash",
        base_currency="USD",
    )
    out = run_backtest(req, provider, today=dt.date(2030, 1, 1))
    st = out["series"][0]["dividend_stats"]
    # cash mode: 100 shares forever -> $100 per year
    assert st["ttm"] == pytest.approx(100.0)
    assert st["forward_annual"] == pytest.approx(100.0)
    assert st["yoc_ttm"] == pytest.approx(0.01)
    assert st["yoc_by_year"]["2020"] == pytest.approx(0.01)
    assert sum(st["monthly"].values()) == pytest.approx(st["total"])
    assert st["by_symbol"][0]["received"] == pytest.approx(st["total"])
    # reinvesting at a flat price buys more shares -> more dividends and a higher final value
    assert st["alt_mode"] == "reinvest"
    assert st["alt_total"] > st["total"]
    prof = out["assets"][0]["dividend_profile"]
    assert prof["frequency"] == "분기배당" and prof["current_yield"] == pytest.approx(0.01)


def test_shares_by_year_is_split_adjusted():
    pts = [["2019-06-01", 1000.0], ["2019-09-01", 1000.0], ["2021-06-01", 3900.0], ["2022-06-01", 3800.0]]
    splits = pd.Series([1.0, 4.0], index=pd.DatetimeIndex(["2019-01-02", "2020-08-31"]))
    by = shares_by_year(pts, splits)
    assert by[2019] == pytest.approx(4000.0)  # restated in post-split units
    assert by[2022] == pytest.approx(3800.0)


def test_summarize_buyback_and_shareholder_yield():
    raw = {
        "symbol": "AAPL",
        "quote_type": "EQUITY",
        "currency": "USD",
        "financial_currency": "USD",
        "market_cap": 1000.0,
        "payout_ratio": 0.15,
        "annual": [
            {"year": 2024, "buybacks": 30.0, "dividends_paid": 10.0, "issuance": None, "net_income": 80.0},
            {"year": 2023, "buybacks": 20.0, "dividends_paid": 10.0, "issuance": None, "net_income": 70.0},
        ],
        "shares": [["2020-06-01", 110.0], ["2023-06-01", 102.0], ["2024-06-01", 100.0]],
    }
    s = summarize(raw, None, 2025)
    assert s["available"] and s["latest_year"] == 2024
    assert s["buyback_yield"] == pytest.approx(0.03)
    assert s["dividend_yield_cf"] == pytest.approx(0.01)
    assert s["shareholder_yield"] == pytest.approx(0.04)
    assert s["buyback_share"] == pytest.approx(0.75)
    assert s["total_payout_ratio"] == pytest.approx(0.5)
    assert s["buyback_yield_3y"] == pytest.approx(0.025)
    assert s["shares_change_1y"] == pytest.approx(100 / 102 - 1)
    assert s["payout_ratio"] == pytest.approx(10 / 80)  # of the same statements, not Yahoo's own ratio
    unknown = [raw["annual"][0] | {"dividends_paid": None}]
    assert summarize(raw | {"annual": unknown}, None, 2025)["payout_ratio"] is None
    assert summarize({"symbol": "SPY", "quote_type": "ETF"}, None, 2025)["available"] is False

    def q(end, b, d, n):
        return {"end": end, "buybacks": b, "dividends_paid": d, "net_income": n}
    quarters = [q("2024-12", 1.0, 2.0, 10.0), q("2025-03", 5.0, 2.0, 20.0), q("2025-06", 6.0, 3.0, 30.0), q("2025-09", 8.0, 3.0, 40.0)]
    s = summarize(raw | {"annual_end": "2024-12", "quarters": quarters}, None, 2025)
    assert s["running"] == {"from": "2025-01", "to": "2025-09", "buybacks": 19.0, "dividends_paid": 8.0, "net_income": 90.0}
    assert s["period_to"] == "2025-09" and s["buybacks"] == 20.0 and s["payout_ratio"] == pytest.approx(0.1)
    # one unknown quarter: the ratios stay with the fiscal year, the chart shows what is known
    quarters[1]["dividends_paid"] = None
    s = summarize(raw | {"annual_end": "2024-12", "quarters": quarters}, None, 2025)
    assert "period_to" not in s and s["dividends_paid"] == 10.0
    assert s["running"]["dividends_paid"] is None and s["running"]["buybacks"] == 19.0
    s = summarize(raw | {"annual_end": "2025-09", "quarters": quarters}, None, 2025)
    assert s["running"] is None and "period_to" not in s


def test_recent_when_the_yearly_statement_is_late_or_a_quarter_is_missing():
    qs = [{"end": e, "buybacks": 1.0, "dividends_paid": 1.0, "net_income": 5.0} for e in ("2025-12", "2026-03", "2026-06", "2026-09", "2026-12")]
    running, year = recent(qs, "2025-09")
    assert (running["from"], running["to"], running["buybacks"]) == ("2025-10", "2026-09", 4.0)
    assert (year["from"], year["to"]) == ("2026-01", "2026-12")
    running, year = recent(qs[1:], "2025-09")
    assert running is None and year["to"] == "2026-12"
    assert recent(qs[:3] + qs[4:], "2025-12") == (None, None)


def test_failed_quarters_are_not_asked_for_at_every_visit(monkeypatch):
    box, calls = {}, []
    base = {"v": F._CACHE_VERSION, "fetched_at": time.time(), "quote_type": "EQUITY", "annual": [{"year": 2025}]}
    monkeypatch.setattr(F.db, "kv_get", lambda k: box.get(k))
    monkeypatch.setattr(F.db, "kv_set", lambda k, v: box.__setitem__(k, v))
    monkeypatch.setattr(F, "fetch_raw", lambda s: calls.append(s) or base | {"quarters": [], "partial": True})
    monkeypatch.setattr(F.refresh, "background", lambda key, job: _run(key, job))

    def _run(key, job):
        try:
            job()
            F.refresh.report(key, True)
        except ValueError:
            F.refresh.report(key, False)
    box["fund:QQTEST"] = json.dumps(base)
    for _ in range(3):
        assert F._load("QQTEST")["annual"]
    assert len(calls) == 1 and "partial" in box["fund:QQTEST"]
    F.refresh.report("fund:QQTEST", True)


def test_quarters_from_two_sources():
    wise = parse_wise({"YYMM": ["2026/03<br />(IFRS연결)", "2026/06<br />(IFRS연결)", "2026/09(E)<br />"], "DATA": [
        {"ACC_NM": "....당기순이익", "DATA1": 5.0, "DATA2": 6.0, "DATA3": 7.0},
        {"ACC_NM": "....배당금지급(-)", "DATA1": None, "DATA2": None}, {"ACC_NM": "....배당금지급(-)", "DATA1": None, "DATA2": -3.0},
        {"ACC_NM": "........자기주식의취득", "DATA1": 2.0, "DATA2": None}]})
    assert wise == {"2026-03": {"buybacks": 2e8, "dividends_paid": 0.0}, "2026-06": {"buybacks": 0.0, "dividends_paid": 3e8}}
    cash = {"2026-03": {"buybacks": 1.0, "dividends_paid": None}, "2026-06": {"buybacks": 1.0, "dividends_paid": 9.0}}
    out = join_quarters(cash, {"2026-06": {"net_income": 4.0}}, wise, set())
    assert [(q["end"], q["buybacks"], q["dividends_paid"], q["net_income"]) for q in out] == [("2026-03", 1.0, 0.0, None), ("2026-06", 1.0, 3e8, 4.0)]
    assert [q["dividends_paid"] for q in join_quarters(cash, {}, {}, set())] == [None, 9.0]
    assert [q["end"] for q in join_quarters(cash, {"2026-03": {"net_income": 4.0}}, {}, set())] == ["2026-03"]
    assert [q["dividends_paid"] for q in join_quarters(cash, {}, {}, {"dividends_paid"})] == [0.0, 9.0]
    ends = ["2025-09", "2025-12", "2026-03", "2026-06", "2026-09"]
    none = {e: {"buybacks": None, "dividends_paid": None} for e in ends}
    paid = {e: {"buybacks": 0.0, "dividends_paid": 2.0} for e in ends[1:]}
    assert [q["dividends_paid"] for q in join_quarters(none, {}, paid, {"dividends_paid"})] == [None, 2.0, 2.0, 2.0, 2.0]
    # a statement that does not list a payment the other one has is no proof of the rest
    assert [q["dividends_paid"] for q in join_quarters(cash, {}, {e: {"buybacks": 0.0, "dividends_paid": 0.0} for e in cash}, set())] == [None, 9.0]


def test_streak_ignores_bad_records_and_timing_shifts():
    df = quarterly_world()  # rises every year 2014..2024
    # a duplicated/bogus record in 2018 and a payment slipping from 2020 into 2021
    d2018 = df.index[(df.index.year == 2018) & (df.index.month == 9)][3]
    df.loc[d2018, "dividend"] = 5.0
    late = df.index[(df.index.year == 2020) & (df.index.month == 11)][-1]
    moved = df.index[(df.index.year == 2021) & (df.index.month == 1)][2]
    df.loc[moved, "dividend"] = df.loc[late, "dividend"]
    df.loc[df.index[(df.index.year == 2020) & (df.index.month == 11)], "dividend"] = 0.0
    p = asset_profile(df, df.index[-1])
    assert p["increase_streak"] == 10
    assert p["cuts_10y"] == 0


# ---------------------------------------------------------------- Korean shareholder-return ranking

from app.data import kr_returns as KR  # noqa: E402

TREASURY_HTML = """<table><tbody>
<tr><td class="first txc">2025-07-08</td>
<td title="삼성전자"><img alt='유가증권'> <a id="companysum" onclick="companysummary_open('00593'); return false;" title='삼성전자'> 삼성전자</a></td>
<td class="txc">직접 / 취득</td><td>2025-07-09<br/> ~ 2025-10-08</td>
<td class="txr">56,888,092</td><td class="txr">49,720,620</td><td class="txr">87.40 %</td><td class="txr">3,510,000,000,000</td></tr>
<tr><td class="first txc">2025-03-02</td>
<td><img alt='코스닥'> <a id="companysum" onclick="companysummary_open('24754'); return false;" title='에코프로비엠'> 에코프로비엠</a></td>
<td class="txc">신탁 / 취득</td><td>2025-03-03 ~ 2025-09-02</td>
<td class="txr">-</td><td class="txr">1,000</td><td class="txr">-</td><td class="txr">10,000,000,000</td></tr>
</tbody></table>"""

DIVIDEND_HTML = """<table><tbody>
<tr><td class="first" rowspan="2"><img alt='유가증권'> <a id="companysum" onclick="companysummary_open('00593'); return false;" title='삼성전자'> 삼성전자</a></td>
<td>2024</td><td>12</td><td>전기·전자</td><td>1.59</td><td>-</td><td>100</td><td>5,969,782,550</td><td>1,446</td><td>28.477 </td><td>9,000,000,000,000</td><td>2.700</td></tr>
<tr><td>2024</td><td>12</td><td>전기·전자</td><td>1.59</td><td>-</td><td>100</td><td>822,886,700</td><td>1,447</td><td>28.477 </td><td>810,767,322,200</td><td>3.000</td></tr>
<tr><td class="first"><img alt='유가증권'> <a id="companysum" onclick="companysummary_open('00136'); return false;" title='삼성제약'> 삼성제약</a></td>
<td>2024</td><td>12</td><td>제약</td><td>0.21</td><td>-</td><td>500</td><td>94,162,079</td><td>-</td><td>- </td><td>-</td><td>-</td></tr>
</tbody></table>"""


def test_parse_kind_tables():
    tr = KR.parse_treasury(TREASURY_HTML)
    assert [(e["kcode"], e["market"], e["method"]) for e in tr] == [("00593", "kospi", "직접"), ("24754", "kosdaq", "신탁")]
    assert tr[0]["amount"] == 3_510_000_000_000 and tr[0]["executed_ratio"] == 87.4
    assert tr[1]["reported_shares"] == 0 and tr[1]["executed_ratio"] is None

    dv = KR.parse_dividend_info(DIVIDEND_HTML)
    assert len(dv) == 1  # the company without a cash dividend is dropped
    r = dv[0]
    assert (r["kcode"], r["year"], r["dps"], r["payout"]) == ("00593", 2024, 1446, 28.477)
    assert r["total"] == 9_810_767_322_200  # common + preferred


def test_ranking_score():
    cap = 100e9
    yearly = [{"year": y, "buyback": b, "dividend": d} for y, b, d in
              [(2021, 0, 2e9), (2022, 1e9, 2e9), (2023, 1e9, 2e9), (2024, 2e9, 2e9), (2025, 2e9, 2e9), (2026, 9e9, 0)]]
    s = KR.score_company(yearly, cap, 2025, [(2e9, 40.0)] * 5, {2024: 4, 2025: 4})
    assert s["metric_years"] == 5  # the unfinished current year is left out
    assert abs(s["avg_tsy"] - 0.032) < 1e-12  # (2+3+3+4+4)/5 billion ÷ 100 billion
    assert abs(s["persistence"] - (0.4 + 0.6 * 0.8)) < 1e-12
    assert abs(s["buyback_share"] - 6 / 16) < 1e-12
    assert abs(s["quarterly_bonus"] - 1.04) < 1e-12
    assert s["health"] == 1.2  # net income 5bn/yr × 5 ≫ 16bn returned → capped
    raw = (4e9 / 2e9) ** (1 / 5) - 1
    assert abs(s["cagr_score"] - min(raw / 0.1, 1.5)) < 1e-6
    expected = 0.032 ** 0.4 * 0.88 ** 0.3 * s["cagr_score"] ** 0.2 * 1.2 ** 0.1 * (0.5 + 6 / 16) * 1.04
    assert abs(s["score"] - expected) < 1e-12


def test_rank_universe_and_matching():
    from datetime import date

    data = {
        "universe": [
            {"code": "005930", "name": "삼성전자", "market": "kospi", "price": 1, "market_cap": 900e12},
            {"code": "000001", "name": "작은회사", "market": "kospi", "price": 1, "market_cap": 1e11},
            {"code": "247540", "name": "에코프로비엠", "market": "kosdaq", "price": 1, "market_cap": 10e12},
        ],
        "treasury": KR.parse_treasury(TREASURY_HTML),
        "dividends": KR.parse_dividend_info(DIVIDEND_HTML),
        "payments": {"005930": {"2024": 4}},
    }
    r = KR.rank(data, 2024, 2025, ["kospi", "kosdaq"], today=date(2026, 1, 5))
    assert r["universe"] == 2  # under 5,000억 is out
    names = [c["name"] for c in r["companies"]]
    assert set(names) == {"삼성전자", "에코프로비엠"}
    sam = next(c for c in r["companies"] if c["code"] == "005930")
    assert sam["symbol"] == "005930.KS" and sam["buyback_count"] == 1
    assert sam["yearly"][0]["dividend"] == 9_810_767_322_200 and sam["yearly"][1]["buyback"] == 3_510_000_000_000
    assert sam["quarterly_years"] == 1
    assert next(c for c in r["companies"] if c["code"] == "247540")["symbol"] == "247540.KQ"
    assert KR.is_excluded_name("KODEX 200") and KR.is_excluded_name("하나스팩10호") and not KR.is_excluded_name("삼성전자")


def test_rank_change_uses_window_shifted_a_year():
    from datetime import date

    uni = [{"code": c, "name": c, "market": "kospi", "price": 1, "market_cap": 1e12} for c in ("111110", "222220")]
    # A returned a lot in 2021-2023 then stopped; B started big in 2024
    divs = [{"kcode": "11111", "year": y, "total": 50e9, "payout": 30.0, "name": "A"} for y in (2021, 2022, 2023)]
    divs += [{"kcode": "22222", "year": y, "total": 5e9, "payout": 30.0, "name": "B"} for y in (2021, 2022, 2023)]
    divs += [{"kcode": "22222", "year": 2024, "total": 200e9, "payout": 30.0, "name": "B"}]
    data = {"universe": uni, "treasury": [], "dividends": divs, "payments": {}}
    r = KR.rank_with_change(data, 2022, 2025, ["kospi"], today=date(2025, 6, 1))
    assert r["metric_end"] == 2024 and r["prev_window"] == {"start": 2021, "end": 2024, "metric_end": 2023}
    by = {c["code"]: c for c in r["companies"]}
    assert by["222220"]["rank"] == 1 and by["222220"]["prev_rank"] == 2
    assert by["111110"]["prev_rank"] == 1
    # amounts only count the asked window
    assert by["111110"]["dividend"] == 100e9


def test_flag_special_and_outlier_payments():
    from app.engine.dividends import flag_payments

    a = np.array([361, 361, 361, 361, 363, 365, 367, 370, 566, 372, 374, 4601], dtype=float)
    f = flag_payments(a, pd.date_range("2023-12-29", periods=12, freq="91D"))
    assert [x["flag"] for x in f] == [None] * 8 + ["special", None, None, "outlier"]
    assert abs(f[-1]["ratio"] - 4601 / 368.5) < 0.01  # median of the 8 before
    assert flag_payments(np.array([1.0, 5.0]), pd.DatetimeIndex(["2025-01-02", "2025-04-02"]))[1]["flag"] is None  # too little history to judge
    raised = flag_payments(np.array([1100, 1150, 1000, 3000, 3500, 5600, 6500, 6800], dtype=float), pd.date_range("2018-12-28", periods=8, freq="365D"))
    assert [x["flag"] for x in raised][-2:] == [None, None]


def test_regular_part_of_special_dividends():
    from app.engine.dividends import flag_payments, regular_part

    def regular(dates, amounts):
        a = np.array(amounts, dtype=float)
        return regular_part(pd.DatetimeIndex(dates), a, flag_payments(a, pd.DatetimeIndex(dates)))
    q = [d for y in (2023, 2024, 2025) for d in (f"{y}-03-30", f"{y}-06-29", f"{y}-09-29", f"{y}-12-29")]
    # paid together with the regular dividend, and on top of the regular ones
    assert regular(q, [10] * 11 + [40])[-1] == pytest.approx(10)
    assert regular(q + ["2026-01-20"], [10] * 12 + [40])[-1] == 0
    assert list(regular(q, [10] * 12)) == [10] * 12
    # two in a row that fall back, and a doubled record, are no new level
    assert list(regular(q, [10] * 9 + [90, 90, 10])[-3:]) == [10, 10, 10]
    assert regular(q + ["2026-01-05"], [10] * 11 + [90, 90])[-1] == 0
    assert regular(q + ["2026-01-05"], [10] * 7 + [90, 10, 10, 10, 90, 90])[-2:] == pytest.approx([90, 0])
    # more in spring, every year
    assert list(regular(q, [40, 10, 10, 10] * 3)) == [40, 10, 10, 10] * 3
    # once a year until lately: the large payment opens the first year of quarterly ones
    year = [f"{y}-12-28" for y in range(2019, 2025)] + ["2026-02-10", "2026-05-08", "2026-08-07", "2026-11-06"]
    assert list(regular(year, [900, 1000, 1000, 1000, 1000, 1000, 12010, 1000, 1000, 1000])[-4:]) == [1000] * 4


def test_rank_history_shifts_window_back():
    from datetime import date

    uni = [{"code": c, "name": c, "market": "kospi", "price": 1, "market_cap": 1e12} for c in ("111110", "222220")]
    divs = [{"kcode": "11111", "year": y, "total": 50e9, "payout": 30.0, "name": "A"} for y in range(2018, 2024)]
    divs += [{"kcode": "22222", "year": y, "total": 5e9 if y < 2023 else 300e9, "payout": 30.0, "name": "B"}
             for y in range(2018, 2025)]
    data = {"universe": uni, "treasury": [], "dividends": divs, "payments": {}}
    h = KR.rank_history(data, "222220", 2021, 2025, ["kospi"], shifts=3, today=date(2025, 6, 1))
    assert [(x["start"], x["end"], x["metric_end"]) for x in h] == [(2019, 2023, 2022), (2020, 2024, 2023), (2021, 2025, 2024)]
    assert [x["rank"] for x in h] == [2, 1, 1] and all(x["count"] == 2 for x in h)


def test_listed_within_the_period():
    from app.data.kr_returns import listed_within

    def y(**paid):
        return [{"year": int(k[1:]), "buyback": b, "dividend": d} for k, (b, d) in paid.items()]
    assert listed_within("2024-02-27", 2021, y(y2024=(5, 0), y2025=(0, 9)), {}) == "2024-02-27"
    assert listed_within("2025-02-05", 2021, y(y2024=(0, 9), y2025=(0, 9)), {"2025": 1}) == "2025-02-05"  # paid for 2024 after the listing
    assert listed_within("2021-02-05", 2021, y(y2024=(0, 9)), {}) is listed_within(None, 2021, [], {}) is None
    # moved from KOSDAQ
    assert listed_within("2024-01-02", 2021, y(y2021=(0, 9)), {}) is None
    assert listed_within("2024-01-02", 2021, y(y2023=(5, 0)), {}) is None
    assert listed_within("2024-01-02", 2023, y(y2024=(0, 9)), {"2019": 1, "2024": 1}) is None
