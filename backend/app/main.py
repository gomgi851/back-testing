"""FastAPI application: JSON API under /api, built frontend served at /."""

from __future__ import annotations

import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config
from .data import fundamentals, groups, holding, kr_cancel, kr_finance, kr_returns, kr_screen, kr_treasury, kr_valueup, prices, refresh, splitoffs, value
from .data.symbols import symbol_index
from .engine import dividends as DV
from .engine.backtest import BacktestError, run_backtest
from .schemas import BENCHMARKS, BacktestRequest

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("backtest")

def _prewarm_ranking() -> None:
    """Fill the cache for the ranking page's default period (last 5 years, both markets)."""
    try:
        year = time.localtime().tm_year
        kr_returns.status(year - 5, year, list(kr_returns.MARKETS))
    except Exception as e:  # never let a warm-up problem affect the server
        log.warning("ranking warm-up failed: %s", e)


def _renew(kind: str, symbol: str) -> None:
    {"price": lambda s: prices.renew(s, margin_hours=0.5), "value": value.renew, "fund": fundamentals.renew}[kind](symbol)


def _refresh_shared() -> None:
    groups.warm()
    splitoffs.studies()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Load the symbol list in the background so startup is instant.
    threading.Thread(target=symbol_index.ensure_loaded, name="symbols", daemon=True).start()
    if config.PREWARM_RANKING:
        threading.Thread(target=_prewarm_ranking, name="ranking", daemon=True).start()
    if config.REFRESH:
        refresh.start(_renew, _refresh_shared)
    yield
    if config.REFRESH:
        refresh.stop()


app = FastAPI(
    title="Backtest", version="1.0.0", docs_url="/api/docs", openapi_url="/api/openapi.json", lifespan=lifespan
)
app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.exception_handler(RequestValidationError)
async def _validation_error(_, exc: RequestValidationError):
    msgs = []
    for e in exc.errors():
        msg = str(e.get("msg", ""))
        msgs.append(msg.removeprefix("Value error, "))
    return JSONResponse(status_code=422, content={"detail": " / ".join(dict.fromkeys(msgs))})


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "symbols": len(symbol_index), "symbols_source": symbol_index.loaded_from}


@app.get("/api/search")
def search(q: str = Query(min_length=1, max_length=50), limit: int = Query(20, ge=1, le=50)) -> list[dict]:
    return [s.to_dict() for s in symbol_index.search(q, limit)]


@app.get("/api/benchmarks")
def benchmarks() -> list[dict]:
    return [{"symbol": k, "name": v} for k, v in BENCHMARKS.items()]


def _parse_symbols(symbols: str) -> list[str]:
    syms = list(dict.fromkeys(symbol_index.resolve(x) for x in symbols.split(",") if x.strip()))
    if not syms:
        raise HTTPException(400, "종목을 지정해 주세요.")
    if len(syms) > config.MAX_ASSETS:
        raise HTTPException(400, f"한 번에 최대 {config.MAX_ASSETS}개까지 조회할 수 있습니다.")
    return [x for x in syms if prices.currency_of(x) is not None]


def _display_name(sym: str) -> str:
    info = symbol_index.get(sym)
    return (info.alias or info.name) if info else sym


@app.get("/api/dividends")
def get_dividends(symbols: str = Query(..., max_length=400, description="쉼표로 구분한 종목 코드")) -> dict:
    """Dividend profile and full payment history per symbol (today's data)."""
    syms = _parse_symbols(symbols)

    def load(s: str):
        try:
            return prices.get_history(s)
        except prices.DataNotFound:
            return None

    with ThreadPoolExecutor(max_workers=min(6, len(syms) or 1)) as ex:
        hist = dict(zip(syms, ex.map(load, syms)))
    items = {}
    for s in syms:
        h = hist[s]
        if h is None:
            items[s] = {"symbol": s, "name": _display_name(s), "error": "가격 데이터를 가져오지 못했습니다."}
            continue
        df = h.df
        items[s] = {
            "symbol": s,
            "name": _display_name(s),
            "currency": prices.currency_of(s),
            "last_date": df.index[-1].strftime("%Y-%m-%d"),
            "last_close": float(df["close"].iloc[-1]),
            "data_start": df.index[0].strftime("%Y-%m-%d"),
            "profile": DV.asset_profile(df, df.index[-1]),
            "history": DV.payment_history(df),
        }
    return {"items": items}


@app.get("/api/fundamentals")
def get_fundamentals(symbols: str = Query(..., max_length=400, description="쉼표로 구분한 종목 코드")) -> dict:
    """Shareholder-return data (dividends paid, buybacks, share count) per symbol."""
    items = fundamentals.get_many(_parse_symbols(symbols))
    for sym, f in items.items():
        f["name"] = _display_name(sym)
    return {"items": items}


