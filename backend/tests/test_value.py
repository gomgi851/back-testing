import numpy as np
import pandas as pd

from app.data import value as V


def raw_company(**over):
    years = {}
    for i, y in enumerate(range(2021, 2025)):
        ni = 100.0 * 1.1**i
        years[str(y)] = {
            "revenue": 500.0 * 1.1**i, "gross_profit": 250.0 * 1.1**i, "operating_income": 125.0 * 1.1**i,
            "net_income": ni, "equity": 500.0 + 30 * i, "total_debt": 150.0, "cash": 80.0, "shares": 100.0 - i,
            "operating_cf": ni * 1.2, "capex": -30.0, "dna": 20.0, "dividends_paid": -40.0,
        }
    raw = {"symbol": "X", "currency": "USD", "financial_currency": "USD", "shares_outstanding": 97.0,
           "sector": "Consumer Defensive", "years": years}
    raw.update(over)
    return raw


def prices():
    idx = pd.bdate_range("2014-01-01", "2025-06-30")
    close = pd.Series(np.linspace(10, 60, len(idx)), index=idx)
    return pd.DataFrame({"close": close, "dividend": 0.0, "split": 1.0})


def test_quality_company_passes_the_checklist():
    v = V.analyze(raw_company(), prices())
    st = {c["key"]: c["status"] for c in v["checks"]}
    assert st == {"roe": "pass", "gross_margin": "pass", "operating_margin": "pass", "debt": "pass",
                  "earnings": "pass", "owner_earnings": "pass", "capex": "pass", "retained": "pass", "shares": "pass"}
    assert v["score"] == 9 and v["score_max"] == 9
    oe = v["annual"][-1]["owner_earnings"]
    assert abs(oe - (100 * 1.1**3 + 20 - 30)) < 1e-9
    val = v["valuation"]
    assert abs(val["market_cap"] - 60 * 97) < 1e-6
    assert val["net_cash"] == -70
    assert 0 <= val["suggested_growth"] <= 0.12
    assert abs(val["intrinsic_value"] - (V.dcf(val["owner_earnings_base"], val["suggested_growth"], 0.10, 0.025) - 70)) < 1e-6
    assert v["cagr_10y"] is not None and v["cagr_20y"] is None


def test_weak_company_and_financials():
    raw = raw_company()
    raw["years"]["2023"]["net_income"] = -10.0  # a loss year
    for y in raw["years"].values():
        y["total_debt"] = 2000.0
        y["capex"] = -200.0
    v = V.analyze(raw, prices())
    st = {c["key"]: c["status"] for c in v["checks"]}
    assert st["earnings"] == "fail" and st["debt"] == "fail" and st["capex"] == "fail"
    bank = V.analyze({**raw, "sector": "Financial Services"}, prices())
    assert next(c for c in bank["checks"] if c["key"] == "debt")["status"] == "na"


def test_dcf_and_no_financials():
    assert V.dcf(100, 0.0, 0.10, 0.0, years=10) == V.dcf(100, 0.0, 0.10, 0.0, years=10)
    # zero growth, zero terminal growth: a perpetuity worth base / r
    assert abs(V.dcf(100, 0.0, 0.10, 0.0) - 1000) < 1e-6
    assert V.dcf(100, 0.05, 0.03, 0.03) is None  # discount must beat terminal growth
    etf = V.analyze({"symbol": "SPY", "quote_type": "ETF", "years": {}}, prices())
    assert etf["available"] is False and "reason" in etf
