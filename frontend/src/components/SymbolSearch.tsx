import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { searchSymbols, type SymbolInfo } from '../api'

const MARKET_LABEL: Record<string, string> = { KOSPI: '코스피', KOSDAQ: '코스닥' }

export function symbolTag(s: SymbolInfo): string {
  if (s.type === 'ETF') return 'ETF'
  if (s.type === 'INDEX') return '지수'
  return MARKET_LABEL[s.market] ?? s.market
}

type Props = {
  onPick: (s: SymbolInfo) => void
  exclude: string[]
  disabled?: boolean
}

/** Search box that adds a symbol. Results float (position: fixed) so no container clips them. */
export default function SymbolSearch({ onPick, exclude, disabled }: Props) {
  const [text, setText] = useState('')
  const [results, setResults] = useState<SymbolInfo[]>([])
  const [active, setActive] = useState(0)
  const [open, setOpen] = useState(false)
  const [searched, setSearched] = useState('')
  const listId = useId()
  const inputRef = useRef<HTMLInputElement>(null)
  const [pos, setPos] = useState<CSSProperties>({})

  useEffect(() => {
    const q = text.trim()
    if (!q) {
      setResults([])
      setSearched('')
      return
    }
    const ctl = new AbortController()
    const t = setTimeout(() => {
      searchSymbols(q, ctl.signal)
        .then((r) => {
          setResults(r)
          setActive(0)
          setSearched(q)
          setOpen(true)
        })
        .catch(() => {})
    }, 150)
    return () => {
      clearTimeout(t)
      ctl.abort()
    }
  }, [text])

  const show = open && text.trim() !== '' && searched !== ''
  useLayoutEffect(() => {
    if (!show) return
    const place = () => {
      const r = inputRef.current?.getBoundingClientRect()
      if (!r) return
      const below = window.innerHeight - r.bottom
      const width = Math.max(r.width, 320)
      const left = Math.min(r.left, window.innerWidth - width - 8)
      if (below > 260 || below > r.top) setPos({ top: r.bottom + 6, left, width, maxHeight: Math.min(360, below - 16) })
      else setPos({ bottom: window.innerHeight - r.top + 6, left, width, maxHeight: Math.min(360, r.top - 16) })
    }
    place()
    window.addEventListener('scroll', place, true)
    window.addEventListener('resize', place)
    return () => {
      window.removeEventListener('scroll', place, true)
      window.removeEventListener('resize', place)
    }
  }, [show, results.length])

  const pick = (s: SymbolInfo) => {
    onPick(s)
    setText('')
    setResults([])
    setOpen(false)
    inputRef.current?.focus()
  }

  return (
    <div className="search">
      <svg className="search-icon" viewBox="0 0 20 20" width="16" height="16" aria-hidden>
        <circle cx="9" cy="9" r="6" fill="none" stroke="currentColor" strokeWidth="2" />
        <path d="M14 14l4 4" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
      </svg>
      <input
        ref={inputRef}
        value={text}
        disabled={disabled}
        placeholder={disabled ? '종목은 최대 25개까지 담을 수 있어요' : '종목 검색해서 추가 — 애플, 삼성전자, SPY…'}
        role="combobox"
        aria-label="종목 검색"
        aria-expanded={show}
        aria-controls={listId}
        aria-autocomplete="list"
        onChange={(e) => {
          setText(e.target.value)
          setOpen(true)
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 120)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') {
            e.preventDefault()
            setActive((x) => Math.min(x + 1, results.length - 1))
          } else if (e.key === 'ArrowUp') {
            e.preventDefault()
            setActive((x) => Math.max(x - 1, 0))
          } else if (e.key === 'Enter') {
            e.preventDefault()
            if (results[active]) pick(results[active])
          } else if (e.key === 'Escape') {
            setOpen(false)
          }
        }}
      />
      {show && (
        <ul className="search-pop" id={listId} role="listbox" style={pos}>
          {results.length === 0 && <li className="search-empty">‘{searched}’ 검색 결과가 없어요</li>}
          {results.map((r, i) => {
            const added = exclude.includes(r.symbol)
            return (
              <li
                key={r.symbol}
                role="option"
                aria-selected={i === active}
                aria-disabled={added}
                className={`${i === active ? 'active' : ''} ${added ? 'added' : ''}`}
                onMouseEnter={() => setActive(i)}
                onMouseDown={(e) => {
                  e.preventDefault()
                  if (!added) pick(r)
                }}
              >
                <span className={`flag ${r.currency === 'KRW' ? 'kr' : 'us'}`} aria-hidden>
                  {r.currency === 'KRW' ? 'KR' : 'US'}
                </span>
                <span className="sp-main">
                  <span className="sp-name">{r.alias || r.name}</span>
                  <span className="sp-sub">
                    {r.code} · {symbolTag(r)}
                    {r.alias ? ` · ${r.name}` : ''}
                  </span>
                </span>
                {added && <span className="sp-added">추가됨</span>}
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