def _ranking_args(start: int | None, end: int | None, markets: str) -> tuple[int, int, list[str]]:
    this_year = time.localtime().tm_year
    end = end or this_year
    start = start or end - 5
    if not (kr_returns.FIRST_YEAR <= start <= end <= this_year):
        raise HTTPException(400, f"기간은 {kr_returns.FIRST_YEAR}년부터 올해까지, 시작 ≤ 종료로 정해 주세요.")
    if end - start > 15:
        raise HTTPException(400, "기간은 최대 16년까지 조회할 수 있습니다.")
    ms = [m for m in kr_returns.MARKETS if m in {x.strip().lower() for x in markets.split(",")}]
    if not ms:
        raise HTTPException(400, "시장(kospi, kosdaq)을 하나 이상 고르세요.")
    return start, end, ms


@app.get("/api/kr-returns")
def kr_returns_ranking(
    start: int | None = Query(None, description="시작 연도"),
    end: int | None = Query(None, description="종료 연도"),
    markets: str = Query("kospi,kosdaq", max_length=40),
) -> dict:
    """Korean shareholder-return ranking. Returns progress while the data is being collected."""
    start, end, ms = _ranking_args(start, end, markets)
    first = max(kr_returns.FIRST_YEAR, start - 1)  # one more year for the rank change
    st = kr_returns.status(first, end, ms)
    if not st["ready"]:
        return {"status": "loading", **st}
    data = kr_returns.load(first, end, ms)
    out = kr_returns.rank_with_change(data, start, end, ms)
    days = kr_screen.listing_days([c["code"] for c in out["companies"]])
    for c in out["companies"]:
        c["listed"] = kr_returns.listed_within(days.get(c["code"]), start, c["yearly"], data["payments"].get(c["code"]) or {})
    return {"status": "ready", "refreshing": st.get("refreshing", False), **out}


@app.get("/api/kr-screen")
def get_kr_screen() -> dict:
    """Valuation, returns and structure of every company in the ranking's universe."""
    return kr_treasury.beside(kr_screen.screen())


@app.get("/api/kr-cancel")
def get_kr_cancel() -> dict:
    """Share cancellations decided since 2021 next to the buybacks, per company."""
    return kr_cancel.overview()


@app.get("/api/kr-cancel/{code}")
def get_kr_cancel_company(code: str) -> dict:
    """The same for one company; ``company`` is None when it has neither, or is not covered."""
    if not re.fullmatch(r"\d[0-9A-Z]{5}", code):
        raise HTTPException(400, "종목 코드는 6자리입니다.")
    out = kr_cancel.overview()
    if out["status"] != "ready":
        return out
    return {k: v for k, v in out.items() if k != "companies"} | {
        "company": next((c for c in out["companies"] if c["code"] == code), None)}


@app.get("/api/kr-treasury")
def get_kr_treasury() -> dict:
    """Shares companies hold of themselves, less those they have decided to cancel."""
    return {k: v for k, v in kr_treasury.overview().items() if k != "read"}


@app.get("/api/kr-treasury/{code}")
def get_kr_treasury_company(code: str) -> dict:
    if not re.fullmatch(r"\d[0-9A-Z]{5}", code):
        raise HTTPException(400, "종목 코드는 6자리입니다.")
    return kr_treasury.company(code)


@app.get("/api/kr-valueup")
def get_kr_valueup() -> dict:
    """Targets companies set in their value-up plans next to what they achieved."""
    return kr_valueup.overview()


@app.get("/api/kr-valueup/{code}")
def get_kr_valueup_company(code: str) -> dict:
    """One company with the text of its plan; ``company`` is None when it filed none, see ``covered``."""
    if not re.fullmatch(r"\d[0-9A-Z]{5}", code):
        raise HTTPException(400, "종목 코드는 6자리입니다.")
    return kr_valueup.company(code)


@app.get("/api/kr-returns/{code}/history")
def kr_returns_company_history(
    code: str,
    start: int | None = Query(None),
    end: int | None = Query(None),
    markets: str = Query("kospi,kosdaq", max_length=40),
    shifts: int = Query(5, ge=2, le=8),
) -> dict:
    """The company's rank over the same-length window shifted back year by year."""
    if not re.fullmatch(r"\d[0-9A-Z]{5}", code):
        raise HTTPException(400, "종목 코드는 6자리입니다.")
    start, end, ms = _ranking_args(start, end, markets)
    first = max(kr_returns.FIRST_YEAR, start - shifts + 1)
    st = kr_returns.status(first, end, ms)
    if not st["ready"]:
        return {"status": "loading", **st}
    data = kr_returns.load(first, end, ms)
    return {"status": "ready", "history": kr_returns.rank_history(data, code, start, end, ms, shifts)}


