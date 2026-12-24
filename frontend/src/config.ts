import type { BacktestRequest } from './api'

export const MAX_PORTFOLIOS = 1 // one portfolio, compared against benchmarks
export const MAX_ASSETS = 25

export type AssetItem = {
  id: string
  symbol: string // Yahoo symbol
  name: string
  tag: string // badge: 코스피 / 코스닥 / ETF / NASDAQ ...
  weight: string // as typed
}

export type PortfolioCfg = {
  id: string
  name: string
  assets: AssetItem[]
}

export type Config = {
  portfolios: PortfolioCfg[]
  start: string // YYYY-MM-DD or '' (= earliest common date)
  end: string
  initial: string
  contribution: string
  contributionFrequency: BacktestRequest['contribution_frequency']
  rebalance: BacktestRequest['rebalance']
  dividends: BacktestRequest['dividends']
  baseCurrency: BacktestRequest['base_currency']
  benchmarks: string[]
}

export const BENCHMARK_OPTIONS = [
  { symbol: '^KS11', name: '코스피', hint: '가격지수' },
  { symbol: '^GSPC', name: 'S&P 500', hint: '가격지수' },
  { symbol: '^SP500TR', name: 'S&P 500 TR', hint: '배당 포함' },
  { symbol: '^KQ11', name: '코스닥', hint: '가격지수' },
  { symbol: '^IXIC', name: '나스닥', hint: '가격지수' },
]

export const DEFAULT_NAME = '내 포트폴리오'

let idSeq = 0
export const newId = () => `i${Date.now().toString(36)}${(idSeq++).toString(36)}`

const a = (symbol: string, name: string, tag: string, weight: number): AssetItem => ({
  id: newId(),
  symbol,
  name,
  tag,
  weight: String(weight),
})
const p = (_label: string, assets: AssetItem[]): PortfolioCfg => ({ id: newId(), name: DEFAULT_NAME, assets })

export function yearsAgo(n: number): string {
  const d = new Date()
  d.setFullYear(d.getFullYear() - n)
  return d.toISOString().slice(0, 10)
}

export type Preset = {
  key: string
  title: string
  desc: string
  build: () => Pick<Config, 'portfolios'> & Partial<Config>
}

export const PRESETS: Preset[] = [
  {
    key: 'mix',
    title: '애플 + 삼성전자',
    desc: '한국·미국 종목을 한 포트폴리오에 섞기',
    build: () => ({
      portfolios: [p('내 포트폴리오', [a('AAPL', '애플', 'NASDAQ', 30), a('005930.KS', '삼성전자', '코스피', 70)])],
      start: '2010-01-01',
    }),
  },
  {
    key: 'kr-us',
    title: '코스피 + S&P 500 반반',
    desc: 'KODEX 200 50% + SPY 50%',
    build: () => ({
      portfolios: [p('지수 반반', [a('069500.KS', 'KODEX 200', 'ETF', 50), a('SPY', 'SPDR S&P 500 ETF', 'ETF', 50)])],
      start: '2008-01-01',
    }),
  },
  {
    key: '6040',
    title: '60/40 포트폴리오',
    desc: '미국 주식 60 + 중기 국채 40',
    build: () => ({
      portfolios: [p('60/40', [a('SPY', 'SPDR S&P 500 ETF', 'ETF', 60), a('IEF', 'iShares 7-10Y 국채 ETF', 'ETF', 40)])],
      rebalance: 'annual',
      start: '2003-01-01',
    }),
  },
  {
    key: 'allweather',
    title: '올웨더 (간이)',
    desc: '주식·장기채·중기채·금·원자재 분산',
    build: () => ({
      portfolios: [
        p('올웨더', [
          a('SPY', 'SPDR S&P 500 ETF', 'ETF', 30),
          a('TLT', 'iShares 20Y+ 국채 ETF', 'ETF', 40),
          a('IEF', 'iShares 7-10Y 국채 ETF', 'ETF', 15),
          a('GLD', 'SPDR Gold Shares', 'ETF', 7.5),
          a('DBC', 'Invesco 원자재 ETF', 'ETF', 7.5),
        ]),
      ],
      rebalance: 'annual',
      start: '2007-01-01',
    }),
  },
  {
    key: 'bigtech',
    title: '미국 빅테크',
    desc: '애플·MS·구글·아마존·엔비디아 균등',
    build: () => ({
      portfolios: [
        p('빅테크 5', [
          a('AAPL', '애플', 'NASDAQ', 20),
          a('MSFT', '마이크로소프트', 'NASDAQ', 20),
          a('GOOGL', '알파벳 A', 'NASDAQ', 20),
          a('AMZN', '아마존닷컴', 'NASDAQ', 20),
          a('NVDA', '엔비디아', 'NASDAQ', 20),
        ]),
      ],
      rebalance: 'annual',
      start: '2010-01-01',
    }),
  },
  {
    key: 'kr-large',
    title: '국내 대형주',
    desc: '삼성전자·SK하이닉스·NAVER',
    build: () => ({
      portfolios: [
        p('국내 대형주', [
          a('005930.KS', '삼성전자', '코스피', 50),
          a('000660.KS', 'SK하이닉스', '코스피', 30),
          a('035420.KS', 'NAVER', '코스피', 20),
        ]),
      ],
      start: '2010-01-01',
    }),
  },
  {
    key: 'dividend',
    title: '배당 성장주',
    desc: '코카콜라·J&J·P&G, 매월 적립',
    build: () => ({
      portfolios: [
        p('배당 성장', [
          a('KO', '코카콜라', 'NYSE', 34),
          a('JNJ', '존슨앤드존슨', 'NYSE', 33),
          a('PG', '프록터앤드갬블', 'NYSE', 33),
        ]),
      ],
      start: '2012-01-01',
      contributionFrequency: 'monthly',
      contribution: '1000000',
    }),
  },
]

