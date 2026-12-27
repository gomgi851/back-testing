import { useId, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from 'react'
import type { SeriesResult } from '../api'

export const pfVar = (color: string) => ({ '--pf': color }) as CSSProperties

/** ``note`` (how the numbers are made) stays folded behind the ⓘ button. */
export function Panel({ title, aside, children, note, id: anchor }: { title: string; aside?: ReactNode; children: ReactNode; note?: ReactNode; id?: string }) {
  const [open, setOpen] = useState(false)
  const id = useId()
  return (
    <section className="panel" id={anchor} tabIndex={anchor ? -1 : undefined}>
      <div className="panel-head">
        <h3>
          {title}
          {note && (
            <button
              type="button"
              className="info-btn"
              aria-label={`${title} 계산 기준`}
              aria-expanded={open}
              aria-controls={id}
              onClick={() => setOpen((x) => !x)}
            >
              <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden>
                <circle cx="8" cy="8" r="6.75" fill="none" stroke="currentColor" strokeWidth="1.3" />
                <path d="M8 7.3v3.9" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
                <circle cx="8" cy="4.9" r="0.95" fill="currentColor" />
              </svg>
            </button>
          )}
        </h3>
        {aside}
      </div>
      {note && (
        <p className="note" id={id} hidden={!open}>
          {note}
        </p>
      )}
      {children}
    </section>
  )
}

export function Seg<T extends string>({
  value,
  options,
  onChange,
  label,
}: {
  value: T
  options: [T, string][]
  onChange: (v: T) => void
  label: string
}) {
  const on = Math.max(0, options.findIndex(([v]) => v === value))
  // one tab stop for the group; the arrow keys move the choice, as in a native radio group
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key]
    if (!step) return
    e.preventDefault()
    const next = (on + step + options.length) % options.length
    onChange(options[next][0])
    ;(e.currentTarget.children[next] as HTMLElement).focus()
  }
  return (
    <div className="segmented small" role="radiogroup" aria-label={label} onKeyDown={onKeyDown}>
      {options.map(([v, text], i) => (
        <button
          key={v}
          type="button"
          role="radio"
          aria-checked={value === v}
          tabIndex={i === on ? 0 : -1}
          className={value === v ? 'on' : ''}
          onClick={() => onChange(v)}
        >
          {text}
        </button>
      ))}
    </div>
  )
}

export function SeriesSelect({
  series,
  value,
  onChange,
}: {
  series: SeriesResult[]
  value: string
  onChange: (k: string) => void
}) {
  return (
    <select className="select-sm" value={value} onChange={(e) => onChange(e.target.value)} aria-label="대상 선택">
      {series.map((s) => (
        <option key={s.key} value={s.key}>
          {s.name}
        </option>
      ))}
    </select>
  )
}
