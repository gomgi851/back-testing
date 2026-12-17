# 포트폴리오 백테스트 (KR·US)

한국·미국 주식과 ETF를 자유롭게 섞은 포트폴리오를 과거 데이터로 검증하는 웹 서비스입니다.
**액면분할·병합, 배당 재투자, 일별 환율**까지 반영한 총수익(Total Return)을 계산하고, 코스피·S&P 500과 비교합니다.

![스크린샷](docs/screenshot.png)

> 투자 판단의 근거로 사용하지 마세요. 무료 데이터(Yahoo Finance 등) 기반이며 세금·수수료·슬리피지는 반영하지 않습니다.

## 주요 기능

- **자유로운 구성**: `애플 30% + 삼성전자 70%`처럼 한국·미국 종목을 한 포트폴리오에 섞습니다. 종목은 최대 25개입니다.
- **종목 검색**: 한글명·코드·영문 모두 됩니다(`삼성전자`, `005930`, `애플`, `SPY`). 결과는 시가총액 순으로 나옵니다.
- **분할·병합 자동 반영**: 액면분할, 병합, 무상증자가 있어도 수익률이 끊기지 않습니다.
- **배당**: 배당락일 기준으로 재투자(총수익)하거나 현금으로 보유합니다.
- **배당 지급 내역**: 지급 건마다 당시 기준 주당 배당금, 보유 주수, 받은 금액(원화 환산 포함)을 보여주고 CSV로 내려받을 수 있습니다.
- **환율**: 원화/달러 기준통화를 고를 수 있습니다. 해외 자산은 일별 USD/KRW 환율로 환산합니다.
- **벤치마크**: 코스피, S&P 500, S&P 500 TR(배당 포함), 코스닥, 나스닥과 비교합니다.
- **운용 방식**: 거치식과 정기 적립식(매월/분기/연)을 지원합니다. 리밸런싱 주기는 없음/월/분기/반기/연 중에서 고릅니다.
- **지표**: CAGR, IRR, 누적 수익률, 변동성, MDD, 샤프·소르티노를 계산합니다. 연도별·월별 수익률(히트맵), 하락 구간 Top 5, 종목별 가격수익률과 총수익률 비교, 비중 변화도 보여줍니다.
- **공유와 저장**: 설정이 URL에 담겨 링크로 공유됩니다. 브라우저에도 자동 저장됩니다. 결과는 CSV로 내보낼 수 있습니다.

## 빠른 시작

### Docker (권장)

```bash
docker compose up -d --build
# → http://localhost:8000
```

이미지 하나에 API와 프론트엔드가 함께 들어 있습니다. 가격 캐시는 `backtest-data` 볼륨(`/data`)에 저장됩니다.
Render, Fly.io, Railway, 일반 VPS처럼 Docker를 실행할 수 있는 곳이면 그대로 배포됩니다. 컨테이너는 `PORT` 환경변수를 따릅니다.

### 로컬 개발

필요한 것: Python 3.11+, Node 20+

```bash
# 백엔드
python -m venv .venv
.venv/Scripts/pip install -r backend/requirements-dev.txt        # macOS/Linux: .venv/bin/pip
cd backend && ../.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000

# 프론트엔드 (다른 터미널)
cd frontend && npm install && npm run dev                          # http://localhost:5173 (/api → 8000 프록시)
```

`npm run build`로 빌드하면 백엔드가 `frontend/dist`를 직접 서빙합니다. 이때는 http://localhost:8000 하나만 띄우면 됩니다.

처음 실행하면 백그라운드에서 종목 목록(약 1만 6천 개)을 받습니다. 처음 조회하는 종목은 가격 데이터를 받느라 몇 초 걸립니다. 받은 데이터는 SQLite에 캐시됩니다.

### 테스트

```bash
cd backend && ../.venv/Scripts/python -m pytest -q
cd frontend && npm run build        # 타입 검사 + 빌드
```

GitHub Actions(`.github/workflows/ci.yml`)가 push와 PR마다 위 두 가지를 실행합니다.

## 계산 방식

