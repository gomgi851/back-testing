import { useEffect, useState } from 'react'
import SymbolSearch from './SymbolSearch'

const MAX = 12

/**
 * The list of stocks a lookup page shows. Kept in the URL (``?s=AAPL,005930.KS``, shareable)
 * while the page is open, and in localStorage between visits.
 */
export function usePicked(storageKey: string, defaults: string[], active: boolean) {
  const [symbols, setSymbols] = useState<string[]>(() => {
    const fromUrl = new URLSearchParams(location.search).get('s')
    if (active && fromUrl) return fromUrl.split(',').filter(Boolean).slice(0, MAX)
    try {
      const saved = JSON.parse(localStorage.getItem(storageKey) || 'null')
      if (Array.isArray(saved) && saved.length) return saved.slice(0, MAX)
    } catch {
      /* ignore */
    }
    return defaults
  })

  useEffect(() => {
    try {
      localStorage.setItem(storageKey, JSON.stringify(symbols))
    } catch {
      /* ignore */
    }
    if (active) {
      const q = symbols.length ? `?s=${symbols.join(',')}` : ''
      if (location.search !== q) history.replaceState(null, '', location.pathname + q)
    }
  }, [symbols, storageKey, active])

  const add = (s: string) => setSymbols((xs) => (xs.includes(s) || xs.length >= MAX ? xs : [...xs, s]))
  const remove = (s: string) => setSymbols((xs) => xs.filter((x) => x !== s))
  return { symbols, add, remove, max: MAX }
}

export default function StockPicker({
  symbols,
  names,
  onAdd,
  onRemove,
  max,
}: {
  symbols: string[]
  names: Record<string, string>
  onAdd: (symbol: string, name: string) => void
  onRemove: (symbol: string) => void
  max: number
}) {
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
              <span>{names[s] ?? s.replace(/\.(KS|KQ)$/, '')}</span>
              <button type="button" aria-label={`${names[s] ?? s} 빼기`} onClick={() => onRemove(s)}>
                ×
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
