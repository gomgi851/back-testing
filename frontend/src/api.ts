type Currency = 'KRW' | 'USD'
export type SymbolInfo = {
  symbol: string
  code: string
  name: string
  market: string
  currency: 'KRW' | 'USD'
  type: 'STOCK' | 'ETF' | 'INDEX'
  alias: string
}

export type Metrics = {
  start_value: number
  final_value: number
  total_contributed: number
  total_dividends: number | null
  total_return: number
  cagr: number | null
  irr: number | null
  volatility: number | null
  sharpe: number | null
  sortino: number | null
  max_drawdown: number
  mdd_peak: string
  mdd_trough: string
  best_year: { year: string; return: number } | null
  worst_year: { year: string; return: number } | null
  positive_months: number | null
  years: number
}

export type Holding = {
  symbol: string
  name: string
  target_weight: number
  final_weight: number
  gain?: { price: number; dividend: number; fx: number }
}

export type DrawdownEpisode = {
  peak: string
  trough: string
  recovery: string | null
  depth: number
  decline_days: number
  recovery_days: number | null
  total_days: number
}

export type DividendEvent = {
  date: string
  symbol: string
  currency: Currency
  dps: number // per share, as paid on that date (local currency)
  shares: number // shares held on the ex-date (fractional)
  amount_local: number
  amount: number // base currency
}

export type SeriesResult = {
  key: string
  name: string
  kind: 'portfolio' | 'benchmark'
  note: string | null
  holdings: Holding[] | null
  metrics: Metrics
  annual_returns: Record<string, number>
  monthly_returns: Record<string, number>
  drawdowns: DrawdownEpisode[]
  /** years held -> annualised return for each month-end purchase */
  rolling: Record<string, { starts: string[]; cagr: number[] }>
  dividends_by_year: Record<string, number>
  dividend_ledger: DividendEvent[] | null
  dividend_stats: DividendStats | null
}

export type DividendStats = {
  total: number
  invested: number
  ttm: number
  ttm_monthly_avg: number
  forward_annual: number
  forward_yield: number | null
  ttm_yield: number | null
  yoc_ttm: number | null
  payback: number | null
  monthly: Record<string, number> // YYYY-MM -> received (base currency)
  yoc_by_year: Record<string, number>
  by_symbol: { symbol: string; received: number; share: number; forward_annual: number }[]
  alt_mode: 'cash' | 'reinvest'
  alt_final_value: number
  alt_total: number
}

export type DividendProfile = {
  frequency: string
  payments_last_year: number
  last_full_year: number | null
  ttm_dps: number
  current_yield: number | null
  avg_yield_5y: number | null
  growth_5y: number | null
  growth_10y: number | null
  increase_streak: number
  no_cut_streak: number
  cuts_10y: number
  annual_dps: Record<string, number>
  annual_yield: Record<string, number>
  pays_dividends: boolean
}

export type Fundamentals = {
  symbol: string
  name?: string
  quote_type: string | null
  currency: Currency | string | null
  market_cap: number | null
  payout_ratio?: number | null
  available: boolean
  error?: string
  latest_year?: number | null
  /** last month of the four quarters the ratios are over; missing when they are over the fiscal year */
  period_to?: string
  /** the fiscal year still running, as far as reported */
  running?: { from: string; to: string; buybacks: number | null; dividends_paid: number | null; net_income: number | null } | null
  buybacks?: number
  dividends_paid?: number
  buyback_yield?: number | null
  dividend_yield_cf?: number | null
  shareholder_yield?: number | null
  buyback_share?: number | null
  total_payout_ratio?: number | null
  buyback_yield_3y?: number | null
  annual?: { year: number; buybacks: number | null; dividends_paid: number | null; issuance: number | null; net_income: number | null }[]
  shares_by_year?: Record<string, number>
  shares_change_1y?: number | null
  shares_cagr_3y?: number | null
  shares_cagr_5y?: number | null
  shares_last_year?: number
}

