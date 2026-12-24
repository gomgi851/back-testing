import { useEffect, useState } from 'react'

export type Page = 'screen' | 'stock' | 'value' | 'ranking' | 'dividends' | 'buyback' | 'cancel' | 'valueup' | 'groups' | 'backtest'

const PATHS: Record<Page, { path: string; label: string }> = {
  screen: { path: '/screen', label: '종목 찾기' },
  stock: { path: '/stock', label: '한 종목' },
  value: { path: '/value', label: '비교' },
  ranking: { path: '/ranking', label: '순위' },
  dividends: { path: '/dividends', label: '배당' },
  buyback: { path: '/buyback', label: '자사주' },
  cancel: { path: '/cancel', label: '소각' },
  valueup: { path: '/valueup', label: '밸류업' },
  groups: { path: '/groups', label: '기업구조' },
  backtest: { path: '/backtest', label: '백테스트' },
}
export const info = (page: Page) => PATHS[page]

/** The menu: one entry may hold several pages, which then show as tabs. */
export const MENU: { label: string; pages: Page[] }[] = [
  { label: '종목 찾기', pages: ['screen'] },
  { label: '종목 분석', pages: ['stock', 'value'] },
  { label: '주주환원', pages: ['ranking', 'dividends', 'buyback', 'cancel', 'valueup'] },
  { label: '기업구조', pages: ['groups'] },
  { label: '백테스트', pages: ['backtest'] },
]

/** The first page is the stock finder; "/" used to be the backtest, and links to one still open it. */
if (location.pathname === '/' && /[#&]c=/.test(location.hash)) history.replaceState(null, '', `/backtest${location.hash}`)

export const pageOf = (pathname: string): Page =>
  (Object.keys(PATHS) as Page[]).find((p) => pathname === PATHS[p].path || pathname.startsWith(`${PATHS[p].path}/`)) ?? 'screen'

const EVENT = 'app:navigate'

/** Navigate inside the SPA. ``search`` may carry a query string such as "?s=AAPL". */
export function navigate(path: string, search = '') {
  if (location.pathname + location.search === path + search) return
  history.pushState(null, '', path + search)
  window.dispatchEvent(new Event(EVENT))
}

/** Calls ``fn`` whenever the address changes. */
export function onNavigate(fn: () => void): () => void {
  window.addEventListener('popstate', fn)
  window.addEventListener(EVENT, fn)
  return () => {
    window.removeEventListener('popstate', fn)
    window.removeEventListener(EVENT, fn)
  }
}

export function useRoute(): Page {
  const [page, setPage] = useState<Page>(() => pageOf(location.pathname))
  useEffect(() => onNavigate(() => setPage(pageOf(location.pathname))), [])
  return page
}

export type BacktestLoad = {
  name: string
  assets: { symbol: string; name: string; tag: string }[]
  start?: string // YYYY-MM-DD
}

const LOAD_EVENT = 'app:backtest-load'

/** Open the backtest page with these stocks at equal weights and run it. */
export function sendToBacktest(load: BacktestLoad) {
  navigate('/backtest')
  window.dispatchEvent(new CustomEvent<BacktestLoad>(LOAD_EVENT, { detail: load }))
}

export function onBacktestLoad(fn: (load: BacktestLoad) => void): () => void {
  const h = (e: Event) => fn((e as CustomEvent<BacktestLoad>).detail)
  window.addEventListener(LOAD_EVENT, h)
  return () => window.removeEventListener(LOAD_EVENT, h)
}
