"""Corporate splits of the large Korean groups and what the parent's shareholders got.

* physical split-off (물적분할): the new company belongs 100% to the parent; shareholders get no
  shares of it. If it is listed later, that is the "split-off listing" (쪼개기 상장).
* spin-off (인적분할): shareholders receive shares of the new company in proportion.

Dates and ratios were checked against news reports and company releases (``source``); listing
dates also match the first day of our price data. Returns are computed from our own prices and
exclude dividends, for the parent as well as for KOSPI.

Yahoo adjusts the old prices of a spun-off parent by the share-count ratio only, so its series
loses the value of the new shares. ``Spin`` holds what is needed to value one old share as the
basket it became.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import pandas as pd

from .. import config
from .prices import DataNotFound, get_history, versions
from .refresh import touch

KOSPI = "^KS11"


@dataclass(frozen=True)
class Spin:
    relisted: str  # first trading day after the split
    last_price: float  # actual close before the trading halt (won)
    basket: tuple[tuple[str, float], ...]  # shares received per old share


@dataclass(frozen=True)
class Case:
    id: str
    kind: str  # "physical" | "spinoff"
    group: str
    parent: str
    child_name: str
    business: str
    announced: str  # day the plan became public
    listed: str | None  # listing day of the new company
    child: str | None
    note: str
    source: str
    spin: Spin | None = None


CASES: tuple[Case, ...] = (
    Case("lgchem", "physical", "lg", "051910.KS", "LG에너지솔루션", "배터리", "2020-09-17", "2022-01-27", "373220.KS",
         "성장 기대가 컸던 배터리 사업을 100% 자회사로 떼어낸 뒤 16개월 만에 상장했어요. 물적분할 논란이 커진 대표 사례예요.",
         "https://news.bizwatch.co.kr/article/industry/2020/09/21/0020"),
    Case("skiet", "physical", "sk", "096770.KS", "SK아이이테크놀로지", "분리막 소재", "2019-02-27", "2021-05-11", "361610.KS",
         "분할·상장했던 자회사를 다시 합치는 중이에요. 2026년 12월 22일 합병이 승인됐고 합병기일은 2027년 2월 1일이에요.",
         "https://www.segye.com/newsView/20261222518736"),
    Case("skon", "physical", "sk", "096770.KS", "SK온", "배터리", "2021-08-04", None, None,
         "이사회가 8월 3일 의결하고 4일 공개했어요. 자회사는 상장하지 않았어요.",
         "https://zdnet.co.kr/view/?no=20210804102426"),
    Case("skbs", "physical", "sk", "285130.KS", "SK바이오사이언스", "백신", "2018-05-02", "2021-03-18", "302440.KS",
         "백신 사업을 떼어내 코로나19 시기에 상장했어요.",
         "https://www.ajunews.com/view/20180502171810311"),
    Case("hhi", "physical", "hd", "009540.KS", "HD현대중공업", "조선", "2019-01-31", "2021-09-17", "329180.KS",
         "기존 현대중공업이 중간지주사(현 HD한국조선해양)로 남고 조선 사업을 떼어 상장했어요.",
         "https://www.hankyung.com/amp/201901312768Y"),
    Case("posco", "physical", "posco", "005490.KS", "포스코", "철강", "2021-12-10", None, None,
         "지주사로 바꾸며 철강 사업을 떼어냈지만, 철강 자회사는 비상장으로 유지한다고 밝혔어요.",
         "https://economist.co.kr/article/view/ecn202112100054"),
    Case("skt", "spinoff", "sk", "017670.KS", "SK스퀘어", "반도체·ICT 투자", "2021-06-10", "2021-11-29", "402340.KS",
         "주식도 5대 1로 액면분할했어요. SK하이닉스 지분은 SK스퀘어로 갔어요.",
         "https://news.sktelecom.com/131370",
         Spin("2021-11-29", 309_500, (("017670.KS", 5 * 0.6073625), ("402340.KS", 5 * 0.3926375)))),
    Case("lx", "spinoff", "lg", "003550.KS", "LX홀딩스", "상사·건자재·반도체 설계", "2020-11-26", "2021-05-27", "383800.KS",
         "구본준 회장 쪽으로 계열을 분리한 분할이에요. LX홀딩스는 5대 1 액면분할을 함께 했어요.",
         "https://lg.co.kr/media/release/22752",
         Spin("2021-05-27", 126_500, (("003550.KS", 0.9115879), ("383800.KS", 5 * 0.0884121)))),
    Case("epis", "spinoff", "samsung", "207940.KS", "삼성에피스홀딩스", "바이오시밀러", "2025-05-22", "2025-11-24", "0126Z0.KS",
         "위탁생산과 바이오시밀러 사업을 나눴어요. 삼성바이오에피스를 5년간 따로 상장하지 않겠다고 확약했어요.",
         "https://v.daum.net/v/20250522082716264?f=p",
         Spin("2025-11-24", 1_221_000, (("207940.KS", 0.6503913), ("0126Z0.KS", 0.3496087)))),
)


def holder_value(case: Case, closes: dict[str, pd.Series]) -> pd.Series:
    """Value over time of what the holder of one (old) parent share owns, dividends excluded."""
    parent = closes[case.parent]
    if case.spin is None:
        return parent
    day = pd.Timestamp(case.spin.relisted)
    before = parent[parent.index < day]
    before = before * (case.spin.last_price / before.iloc[-1])
    basket = pd.concat({s: closes[s] for s, _ in case.spin.basket}, axis=1)
    # a new stock's data can start a day or two late: wait until every part has a price
    basket = basket[basket.index >= day].ffill().dropna()
    after = sum(basket[s] * n for s, n in case.spin.basket)
    return pd.concat([before, after])


def _change(s: pd.Series, start: pd.Timestamp, end: pd.Timestamp | None) -> float | None:
    """Return from the last value on or before ``start`` to the last on or before ``end``."""
    if end is not None and end > s.index[-1]:
        return None
    a = s[s.index <= start]
    b = s if end is None else s[s.index <= end]
    if a.empty or b.empty or not a.iloc[-1]:
        return None
    return round(float(b.iloc[-1] / a.iloc[-1] - 1), 4)


def study(case: Case, closes: dict[str, pd.Series]) -> dict:
    value = holder_value(case, closes)
    kospi = closes[KOSPI]
    announced = pd.Timestamp(case.announced)
    base = value.index[value.index < announced][-1]  # last close before the plan was public
    windows = {"m6": base + pd.DateOffset(months=6), "y1": base + pd.DateOffset(years=1),
               "y3": base + pd.DateOffset(years=3), "now": None}
    returns = {}
    for k, end in windows.items():
        v = _change(value, base, end)
        m = _change(kospi, base, end)
        returns[k] = {"holder": v, "kospi": m, "excess": round(v - m, 4) if v is not None and m is not None else None}

    out = {k: getattr(case, k) for k in ("id", "kind", "group", "parent", "child", "child_name", "business",
                                         "announced", "listed", "note", "source")}
    out |= {"base_date": base.strftime("%Y-%m-%d"), "last_date": value.index[-1].strftime("%Y-%m-%d"),
            "returns": returns, "child_return": None}
    if case.child and case.child in closes and len(closes[case.child]):
        c = closes[case.child]
        out["child_return"] = round(float(c.iloc[-1] / c.iloc[0] - 1), 4)

    both = pd.concat({"v": value, "k": kospi}, axis=1).ffill().dropna()
    both = both[both.index >= base]
    weekly = both.groupby(both.index.to_period("W")).tail(1)
    if weekly.index[0] != both.index[0]:
        weekly = pd.concat([both.iloc[:1], weekly])
    out["chart"] = {
        "dates": [d.strftime("%Y-%m-%d") for d in weekly.index],
        "holder": [round(x, 2) for x in weekly["v"] / both["v"].iloc[0] * 100],
        "kospi": [round(x, 2) for x in weekly["k"] / both["k"].iloc[0] * 100],
    }
    return out


_studies: tuple[tuple, list[dict]] | None = None  # (price versions, result)


def studies() -> list[dict]:
    """Every case, computed again only when a price history has been renewed."""
    global _studies
    symbols = {KOSPI} | {c.parent for c in CASES} | {c.child for c in CASES if c.child}
    for s in symbols:
        touch("price", s)  # kept fresh by the refresh rounds even while the result is reused
    now = versions(sorted(symbols))
    fresh = None not in now and time.time() - min(now) < config.PRICE_TTL_HOURS * 3600
    if _studies and _studies[0] == now and fresh:
        return _studies[1]
    out = _compute(symbols)
    _studies = (now, out)
    return out


def _compute(symbols: set[str]) -> list[dict]:

    def load(s: str) -> pd.Series | None:
        try:
            return get_history(s).df["close"]
        except DataNotFound:
            return None

    names = sorted(symbols)
    with ThreadPoolExecutor(max_workers=6) as ex:
        closes = {s: c for s, c in zip(names, ex.map(load, names)) if c is not None}
    out = []
    for case in CASES:
        need = {case.parent, KOSPI} | ({s for s, _ in case.spin.basket} if case.spin else set())
        if need <= set(closes):
            out.append(study(case, closes))
    return out


def spin_note(symbol: str, start: pd.Timestamp, end: pd.Timestamp) -> str | None:
    """Warning for a backtest that holds a parent through its spin-off."""
    for c in CASES:
        if c.spin and c.parent == symbol and start < pd.Timestamp(c.spin.relisted) <= end:
            return (f"{symbol}: {c.spin.relisted} 인적분할로 받은 {c.child_name} 주식의 가치가 가격 데이터에 빠져 있어, "
                    "실제 주주의 수익보다 낮게 계산됩니다. 기업구조 페이지에서 받은 주식까지 합친 수익을 볼 수 있어요.")
    return None