export type AssetStat = {
  symbol: string
  name: string
  currency: 'KRW' | 'USD'
  data_start: string
  data_end: string
  price_cagr: number | null
  total_return_cagr: number | null
  price_total_return: number
  total_return: number
  volatility: number | null
  max_drawdown: number
  dividend_count: number
  dividends_per_share: number
  splits: { date: string; ratio: number }[]
  dividend_profile: DividendProfile
  recent_dividends: { date: string; amount: number }[]
}

export type BacktestResult = {
  meta: {
    start: string
    end: string
    requested_start: string | null
    base_currency: 'KRW' | 'USD'
    dividends: 'reinvest' | 'cash'
    rebalance: string
    trading_days: number
    fx_used: boolean
    warnings: string[]
  }
  series: SeriesResult[]
  assets: AssetStat[]
  correlation: { symbols: string[]; matrix: (number | null)[][]; months: number } | null
  timeseries: {
    dates: string[]
    contributed: number[]
    values: Record<string, number[]>
    drawdowns: Record<string, number[]>
  }
}

export type BacktestRequest = {
  portfolios: { name: string; allocations: { symbol: string; weight: number }[] }[]
  benchmarks: string[]
  start: string | null
  end: string | null
  initial_amount: number
  contribution_amount: number
  contribution_frequency: 'none' | 'monthly' | 'quarterly' | 'annual'
  rebalance: 'none' | 'monthly' | 'quarterly' | 'semiannual' | 'annual'
  dividends: 'reinvest' | 'cash'
  base_currency: 'KRW' | 'USD'
}

async function parseError(res: Response): Promise<string> {
  try {
    const body = await res.json()
    if (typeof body.detail === 'string') return body.detail
    return JSON.stringify(body.detail)
  } catch {
    return `서버 오류 (${res.status})`
  }
}

export async function searchSymbols(q: string, signal?: AbortSignal): Promise<SymbolInfo[]> {
  const res = await fetch(`/api/search?q=${encodeURIComponent(q)}&limit=12`, { signal })
  if (!res.ok) return []
  return res.json()
}

export async function runBacktest(req: BacktestRequest, signal?: AbortSignal): Promise<BacktestResult> {
  const res = await fetch('/api/backtest', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(req),
    signal,
  })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function fetchFundamentals(symbols: string[], signal?: AbortSignal): Promise<Record<string, Fundamentals>> {
  const res = await fetch(`/api/fundamentals?symbols=${encodeURIComponent(symbols.join(','))}`, { signal })
  if (!res.ok) throw new Error(await parseError(res))
  return (await res.json()).items
}

export type DividendPayment = {
  date: string
  dps: number
  dps_adj: number
  /** the part of ``dps_adj`` that can be expected again: without special dividends */
  regular: number
  yield: number | null
  /** this payment ÷ the median of nearby payments */
  ratio: number | null
  /** special: ≥1.5× the usual payment, outlier: ≥5× (special or a data error) */
  flag: 'special' | 'outlier' | null
}

export type StockDividends = {
  symbol: string
  name: string
  currency?: Currency
  last_date?: string
  last_close?: number
  data_start?: string
  profile?: DividendProfile
  history?: DividendPayment[]
  error?: string
}

export async function fetchDividends(symbols: string[], signal?: AbortSignal): Promise<Record<string, StockDividends>> {
  const res = await fetch(`/api/dividends?symbols=${encodeURIComponent(symbols.join(','))}`, { signal })
  if (!res.ok) throw new Error(await parseError(res))
  return (await res.json()).items
}

// ---------------------------------------------------------------- Korean shareholder-return ranking

export type KrMarket = 'kospi' | 'kosdaq'

export type KrYear = { year: number; buyback: number; dividend: number; total: number }

