from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from . import config

BENCHMARKS = {
    "^KS11": "코스피",
    "^GSPC": "S&P 500",
    "^SP500TR": "S&P 500 TR",
    "^KQ11": "코스닥",
    "^IXIC": "나스닥 종합",
}


class Allocation(BaseModel):
    symbol: str = Field(min_length=1, max_length=20)
    weight: float = Field(ge=0, le=100)


class Portfolio(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    allocations: list[Allocation] = Field(min_length=1, max_length=config.MAX_ASSETS)

    @model_validator(mode="after")
    def check_weights(self) -> "Portfolio":
        total = sum(a.weight for a in self.allocations)
        if abs(total - 100.0) > 0.01:
            raise ValueError(f"'{self.name}' 비중 합계가 100%가 아닙니다 (현재 {total:g}%).")
        return self


class BacktestRequest(BaseModel):
    portfolios: list[Portfolio] = Field(min_length=1, max_length=config.MAX_PORTFOLIOS)
    benchmarks: list[str] = Field(default_factory=lambda: ["^KS11", "^GSPC"], max_length=config.MAX_BENCHMARKS)
    start: dt.date | None = None
    end: dt.date | None = None
    initial_amount: float = Field(default=10_000_000, gt=0, le=1e14)
    contribution_amount: float = Field(default=0, ge=0, le=1e13)
    contribution_frequency: Literal["none", "monthly", "quarterly", "annual"] = "none"
    rebalance: Literal["none", "monthly", "quarterly", "semiannual", "annual"] = "annual"
    dividends: Literal["reinvest", "cash"] = "reinvest"
    base_currency: Literal["KRW", "USD"] = "KRW"

    @field_validator("benchmarks")
    @classmethod
    def check_benchmarks(cls, v: list[str]) -> list[str]:
        unknown = [b for b in v if b not in BENCHMARKS]
        if unknown:
            raise ValueError(f"지원하지 않는 벤치마크: {', '.join(unknown)}")
        return list(dict.fromkeys(v))

    @model_validator(mode="after")
    def check_dates(self) -> "BacktestRequest":
        if self.start and self.end and self.start >= self.end:
            raise ValueError("시작일은 종료일보다 앞서야 합니다.")
        return self
