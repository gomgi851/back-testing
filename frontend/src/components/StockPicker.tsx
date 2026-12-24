import { useEffect, useRef, useState } from 'react'
import { sendToBacktest } from '../router'
import SymbolSearch from './SymbolSearch'

const MAX = 12

/**
 * The list of stocks a lookup page shows. Kept in the URL (``?s=AAPL,005930.KS``, shareable)
 * while the page is open, and in localStorage between visits.
 */
export function usePicked(storageKey: string, defaults: string[], active: boolean) {
  // ``?s=A,B`` replaces the list (a shared link); ``?add=A`` puts one stock in front of it.
  const fromUrl = () => {
    const q = new URLSearchParams(location.search)
    const split = (v: string | null) => (v ?? '').split(',').filter(Boolean)
    return { list: split(q.get('s')), add: split(q.get('add'))[0] ?? null }
  }
  const merge = (xs: string[], add: string | null) =>
    add ? [add, ...xs.filter((x) => x !== add)].slice(0, MAX) : xs.slice(0, MAX)

  const [added, setAdded] = useState<string | null>(() => (active ? fromUrl().add : null))
  const [symbols, setSymbols] = useState<string[]>(() => {
    const url = active ? fromUrl() : { list: [], add: null }
    if (url.list.length) return merge(url.list, url.add)
    let saved: string[] = defaults
    try {
      const x = JSON.parse(localStorage.getItem(storageKey) || 'null')
      if (Array.isArray(x) && x.length) saved = x
    } catch {
      /* ignore */
    }
    return merge(saved, url.add)
  })

  // the page stays mounted between visits: pick up a link's stocks when it becomes active again
  const wasActive = useRef(active)
  useEffect(() => {
    if (active && !wasActive.current) {
      const url = fromUrl()
      if (url.list.length || url.add) {
        setSymbols((xs) => merge(url.list.length ? url.list : xs, url.add))
        if (url.add) setAdded(url.add)
      }
    }
    wasActive.current = active
  }, [active])

  useEffect(() => {
    try {
      localStorage.setItem(storageKey, JSON.stringify(symbols))
    } catch {
      /* ignore */
    }
    if (active && wasActive.current) {
      const q = symbols.length ? `?s=${symbols.join(',')}` : ''
      if (location.search !== q) history.replaceState(null, '', location.pathname + q)
    }
  }, [symbols, storageKey, active])

  const add = (s: string) => setSymbols((xs) => (xs.includes(s) || xs.length >= MAX ? xs : [...xs, s]))
  const remove = (s: string) => setSymbols((xs) => xs.filter((x) => x !== s))
  return { symbols, add, remove, max: MAX, added }
}

export default function StockPicker({
  symbols,
  names,
  onAdd,
  onRemove,
  max,
  backtestName,
}: {
  symbols: string[]
  names: Record<string, string>
  onAdd: (symbol: string, name: string) => void
  onRemove: (symbol: string) => void
  max: number
  /** shows "이 종목들로 백테스트" with this portfolio name */
  backtestName?: string
}) {
  const label = (s: string) => names[s] ?? s.replace(/\.(KS|KQ)$/, '')
  return (
    <div className="picker">
      <SymbolSearch
        exclude={symbols}
        disabled={symbols.length >= max}
        onPick={(s) => onAdd(s.symbol, s.alias || s.name)}
      />
      {symbols.length > 0 && (
        <ul className="chips-list" aria-label="조회 중인 종목">
          {symbols.map((s) => (
            <li key={s} className="stock-chip">
              <span>{label(s)}</span>
              <button type="button" aria-label={`${names[s] ?? s} 빼기`} onClick={() => onRemove(s)}>
                ×
              </button>
            </li>
          ))}
          {backtestName && (
            <li>
              <button
                type="button"
                className="ghost-btn sm"
                onClick={() =>
                  sendToBacktest({
                    name: backtestName,
                    assets: symbols.map((s) => ({ symbol: s, name: label(s), tag: tagOf(s) })),
                  })
                }
              >
                균등 백테스트
              </button>
            </li>
          )}
        </ul>
      )}
    </div>
  )
}

/** Badge for a symbol when no search result is at hand. */
export function tagOf(symbol: string): string {
  if (symbol.endsWith('.KS')) return '코스피'
  if (symbol.endsWith('.KQ')) return '코스닥'
  return /^[A-Z]+(-[A-Z]+)?$/.test(symbol) ? '미국' : ''
}