| 항목 | 방식 |
|---|---|
| 가격 | 분할 조정 종가(배당 미조정)를 씁니다. 보유 수량도 분할 조정 단위라서 분할·병합일에 가격이 튀지 않습니다. |
| 배당 | 배당락일에 `보유 수량 × 주당 배당금`을 받습니다. 재투자 모드는 당일 종가로 같은 종목을 추가 매수하고, 현금 모드는 무이자 현금으로 보유합니다. |
| 총수익 지수 | `TR_t = TR_{t-1} × (P_t + D_t) / P_{t-1}` |
| 배당 내역 | 분할 조정된 수량과 주당 배당금을 그 이후의 분할 비율로 되돌려 당시 기준 값으로 보여줍니다. 받은 금액은 같습니다. |
| 환율 | 자산 통화와 기준통화가 다르면 당일 USD/KRW 종가로 환산합니다. 배당도 배당락일 환율로 환산합니다. |
| 거래일 | 한·미 거래일의 합집합을 씁니다. 휴장일에는 직전 가격을 유지합니다. |
| 적립·리밸런싱 | 각 주기의 첫 거래일 종가에 실행합니다. 적립금은 목표 비중대로 매수합니다. |
| 기간 | 선택한 모든 종목·벤치마크(+환율)의 데이터가 있는 공통 기간만 씁니다. 시작일이 조정되면 알려줍니다. |
| 지표 | CAGR은 시간가중(TWR)이라 적립금의 영향을 받지 않습니다. IRR은 금액가중(XIRR)입니다. 변동성·샤프·소르티노는 월간 수익률 기준이며 무위험수익률은 0%로 둡니다. |

### 검증 (실데이터, 2010~2025)

엔진이 계산한 총수익을 Yahoo가 배당을 조정해 제공하는 종가(Adj Close)와 비교했습니다. 두 값은 서로 독립적으로 계산된 것입니다.

| 종목 | 엔진 총수익 | Yahoo 배당조정 | 가격만 |
|---|---|---|---|
| AAPL | 42.36배 | 42.55배 | 35.57배 |
| 삼성전자 (2015~) | 5.85배 | 5.86배 | 4.51배 |
| KO (2000~) | 5.13배 | 5.15배 | 2.48배 |
| KODEX 200 | 3.56배 | 3.55배 | 2.68배 |

차이는 0.5% 이내입니다. Yahoo는 전일 종가 기준 비율로 배당을 조정하고, 엔진은 배당락일 종가로 실제 재투자하기 때문에 생기는 차이입니다.

그 밖의 확인 사항:
- 삼성전자 2018년 50:1 액면분할일에 수익률이 왜곡되지 않습니다.
- SPY 100% 포트폴리오의 CAGR(14.57%)이 S&P 500 TR 지수(14.69%)와 거의 같습니다.

## 데이터 출처와 한계

| 데이터 | 출처 |
|---|---|
| 가격·배당·분할 | Yahoo Finance (`yfinance`) |
| 환율 | Yahoo `USDKRW=X` |
| 국내 종목 목록 | KRX KIND 상장법인 목록, 네이버 금융 ETF 목록 |
| 미국 종목 목록 | NASDAQ Trader `nasdaqtraded.txt` |
| 검색 순위(시가총액)·한글명 | 네이버 증권 |

- Yahoo Finance는 비공식 API라 차단되거나 형식이 바뀔 수 있습니다. 데이터는 SQLite에 캐시되고 12시간마다 갱신됩니다. 갱신에 실패하면 캐시된 데이터를 쓰고 그 사실을 화면에 알립니다.
- 환율 데이터는 2003-12부터 있습니다. 원화 기준으로 미국 자산을 넣으면 시작일이 그 이후로 제한됩니다. 하루짜리 오류 틱은 5일 중앙값 필터로 제거합니다.
- 상장폐지 종목은 Yahoo에서 대부분 사라지므로 **생존편향**이 있습니다. 데이터가 중간에 끊긴 종목은 경고합니다.
- 코스피·코스닥·나스닥·S&P 500 지수는 배당이 빠진 **가격지수**입니다. 배당 포함 비교에는 `S&P 500 TR`을 쓰세요. 코스피 TR은 무료 소스가 없습니다.
- 다음 경우 결과 상단에 경고가 뜹니다:
  - 분할 기록 없이 하루 +100% 또는 -60% 넘게 움직인 날 (분할 누락 의심)
  - 주가의 30%를 넘는 배당 (특별배당이거나 데이터 오류)
