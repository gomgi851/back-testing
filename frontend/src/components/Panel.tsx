import type { CSSProperties, ReactNode } from 'react'

export const pfVar = (color: string) => ({ '--pf': color }) as CSSProperties

export function Panel({ title, aside, children, note }: { title: string; aside?: ReactNode; children: ReactNode; note?: ReactNode }) {
  return (
    <section className="panel">
      <div className="panel-head">
        <h3>{title}</h3>
        {aside}
      </div>
      {children}
      {note && <p className="note">{note}</p>}
    </section>
  )
}
