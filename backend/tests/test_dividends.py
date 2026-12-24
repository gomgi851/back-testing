import datetime as dt

import numpy as np
import pandas as pd
import pytest

from app.data.fundamentals import shares_by_year, summarize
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
    assert summarize({"symbol": "SPY", "quote_type": "ETF"}, None, 2025)["available"] is False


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
    f = flag_payments(a)
    assert [x["flag"] for x in f] == [None] * 8 + ["special", None, None, "outlier"]
    assert abs(f[-1]["ratio"] - 4601 / 368.5) < 0.01  # median of the 8 before
    assert flag_payments(np.array([1.0, 5.0]))[1]["flag"] is None  # too little history to judge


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