- 개인 사용을 전제로 한 무료 데이터입니다. 공개 서비스로 운영하려면 각 데이터의 이용약관을 확인하세요. 유료 데이터 소스(Polygon, Tiingo, EODHD, KRX 정보데이터 등)로 바꾸는 것을 권장합니다. 바꿀 곳은 `backend/app/data/prices.py`의 `_download` 한 곳입니다.

## 구조

```
backend/app
  main.py              FastAPI: /api/* + SPA 정적 파일 서빙
  schemas.py           요청 검증 (비중 합계 100%, 벤치마크 목록 등)
  db.py                SQLite 캐시 (가격, 종목 목록)
  data/prices.py       Yahoo 일별 가격·배당·분할 수집/정규화/캐시, 환율 스파이크 필터
  data/symbols.py      종목 목록 수집 + 검색 + 시가총액 순위
  engine/backtest.py   시뮬레이션 (배당, 적립, 리밸런싱, 환율, 배당 내역)
  engine/metrics.py    TWR·CAGR·IRR·변동성·샤프·소르티노·MDD·하락 구간
backend/tests          엔진·API 테스트 (pytest)
frontend/src
  App.tsx              레이아웃, 실행 흐름
  components/          Builder(설정 패널), SymbolSearch(자동완성), Results(결과 + 탭), EChart
  charts.ts            ECharts 옵션 (성장, 낙폭, 연도별, 배당)
  config.ts            입력 상태, 예시 프리셋, 요청 변환, URL/로컬 저장
```

기술 스택: Python 3.11 · FastAPI · pandas · yfinance · SQLite / React 19 · TypeScript · Vite · ECharts

## API

서버를 띄우면 `/api/docs`에서 OpenAPI 문서를 볼 수 있습니다.

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/api/health` | 상태 확인 |
| GET | `/api/search?q=삼성` | 종목 검색 |
| GET | `/api/benchmarks` | 벤치마크 목록 |
| GET | `/api/symbol/{symbol}` | 종목 정보 |
| POST | `/api/backtest` | 백테스트 실행 |

```bash
curl -X POST localhost:8000/api/backtest -H 'Content-Type: application/json' -d '{
  "portfolios": [{"name": "내 포트폴리오", "allocations": [
    {"symbol": "AAPL", "weight": 30}, {"symbol": "005930", "weight": 70}]}],
  "benchmarks": ["^KS11", "^GSPC"],
  "start": "2015-01-01", "initial_amount": 10000000,
  "rebalance": "annual", "dividends": "reinvest", "base_currency": "KRW"
}'
```

## 환경변수

| 변수 | 기본값 | 설명 |
|---|---|---|
| `BT_DATA_DIR` | `backend/data` | SQLite 캐시 위치 |
| `BT_STATIC_DIR` | `frontend/dist` | 서빙할 프론트엔드 빌드 |
| `BT_PRICE_TTL_HOURS` | `12` | 가격 캐시 유효 시간 |
| `BT_SYMBOL_TTL_HOURS` | `168` | 종목 목록 갱신 주기 |
| `BT_SKIP_SYMBOL_REFRESH` | – | `1`이면 종목 목록을 새로 받지 않음 (테스트용) |
| `PORT` | `8000` | (Docker) 서버 포트 |

## 글꼴

UI 글꼴은 [나눔스퀘어 네오](https://hangeul.naver.com/font)(네이버, SIL OFL)입니다. 네이버 한글 웹폰트 서버에서 불러오며, 불러오지 못하면 번들된 [Pretendard](https://github.com/orioncactus/pretendard)(SIL OFL)로 대체합니다.

## 로드맵

- [ ] 상장폐지 종목 데이터 (생존편향 완화)
- [ ] 코스피 TR 벤치마크
- [ ] 세금·거래비용 옵션
- [ ] 여러 포트폴리오 동시 비교, 최적화

## 라이선스

[MIT](LICENSE)