@app.get("/api/kr-returns/{code}")
def kr_returns_company(
    code: str,
    start: int | None = Query(None),
    end: int | None = Query(None),
) -> dict:
    """Buyback disclosures and yearly dividends of one company in the ranking."""
    if not re.fullmatch(r"\d[0-9A-Z]{5}", code):
        raise HTTPException(400, "종목 코드는 6자리입니다.")
    start, end, ms = _ranking_args(start, end, "kospi,kosdaq")
    st = kr_returns.status(start, end, ms)
    if not st["ready"]:  # an empty answer would read as "never paid anything"
        return {"status": "loading", "error": st["error"], "treasury": [], "dividends": []}
    years = (kr_finance.cached([code]).get(code) or {}).get("years") or []
    return {"status": "ready", "error": None, **kr_returns.company_events(kr_returns.load(start, end, ms), code),
            # per-share dividends of the yearly results, for years the filings leave out
            "dps": {r["year"]: r["dps"] for r in years if r["month"] == 12 and r.get("dps")}}


@app.get("/api/value")
def get_value(symbols: str = Query(..., max_length=400, description="쉼표로 구분한 종목 코드")) -> dict:
    """Buffett-style checklist, owner earnings and intrinsic value per symbol."""
    items = value.get_many(_parse_symbols(symbols))
    for sym, v in items.items():
        v["name"] = _display_name(sym)
    return {"items": items}


@app.get("/api/groups")
def get_groups() -> dict:
    """Headline structure numbers per business group (``loading`` while data is being fetched)."""
    return groups.overview()


@app.get("/api/groups/{group}")
def get_group(group: str) -> dict:
    """Ownership links, listed stakes and look-through stakes of one business group."""
    if group not in groups.GROUPS:
        raise HTTPException(404, "없는 그룹입니다.")
    try:
        return groups.get(group)
    except Exception as e:  # network or layout problem at the source
        log.warning("group %s failed: %s", group, e)
        raise HTTPException(502, "지분 정보를 가져오지 못했습니다. 잠시 후 다시 시도해 주세요.") from e


@app.get("/api/groups/{group}/discounts")
def get_group_discounts(group: str) -> dict:
    """How far the group's holding companies traded below their listed stakes, weekly over three years."""
    if group not in groups.GROUPS:
        raise HTTPException(404, "없는 그룹입니다.")
    try:
        return holding.get(group)
    except Exception as e:  # network or layout problem at the source
        log.warning("discounts of %s failed: %s", group, e)
        raise HTTPException(502, "주가나 지분 정보를 가져오지 못했습니다. 잠시 후 다시 시도해 주세요.") from e


@app.get("/api/splits")
def get_splits() -> dict:
    """Case studies: what shareholders got after physical split-offs and spin-offs."""
    return {"cases": [c | {"parent_name": _display_name(c["parent"])} for c in splitoffs.studies()]}


@app.get("/api/kr-risk")
def get_kr_risk(symbols: str = Query(..., max_length=400, description="쉼표로 구분한 종목 코드")) -> dict:
    """Korean-market warning signs (split-offs, duplicate listing, control gap) per Korean symbol."""
    items = {s: groups.risk(s) for s in _parse_symbols(symbols)}
    return {"items": {s: r for s, r in items.items() if r}}


@app.get("/api/symbol/{symbol}")
def symbol_info(symbol: str) -> dict:
    """Validate a symbol and report the date range of its data."""
    sym = symbol_index.resolve(symbol)
    if prices.currency_of(sym) is None:
        raise HTTPException(400, "한국(.KS/.KQ)과 미국 종목만 지원합니다.")
    try:
        h = prices.get_history(sym)
    except prices.DataNotFound:
        raise HTTPException(404, f"'{symbol}' 종목의 데이터를 찾을 수 없습니다.")
    info = symbol_index.get(sym)
    return {
        "symbol": sym,
        "name": info.name if info else sym,
        "market": info.market if info else None,
        "currency": prices.currency_of(sym),
        "data_start": h.df.index[0].strftime("%Y-%m-%d"),
        "data_end": h.df.index[-1].strftime("%Y-%m-%d"),
    }


@app.post("/api/backtest")
def backtest(req: BacktestRequest) -> dict:
    for p in req.portfolios:
        for a in p.allocations:
            a.symbol = symbol_index.resolve(a.symbol)

    def lookup(s: str) -> str | None:
        info = symbol_index.get(s)
        return (info.alias or info.name) if info else None  # Korean alias (애플) when we have one

    t0 = time.perf_counter()
    try:
        result = run_backtest(req, prices.get_many, lookup)
    except BacktestError as e:
        raise HTTPException(400, str(e))
    log.info("backtest done in %.2fs", time.perf_counter() - t0)
    return result


# --------------------------------------------------------------------------- #
# Frontend (single page app)
# --------------------------------------------------------------------------- #

if config.STATIC_DIR.is_dir():
    assets_dir = config.STATIC_DIR / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        f = (config.STATIC_DIR / path).resolve()
        if path and f.is_file() and config.STATIC_DIR.resolve() in f.parents:
            return FileResponse(f)
        return FileResponse(config.STATIC_DIR / "index.html")