export type KrCompany = {
  rank: number
  code: string
  symbol: string
  name: string
  market: KrMarket
  price: number
  market_cap: number
  total: number
  buyback: number
  dividend: number
  buyback_count: number
  direct_count: number
  trust_count: number
  largest_buyback: number
  yearly: KrYear[]
  score: number
  avg_tsy: number
  persistence: number
  dividend_years: number
  buyback_years: number
  metric_years: number
  cagr: number
  cagr_score: number
  health: number
  buyback_share: number
  buyback_multiplier: number
  quarterly_years: number
  quarterly_bonus: number
  prev_rank: number | null
  listed: string | null // day it was listed, if after the first year of the period
}

export type KrRanking =
  | { status: 'loading'; done: number; total: number; step: string; error: string | null }
  | {
      status: 'ready'
      refreshing: boolean
      start: number
      end: number
      metric_end: number
      prev_window: { start: number; end: number; metric_end: number } | null
      markets: KrMarket[]
      universe: number
      totals: { companies: number; buyback: number; dividend: number; total: number }
      companies: KrCompany[]
    }

export type KrTreasuryEvent = {
  date: string
  name: string
  method: string
  period: string
  reported_shares: number
  executed_shares: number
  executed_ratio: number | null
  amount: number
}

export type KrDividendRow = {
  name: string
  year: number
  month: string
  sector: string
  shares: number
  dps: number
  payout: number | null
  total: number
  yield: number | null
}