const BASE: Omit<Config, 'portfolios'> = {
  start: '2010-01-01',
  end: '',
  initial: '10000000',
  contribution: '500000',
  contributionFrequency: 'none',
  rebalance: 'annual',
  dividends: 'reinvest',
  baseCurrency: 'KRW',
  benchmarks: ['^KS11', '^GSPC'],
}

export function fromPreset(preset: Preset, current?: Config): Config {
  const built = preset.build()
  return {
    ...BASE,
    ...(current ? { initial: current.initial, baseCurrency: current.baseCurrency, benchmarks: current.benchmarks } : {}),
    ...built,
  }
}

export const emptyConfig = (): Config => ({ ...BASE, portfolios: [p('내 포트폴리오', [])] })

export const parseNum = (s: string): number => {
  const v = Number(String(s).replace(/,/g, '').trim())
  return Number.isFinite(v) ? v : NaN
}

export const weightSum = (pf: PortfolioCfg): number =>
  pf.assets.reduce((acc, x) => acc + (parseNum(x.weight || '0') || 0), 0)

export function equalWeights(pf: PortfolioCfg): PortfolioCfg {
  const n = pf.assets.length
  if (!n) return pf
  const base = Math.floor(10000 / n) / 100
  const rest = +(100 - base * n).toFixed(2)
  return { ...pf, assets: pf.assets.map((x, i) => ({ ...x, weight: String(+(base + (i === 0 ? rest : 0)).toFixed(2)) })) }
}

/** Validate and convert to the API request. Returns an error message or the request. */
export function toRequest(cfg: Config): { error: string } | { req: BacktestRequest } {
  const initial = parseNum(cfg.initial)
  if (!(initial > 0)) return { error: '초기 투자금을 입력해 주세요.' }
  const contribution = cfg.contributionFrequency === 'none' ? 0 : parseNum(cfg.contribution)
  if (!(contribution >= 0)) return { error: '적립 금액이 올바르지 않습니다.' }
  if (cfg.start && cfg.end && cfg.start >= cfg.end) return { error: '시작일은 종료일보다 앞서야 합니다.' }

  const portfolios: BacktestRequest['portfolios'] = []
  for (const pf of cfg.portfolios) {
    const name = pf.name.trim() || DEFAULT_NAME
    const allocations = []
    for (const x of pf.assets) {
      const w = parseNum(x.weight || '0')
      if (Number.isNaN(w) || w < 0) return { error: `'${name}'에 올바르지 않은 비중이 있습니다.` }
      if (w > 0) allocations.push({ symbol: x.symbol, weight: w })
    }
    if (!allocations.length) return { error: `'${name}'에 종목을 추가하고 비중을 입력해 주세요.` }
    const total = allocations.reduce((s, x) => s + x.weight, 0)
    if (Math.abs(total - 100) > 0.01)
      return { error: `'${name}' 비중 합계가 100%가 아닙니다 (현재 ${+total.toFixed(2)}%).` }
    portfolios.push({ name, allocations })
  }

  return {
    req: {
      portfolios,
      benchmarks: cfg.benchmarks,
      start: cfg.start || null,
      end: cfg.end || null,
      initial_amount: initial,
      contribution_amount: contribution,
      contribution_frequency: cfg.contributionFrequency,
      rebalance: cfg.rebalance,
      dividends: cfg.dividends,
      base_currency: cfg.baseCurrency,
    },
  }
}

// ---- persistence: URL hash (shareable) and localStorage -------------------

type StoredAsset = Omit<AssetItem, 'id'>
type Stored = Omit<Config, 'portfolios'> & { v: 2 | 3; portfolios: { name: string; assets: StoredAsset[] }[] }

function toStored(cfg: Config): Stored {
  return {
    ...cfg,
    v: 3,
    portfolios: cfg.portfolios.map((pf) => ({ name: pf.name, assets: pf.assets.map(({ id: _id, ...r }) => r) })),
  }
}

