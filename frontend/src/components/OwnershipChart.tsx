import { useMemo } from 'react'
import type { GroupDetail } from '../api'
import { moneyShort } from '../format'

const W = 132
const H = 44
const GAP_X = 62
const GAP_Y = 16
const PAD = 14
const PEOPLE = 'people'

type Node = { id: string; name: string; sub: string; level: number; x: number; y: number }
type Edge = { from: string; to: string; pct: number; main: boolean; loop: boolean }

/** Ownership map: owners on the left, the companies they own to the right. */
export default function OwnershipChart({ g, selected, onSelect }: { g: GroupDetail; selected: string | null; onSelect: (code: string | null) => void }) {
  const { nodes, edges, width, height } = useMemo(() => layout(g), [g])
  const at = Object.fromEntries(nodes.map((n) => [n.id, n]))
  const touches = (e: Edge) => selected != null && (e.from === selected || e.to === selected)
  const near = new Set(selected ? [selected, ...edges.filter(touches).flatMap((e) => [e.from, e.to])] : nodes.map((n) => n.id))
  // selected edges last, so they are drawn on top
  const ordered = [...edges].sort((a, b) => Number(touches(a)) - Number(touches(b)))

  return (
    <div className="own-wrap">
      <svg className="own-svg" viewBox={`0 0 ${width} ${height}`} style={{ width: '100%', maxWidth: width, minWidth: Math.min(width, 940) }} role="group" aria-label={`${g.name} 그룹 지분 구조도`}>
        {ordered.map((e) => {
          const a = at[e.from]
          const b = at[e.to]
          const on = touches(e)
          const label = on || (!selected && (e.main || e.loop))
          const { d, lx, ly } = route(a, b, height)
          return (
            <g key={`${e.from}-${e.to}`} className={`own-edge ${on ? 'on' : selected ? 'dim' : e.main ? 'main' : ''} ${e.loop ? 'loop' : ''}`}>
              <path d={d} />
              {label && (
                <text x={lx} y={ly}>
                  {e.pct.toFixed(1)}%
                </text>
              )}
            </g>
          )
        })}
        {nodes.map((n) => (
          <g
            key={n.id}
            className={`own-node ${n.id === selected ? 'on' : ''} ${near.has(n.id) ? '' : 'dim'} ${n.id === PEOPLE ? 'people' : ''}`}
            transform={`translate(${n.x},${n.y})`}
            tabIndex={0}
            role="button"
            aria-pressed={n.id === selected}
            aria-label={`${n.name} ${n.sub}`}
            onClick={() => onSelect(n.id === selected ? null : n.id)}
            onKeyDown={(ev) => {
              if (ev.key !== 'Enter' && ev.key !== ' ') return
              ev.preventDefault()
              onSelect(n.id === selected ? null : n.id)
            }}
          >
            <rect width={W} height={H} rx={6} />
            <text className="own-name" x={W / 2} y={18}>
              {n.name.length > 10 ? n.name.slice(0, 9) + '…' : n.name}
            </text>
            <text className="own-sub" x={W / 2} y={34}>
              {n.sub}
            </text>
          </g>
        ))}
      </svg>
    </div>
  )
}

function layout(g: GroupDetail) {
  const people = g.companies.filter((c) => c.person >= 1)
  const loopPairs = new Set(g.loops.flatMap((l) => l.map((c, i) => `${c}>${l[(i + 1) % l.length]}`)))
  const offset = people.length ? 0 : 1
  const cols: { id: string; name: string; sub: string; level: number }[][] = []
  const put = (level: number, n: { id: string; name: string; sub: string }) => (cols[level] ??= []).push({ ...n, level })
  if (people.length) put(0, { id: PEOPLE, name: g.head ? `${g.head} 등 개인` : '개인주주', sub: '총수 일가·임원' })
  const depth = Math.max(...g.companies.map((c) => c.level))
  const parentOf = Object.fromEntries(g.companies.map((c) => [c.code, c.parent]))
  for (let l = 1; l <= depth; l++) {
    const prev = (cols[l - 1 - offset] ?? []).map((n) => n.id)
    g.companies
      .filter((c) => c.level === l)
      .sort((a, b) => prev.indexOf(parentOf[a.code] ?? '') - prev.indexOf(parentOf[b.code] ?? '') || b.cap - a.cap)
      .forEach((c) => put(l - offset, { id: c.code, name: c.name, sub: moneyShort(c.cap, 'KRW') }))
  }
  const rows = Math.max(...cols.map((c) => c.length))
  const inner = rows * (H + GAP_Y) - GAP_Y
  const nodes: Node[] = cols.flatMap((c, i) => {
    const h = c.length * (H + GAP_Y) - GAP_Y
    return c.map((n, k) => ({ ...n, x: PAD + i * (W + GAP_X), y: PAD + (inner - h) / 2 + k * (H + GAP_Y) }))
  })
  const levelOf = Object.fromEntries(nodes.map((n) => [n.id, n.level]))
  const edges: Edge[] = [
    ...people.map((c) => ({ from: PEOPLE, to: c.code, pct: c.person, main: c.level === 1, loop: false })),
    ...g.edges
      .filter((e) => e.pct >= 1)
      .map((e) => ({
        ...e,
        main: parentOf[e.to] === e.from,
        loop: loopPairs.has(`${e.from}>${e.to}`) && levelOf[e.to] <= levelOf[e.from],
      })),
  ]
  const back = edges.some((e) => levelOf[e.to] < levelOf[e.from])
  return { nodes, edges, width: PAD * 2 + cols.length * (W + GAP_X) - GAP_X + 20, height: inner + PAD * 2 + (back ? 56 : 0) }
}

/** Curve between two boxes; links that run backwards go around the bottom. */
function route(a: Node, b: Node, height: number) {
  const y1 = a.y + H / 2
  const y2 = b.y + H / 2
  if (b.level > a.level) {
    const x1 = a.x + W
    const x2 = b.x
    const m = GAP_X / 2
    return { d: `M${x1},${y1} C${x1 + m},${y1} ${x2 - m},${y2} ${x2},${y2}`, lx: x2 - 22, ly: y2 - 5 }
  }
  if (b.level === a.level) {
    const x = a.x + W
    return { d: `M${x},${y1} C${x + 34},${y1} ${x + 34},${y2} ${x},${y2}`, lx: x + 28, ly: (y1 + y2) / 2 }
  }
  const low = height - 10
  const x1 = a.x + W / 2
  const x2 = b.x + W / 2
  return {
    d: `M${x1},${a.y + H} C${x1},${low} ${x1 - 30},${low} ${x1 - 60},${low} L${x2 + 60},${low} C${x2 + 30},${low} ${x2},${low} ${x2},${b.y + H}`,
    lx: x1 - 84,
    ly: low - 6,
  }
}