export async function fetchKrRanking(start: number, end: number, markets: KrMarket[], signal?: AbortSignal): Promise<KrRanking> {
  const q = new URLSearchParams({ start: String(start), end: String(end), markets: markets.join(',') })
  const res = await fetch(`/api/kr-returns?${q}`, { signal })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export type KrFilings = {
  status: 'loading' | 'ready'
  error: string | null
  treasury: KrTreasuryEvent[]
  dividends: KrDividendRow[]
  /** dividend per share by business year from the yearly results; may cover years the filings leave out */
  dps?: Record<string, number>
}

export async function fetchKrCompany(
  code: string,
  start: number,
  end: number,
  signal?: AbortSignal,
): Promise<KrFilings> {
  const res = await fetch(`/api/kr-returns/${code}?start=${start}&end=${end}`, { signal })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export type KrRankPoint = { start: number; end: number; metric_end: number; count: number; rank: number | null; score: number | null }

export async function fetchKrHistory(
  code: string,
  start: number,
  end: number,
  markets: KrMarket[],
  signal?: AbortSignal,
): Promise<{ status: 'ready'; history: KrRankPoint[] } | { status: 'loading'; done: number; total: number }> {
  const q = new URLSearchParams({ start: String(start), end: String(end), markets: markets.join(',') })
  const res = await fetch(`/api/kr-returns/${code}/history?${q}`, { signal })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

// ---------------------------------------------------------------- Buffett-style value checklist

export type ValueCheck = {
  key: 'roe' | 'gross_margin' | 'operating_margin' | 'debt' | 'earnings' | 'owner_earnings' | 'capex' | 'retained' | 'shares'
  title: string
  value: number | null
  status: 'pass' | 'warn' | 'fail' | 'na'
  detail: Record<string, number | boolean | null>
  why: string
}

export type ValueYear = {
  year: number
  revenue: number | null
  net_income: number
  roe: number | null
  gross_margin: number | null
  operating_margin: number | null
  net_margin: number | null
  owner_earnings: number | null
  fcf: number | null
  capex: number | null
  dividends_paid: number | null
  equity: number
  total_debt: number | null
  cash: number | null
  shares: number | null
}

export type Valuation = {
  market_cap: number | null
  shares: number | null
  pe: number | null
  pb: number | null
  owner_earnings_base: number | null
  owner_earnings_yield: number | null
  earnings_yield: number | null
  net_cash: number
  suggested_growth: number
  growth_history: { owner_earnings: number | null; net_income: number | null }
  discount: number
  terminal: number
  years: number
  intrinsic_value?: number
  intrinsic_per_share?: number
  margin_of_safety?: number | null
  note?: string
}

export type ValueReport = {
  symbol: string
  name?: string
  currency?: Currency | string | null
  financial_currency?: string | null
  sector?: string | null
  industry?: string | null
  available: boolean
  reason?: string
  price?: number
  price_date?: string
  cagr_5y?: number | null
  cagr_10y?: number | null
  cagr_20y?: number | null
  annual?: ValueYear[]
  first_year?: number
  last_year?: number
  checks?: ValueCheck[]
  score?: number
  score_max?: number
  valuation?: Valuation
}

export async function fetchValue(symbols: string[], signal?: AbortSignal): Promise<Record<string, ValueReport>> {
  const res = await fetch(`/api/value?symbols=${encodeURIComponent(symbols.join(','))}`, { signal })
  if (!res.ok) throw new Error(await parseError(res))
  return (await res.json()).items
}

// ---- business groups (ownership and listing structure) ----

export type GroupRow = {
  id: string
  name: string
  ready: boolean
  listed?: number
  loops?: number
  /** companies with a flagged piece of news; code is null for an unlisted one */
  issues?: { code: string | null; name: string; status: string }[]
  total_cap?: number
  double_counted?: number | null
  head?: string | null
  family_direct?: number | null
  family_look_through?: number | null
  control?: number | null
  root?: { code: string; symbol: string; name: string; cap: number; listed_stakes: number; listed_ratio: number | null } | null
}

export type GroupCompany = {
  code: string
  symbol: string
  name: string
  cap: number
  level: number
  parent: string | null
  /** largest holder when it is not a listed affiliate; owner: the listed company that owns it, if known */
  via?: { name: string; pct: number; owner: string | null; owner_pct: number | null } | null
  control: number | null
  float: number | null
  person: number
  foundation: number
  unlisted: number
  nps: number | null
  news?: CompanyNews | null
  look_through: number
  listed_stakes: number
  listed_ratio: number | null
  holders: { name: string; code: string | null; pct: number; kind: string }[]
  holds: { code: string; name: string; pct: number; value: number }[]
}

export type CompanyNews = { status: string | null; text: string; date: string; source: string }
export type UnlistedCompany = {
  name: string
  owner: string | null
  pct: number | null
  others: { code: string; pct: number | null }[]
  news?: CompanyNews | null
}

export type GroupDetail = {
  id: string
  name: string
  root: string
  companies: GroupCompany[]
  edges: { from: string; to: string; pct: number }[]
  /** unlisted companies in the diagram; owner (the largest): a listed code, another unlisted name or 'people'; others: further listed owners */
  unlisted?: UnlistedCompany[]
  loops: string[][]
  missing: string[]
  /** date of the oldest source when it could not be renewed for days */
  outdated?: string | null
  total_cap: number
  double_counted: number | null
  head: string | null
  family_direct: number | null
  family_look_through: number | null
  control: number | null
}

export type SplitReturn = { holder: number | null; kospi: number | null; excess: number | null }
export type SplitCase = {
  id: string
  kind: 'physical' | 'spinoff'
  group: string
  parent: string
  parent_name: string
  child: string | null
  child_name: string
  business: string
  announced: string
  listed: string | null
  note: string
  source: string
  base_date: string
  last_date: string
  returns: Record<'m6' | 'y1' | 'y3' | 'now', SplitReturn>
  child_return: number | null
  chart: { dates: string[]; holder: number[]; kospi: number[] }
}

export type RiskSignal = { key: string; title: string; status: 'ok' | 'warn' | 'unknown'; value: string; why: string }
export type KrRisk = { symbol: string; group: string | null; group_name: string | null; signals: RiskSignal[] }

async function getJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(url, { signal })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export type ScreenCompany = {
  code: string
  symbol: string
  name: string
  market: KrMarket
  price: number
  market_cap: number
  pbr: number | null
  per: number | null
  roe: number | null
  roe_recent: number | null
  debt_ratio: number | null
  return_yield: number | null
  payout: number | null
  /** null: the payments are not in the source, which is not the same as none */
  return_years: number | null
  return_span: number | null
  buyback_share: number | null
  /** shares it holds of itself without a decision to cancel them, as a part of those issued; null: unknown */
  own: number | null
  own_ratio: number | null
  /** upper limit when the holding itself is not shown */
  own_under: number | null
  own_checking: boolean
  /** scope: which checks were possible. group: all; float: only the free float and deals about the largest shareholder's stake */
  /** unread: filings about the largest shareholder could not all be read */
  risk: { scope: 'group' | 'float' | 'pending'; unread: boolean; group: string | null; warnings: { key: string; title: string; value: string }[] }
}
export type KrScreen =
  | { status: 'loading'; done: number; total: number; step: string; error: string | null }
  | {
      status: 'ready'
      refreshing: boolean
      years: number[]
      /** when the prices were read (seconds) */
      priced_at: number | null
      coverage: { universe: number; finance: number; ownership: number }
      companies: ScreenCompany[]
    }
/** Collection has ended without the data, as opposed to one part failing on the way. */
export const screenStuck = (r: KrScreen) => r.status === 'loading' && !!r.error && (r.step === 'finance' || r.done >= r.total)
export const fetchKrScreen = (signal?: AbortSignal) => getJson<KrScreen>('/api/kr-screen', signal)

export type CancelEvent = {
  day: string
  /** common shares */
  shares: number
  preferred: number
  ratio: number | null
  amount: number | null
  method: string
  planned: string | null
  /** day of the last correction */
  corrected: string | null
  id: string
}
export type CancelCompany = {
  code: string
  symbol: string
  name: string
  market: KrMarket
  market_cap: number
  bought: number
  /** null when a filing gives no amount */
  cancelled: number | null
  /** shares cancelled ÷ shares bought; null without purchases or before the splits are known */
  share: number | null
  /** part of the common shares outstanding that disappears */
  ratio: number | null
  preferred_only: boolean
  /** some of its filings are not read yet */
  pending: boolean
  events: CancelEvent[]
}
export type KrCancel =
  | { status: 'loading'; error: string | null }
  | { status: 'ready'; refreshing: boolean; paused: boolean; left: number; since: number; companies: CancelCompany[] }
export type KrCancelOne =
  | { status: 'loading'; error: string | null }
  | { status: 'ready'; refreshing: boolean; since: number; company: CancelCompany | null }
export const fetchKrCancelOne = (code: string, signal?: AbortSignal) => getJson<KrCancelOne>(`/api/kr-cancel/${code}`, signal)
export const fetchKrCancel = (signal?: AbortSignal) => getJson<KrCancel>('/api/kr-cancel', signal)

/** Shares a company holds of itself; the parts are fractions of the common shares issued. */
export type OwnShares = {
  code: string
  symbol: string
  name: string
  market: KrMarket
  market_cap: number
  /** null when the source has no room for it: then only the upper limit `under` is known */
  shares: number | null
  ratio: number | null
  under: number | null
  /** decided to cancel, still among the shares issued; null while checking */
  decided: number | null
  planned: string | null
  /** null while the holding is unknown or checking */
  undecided: number | null
  /** the filings and the holding do not fit together (yet) */
  checking: boolean
  value: number | null
  promise: string | null
  /** false while its plan is still being read */
  promise_known: boolean
}
export type KrTreasury =
  | { status: 'loading'; done: number; total: number; error: string | null }
  | { status: 'ready'; refreshing: boolean; none: number; read_at: number; companies: OwnShares[] }
export type KrTreasuryOne =
  | { status: 'loading'; error: string | null }
  | { status: 'ready'; refreshing: boolean; company: OwnShares | null }
export const fetchKrTreasury = (signal?: AbortSignal) => getJson<KrTreasury>('/api/kr-treasury', signal)
export const fetchKrTreasuryOne = (code: string, signal?: AbortSignal) => getJson<KrTreasuryOne>(`/api/kr-treasury/${code}`, signal)

export type PlanMetric = 'roe' | 'payout' | 'return' | 'pbr'
/** day: of the first version; corrected: of the last correction */
export type PlanRef = { id: string; day: string; corrected: string | null; kind: 'plan' | 'progress' | 'restated' | 'short' }
export type PlanTarget = {
  metric: PlanMetric
  /** fractions, or times book value for PBR */
  low: number
  high: number
  limit: string
  year: number | null
  /** word in the sentence that makes it a different measure than ours, such as 별도 */
  basis: string | null
  quote: string
  filing: PlanRef
  /** latest result − low; null where the two do not compare */
  gap: number | null
}
export type PlanYear = { year: number; roe: number | null; payout: number | null; return: number | null; loss: boolean }
export type PlanCompany = {
  code: string
  symbol: string
  name: string
  market: KrMarket
  market_cap: number
  years: PlanYear[]
  /** today's price over the last quarter's book value */
  pbr: number | null
  pending: boolean
  filing: PlanRef | null
  /** what the company says about itself; null in older forms */
  high_dividend: boolean | null
  targets: PlanTarget[]
  cancel: { quote: string; filing: PlanRef; since: string; /** null while the decisions are not all read */ after: { count: number; day: string | null; ratio: number | null } | null } | null
  /** the rest only for one company */
  text?: string
  notes?: string
  pbr_plan?: string
  filed?: (PlanRef & { title: string })[]
}
export type KrValueup =
  | { status: 'loading'; error: string | null }
  | { status: 'ready'; refreshing: boolean; paused: boolean; left: number; none: number | null; priced_at: number | null; companies: PlanCompany[] }
export type KrValueupOne = { status: 'loading'; error: string | null } 
  | { status: 'ready'; refreshing: boolean; /** every list was read */ complete: boolean; /** among the companies we look at */ covered: boolean; company: PlanCompany | null }
export const fetchKrValueup = (signal?: AbortSignal) => getJson<KrValueup>('/api/kr-valueup', signal)
export const fetchKrValueupOne = (code: string, signal?: AbortSignal) => getJson<KrValueupOne>(`/api/kr-valueup/${code}`, signal)

export const fetchGroups = (signal?: AbortSignal) => getJson<{ groups: GroupRow[]; loading: boolean }>('/api/groups', signal)
/** One company against its listed stakes, weekly. Discounts are fractions; negative is a premium. */
export type Discount = {
  code: string
  symbol: string
  name: string
  cap: number
  stakes: number
  start: string
  /** why it starts later than three years ago: "split", "listed", "stakes" (a large purchase) or the holding that was listed then */
  since: string | null
  dates: string[]
  discount: number[]
  now: number
  /** the rest null when it reaches back less than a year */
  year_ago: number | null
  mean: number | null
  low: number | null
  high: number | null
  cap_change: number | null
  stakes_change: number | null
  top: { name: string; share: number }
}
export const fetchDiscounts = (group: string, signal?: AbortSignal) =>
  getJson<{ companies: Discount[]; missing: string[] }>(`/api/groups/${group}/discounts`, signal)

/** Group structures already seen in this visit: shown at once when picked again. */
const seenGroups = new Map<string, { at: number; g: GroupDetail }>()
export const seenGroup = (id: string) => {
  const hit = seenGroups.get(id)
  return hit && Date.now() - hit.at < 10 * 60_000 ? hit.g : null
}
export const fetchGroup = (id: string, signal?: AbortSignal) =>
  getJson<GroupDetail>(`/api/groups/${id}`, signal).then((g) => {
    if (!g.missing.length) seenGroups.set(id, { at: Date.now(), g })
    return g
  })
export const fetchSplits = (signal?: AbortSignal) => getJson<{ cases: SplitCase[] }>('/api/splits', signal).then((r) => r.cases)
export const fetchKrRisk = (symbols: string[], signal?: AbortSignal) =>
  getJson<{ items: Record<string, KrRisk> }>(`/api/kr-risk?symbols=${encodeURIComponent(symbols.join(','))}`, signal).then((r) => r.items)