function sanitize(s: Stored): Config | null {
  if (!s || (s.v !== 2 && s.v !== 3) || !Array.isArray(s.portfolios) || !s.portfolios.length) return null
  // v2 links/storage came from the old default that always added comparison portfolios
  // ("국내 100%", "미국 100%" ...). Keep only the user's main portfolio.
  const stored = s.portfolios.slice(0, 1)
  return {
    ...BASE,
    start: typeof s.start === 'string' ? s.start : BASE.start,
    end: typeof s.end === 'string' ? s.end : '',
    initial: String(s.initial ?? BASE.initial),
    contribution: String(s.contribution ?? BASE.contribution),
    contributionFrequency: s.contributionFrequency ?? BASE.contributionFrequency,
    rebalance: s.rebalance ?? BASE.rebalance,
    dividends: s.dividends ?? BASE.dividends,
    baseCurrency: s.baseCurrency ?? BASE.baseCurrency,
    benchmarks: Array.isArray(s.benchmarks)
      ? s.benchmarks.filter((b) => BENCHMARK_OPTIONS.some((o) => o.symbol === b))
      : BASE.benchmarks,
    portfolios: stored.slice(0, MAX_PORTFOLIOS).map((pf) => ({
      id: newId(),
      name: s.v === 2 ? DEFAULT_NAME : String(pf.name || DEFAULT_NAME).slice(0, 40),
      assets: (pf.assets || []).slice(0, MAX_ASSETS).map((x) => ({
        id: newId(),
        symbol: String(x.symbol),
        name: String(x.name || x.symbol),
        tag: String(x.tag || ''),
        weight: String(x.weight ?? ''),
      })),
    })),
  }
}

function encode(cfg: Config): string {
  const bytes = new TextEncoder().encode(JSON.stringify(toStored(cfg)))
  let bin = ''
  bytes.forEach((b) => (bin += String.fromCharCode(b)))
  return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

function decode(s: string): Config | null {
  try {
    const bin = atob(s.replace(/-/g, '+').replace(/_/g, '/'))
    const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0))
    return sanitize(JSON.parse(new TextDecoder().decode(bytes)))
  } catch {
    return null
  }
}

const LS_KEY = 'backtest.config.v3'

export function loadInitialConfig(): { cfg: Config; fromUrl: boolean; fresh: boolean } {
  const m = location.hash.match(/[#&]c=([A-Za-z0-9_-]+)/)
  if (m) {
    const c = decode(m[1])
    if (c) return { cfg: c, fromUrl: true, fresh: false }
  }
  try {
    const raw = localStorage.getItem(LS_KEY)
    if (raw) {
      const c = sanitize(JSON.parse(raw))
      if (c) return { cfg: c, fromUrl: false, fresh: false }
    }
  } catch {
    /* ignore */
  }
  return { cfg: fromPreset(PRESETS[0]), fromUrl: false, fresh: true }
}

/** Saves the settings; with ``toUrl`` returns the ``#c=…`` hash, written to the address only on the backtest page. */
export function saveConfig(cfg: Config, toUrl: boolean): string | null {
  try {
    localStorage.setItem(LS_KEY, JSON.stringify(toStored(cfg)))
  } catch {
    /* storage full / disabled */
  }
  if (!toUrl) return null
  const hash = `#c=${encode(cfg)}`
  if (location.pathname.startsWith('/backtest')) history.replaceState(null, '', location.pathname + location.search + hash)
  return hash
}

export const shareUrl = (cfg: Config) => `${location.origin}/backtest#c=${encode(cfg)}`

// ---- saved portfolios (this browser only) ----------------------------------

const SAVED_KEY = 'backtest.saved.v1'
export const MAX_SAVED = 20

export type SavedEntry = { id: string; name: string; saved_at: string; count: number }
type SavedRaw = SavedEntry & { cfg: Stored }

function readSaved(): SavedRaw[] {
  try {
    const x = JSON.parse(localStorage.getItem(SAVED_KEY) || '[]')
    return Array.isArray(x) ? x.filter((e) => e && typeof e.id === 'string' && e.cfg) : []
  } catch {
    return []
  }
}

function writeSaved(list: SavedRaw[]) {
  try {
    localStorage.setItem(SAVED_KEY, JSON.stringify(list))
  } catch {
    /* storage full / disabled */
  }
}

export const listSaved = (): SavedEntry[] => readSaved().map(({ cfg: _c, ...e }) => e)

/** Saves under the portfolio's name; the same name is overwritten and moves to the front. */
export function saveNamed(cfg: Config): SavedEntry[] {
  const name = (cfg.portfolios[0]?.name || DEFAULT_NAME).trim().slice(0, 40)
  const entry: SavedRaw = {
    id: newId(),
    name,
    saved_at: new Date().toISOString().slice(0, 10),
    count: cfg.portfolios[0]?.assets.length ?? 0,
    cfg: toStored(cfg),
  }
  writeSaved([entry, ...readSaved().filter((e) => e.name !== name)].slice(0, MAX_SAVED))
  return listSaved()
}

export function loadSaved(id: string): Config | null {
  const e = readSaved().find((x) => x.id === id)
  return e ? sanitize(e.cfg) : null
}

export function deleteSaved(id: string): SavedEntry[] {
  writeSaved(readSaved().filter((e) => e.id !== id))
  return listSaved()
}
