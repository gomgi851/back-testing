import { useEffect, useState } from 'react'

export type Page = 'backtest' | 'dividends' | 'buyback' | 'ranking'

export const PAGES: { page: Page; path: string; label: string }[] = [
  { page: 'backtest', path: '/', label: '백테스트' },
  { page: 'dividends', path: '/dividends', label: '배당 조회' },
  { page: 'buyback', path: '/buyback', label: '주주환원·자사주' },
  { page: 'ranking', path: '/ranking', label: '주주환원 랭킹' },
]

const pageOf = (pathname: string): Page => PAGES.find((p) => p.path !== '/' && pathname.startsWith(p.path))?.page ?? 'backtest'

const EVENT = 'app:navigate'

/** Navigate inside the SPA. ``search`` may carry a query string such as "?s=AAPL". */
export function navigate(path: string, search = '') {
  if (location.pathname + location.search === path + search) return
  history.pushState(null, '', path + search)
  window.dispatchEvent(new Event(EVENT))
}

export function useRoute(): Page {
  const [page, setPage] = useState<Page>(() => pageOf(location.pathname))
  useEffect(() => {
    const on = () => setPage(pageOf(location.pathname))
    window.addEventListener('popstate', on)
    window.addEventListener(EVENT, on)
    return () => {
      window.removeEventListener('popstate', on)
      window.removeEventListener(EVENT, on)
    }
  }, [])
  return page
}
