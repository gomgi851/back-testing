import { useEffect, useState } from 'react'

export type Page = 'backtest' | 'screen' | 'value' | 'groups' | 'dividends' | 'buyback' | 'ranking'

export const PAGES: { page: Page; path: string; label: string }[] = [
  { page: 'backtest', path: '/', label: '백테스트' },
  { page: 'screen', path: '/screen', label: '종목 찾기' },
  { page: 'value', path: '/value', label: '가치투자' },
  { page: 'groups', path: '/groups', label: '기업구조' },
  { page: 'dividends', path: '/dividends', label: '배당' },
  { page: 'buyback', path: '/buyback', label: '자사주' },
  { page: 'ranking', path: '/ranking', label: '랭킹' },
]

const pageOf = (pathname: string): Page => PAGES.find((p) => p.path !== '/' && pathname.startsWith(p.path))?.page ?? 'backtest'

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
  navigate('/')
  window.dispatchEvent(new CustomEvent<BacktestLoad>(LOAD_EVENT, { detail: load }))
}

export function onBacktestLoad(fn: (load: BacktestLoad) => void): () => void {
  const h = (e: Event) => fn((e as CustomEvent<BacktestLoad>).detail)
  window.addEventListener(LOAD_EVENT, h)
  return () => window.removeEventListener(LOAD_EVENT, h)
}
