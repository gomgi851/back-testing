import { useMemo } from 'react'
import type { GroupDetail } from '../api'
import { moneyShort } from '../format'

const W = 138
const H = 46
const GAP_X = 64
const GAP_Y = 10
const ROOT_GAP = 16
const PAD = 16
const TRUNK = 12 // distance from the owner to the vertical line its children hang on
const PEOPLE = 'people'

type Node = { id: string; name: string; sub: string; x: number; y: number; loop: boolean }
type Link = { from: string; to: string; pct: number }

/**
 * Ownership tree: every company hangs on its largest listed owner, so lines never cross.
 * All other stakes appear as labels on the boxes once a company is selected.
 */
export default function OwnershipChart({ g, selected, onSelect }: { g: GroupDetail; selected: string | null; onSelect: (code: string | null) => void }) {
  const { nodes, links, stakes, width, height } = useMemo(() => layout(g), [g])
  const at = Object.fromEntries(nodes.map((n) => [n.id, n]))
  const owners = new Map(stakes.filter((s) => s.to === selected).map((s) => [s.from, s.pct]))
  const owned = new Map(stakes.filter((s) => s.from === selected).map((s) => [s.to, s.pct]))
  const toggle = (id: string) => onSelect(id === selected ? null : id)

  return (
    <>
      <div className="own-wrap">
        <svg
          className="own-svg"
          viewBox={`0 0 ${width} ${height}`}
          style={{ width: '100%', maxWidth: width, minWidth: Math.min(width, 940) }}
          role="group"
          aria-label={`${g.name} 그룹 지분 구조도`}
        >
          {links.map((l) => (
            <path
              key={l.to}
              className={`own-line ${selected ? (l.from === selected || l.to === selected ? 'on' : 'dim') : ''}`}
              d={elbow(at[l.from], at[l.to])}
            />
          ))}
          {links.map((l) => {
            const b = at[l.to]
            const on = l.from === selected || l.to === selected
            return (
              <g key={l.to} className={`own-pct ${selected && !on ? 'dim' : ''}`} transform={`translate(${b.x - 25},${b.y + H / 2})`}>
                <rect x={-21} y={-9} width={42} height={18} rx={9} />
                <text y={4}>{l.pct.toFixed(1)}%</text>
              </g>
            )
          })}
          {nodes.map((n) => {
            const role = n.id === selected ? 'on' : owners.has(n.id) ? 'owner' : owned.has(n.id) ? 'owned' : selected ? 'dim' : ''
            const sub =
              role === 'owner' ? `주주 · ${owners.get(n.id)!.toFixed(1)}%` : role === 'owned' ? `보유 · ${owned.get(n.id)!.toFixed(1)}%` : n.sub
            return (
              <g
                key={n.id}
                className={`own-node ${role} ${n.id === PEOPLE ? 'people' : ''}`}
                transform={`translate(${n.x},${n.y})`}
                tabIndex={0}
                role="button"
                aria-pressed={n.id === selected}
                aria-label={`${n.name} ${sub}`}
                onClick={() => toggle(n.id)}
                onKeyDown={(ev) => {
                  if (ev.key !== 'Enter' && ev.key !== ' ') return
                  ev.preventDefault()
                  toggle(n.id)
                }}
              >
                <title>{n.name}</title>
                <rect width={W} height={H} rx={8} />
                <text className="own-name" x={12} y={19}>
                  {n.name.length > 9 ? n.name.slice(0, 8) + '…' : n.name}
                </text>
                <text className="own-sub" x={12} y={36}>
                  {sub}
                </text>
                {n.loop && (
                  <text className="own-loop" x={W - 12} y={36}>
                    ↺
                  </text>
                )}
              </g>
            )
          })}
        </svg>
      </div>
      <p className="own-legend">
        <span>선은 가장 큰 상장 주주(맨 왼쪽은 개인)만 이었어요. 선이 없는 회사는 비상장사나 외부 회사가 최대주주예요.</span>
        <span>
          <i className="owner" /> 고른 회사의 주주
        </span>
        <span>
          <i className="owned" /> 고른 회사가 가진 곳
        </span>
        {nodes.some((n) => n.loop) && (
          <span>
            <b>↺</b> 왼쪽 회사 지분을 다시 가진 곳 (순환출자)
          </span>
        )}
      </p>
    </>
  )
}

function layout(g: GroupDetail) {
  const byCap = [...g.companies].sort((a, b) => b.cap - a.cap)
  const known = new Set(byCap.map((c) => c.code))
  const parentOf = new Map(byCap.map((c) => [c.code, c.parent && known.has(c.parent) ? c.parent : null]))
  const levelOf = new Map(byCap.map((c) => [c.code, c.level]))
  const info = new Map(byCap.map((c) => [c.code, c]))
  const loopPairs = new Set(g.loops.flatMap((l) => l.map((c, i) => `${c}>${l[(i + 1) % l.length]}`)))
  const closesLoop = new Set(
    g.edges.filter((e) => loopPairs.has(`${e.from}>${e.to}`) && levelOf.get(e.to)! < levelOf.get(e.from)!).map((e) => e.from),
  )

  const roots = byCap.filter((c) => !parentOf.get(c.code))
  const family = roots.filter((c) => c.person >= 1)
  const others = roots.filter((c) => c.person < 1)
  // the group's main company first, then by size
  family.sort((a, b) => Number(b.code === g.root) - Number(a.code === g.root) || b.cap - a.cap)
  const first = family.length ? 1 : 0

  const nodes: Node[] = []
  const links: Link[] = []
  const placed = new Set<string>()
  let y = PAD
  let cols = 0
  const place = (code: string, col: number): number => {
    placed.add(code)
    cols = Math.max(cols, col + 1)
    const c = info.get(code)!
    const kids = byCap.filter((k) => parentOf.get(k.code) === code && !placed.has(k.code))
    let top: number
    if (kids.length) {
      const ys = kids.map((k) => {
        links.push({ from: code, to: k.code, pct: g.edges.find((e) => e.from === code && e.to === k.code)?.pct ?? 0 })
        return place(k.code, col + 1)
      })
      top = (ys[0] + ys[ys.length - 1]) / 2
    } else {
      top = y
      y += H + GAP_Y
    }
    nodes.push({ id: code, name: c.name, sub: moneyShort(c.cap, 'KRW'), x: PAD + col * (W + GAP_X), y: top, loop: closesLoop.has(code) })
    return top
  }
  const placeAll = (list: typeof roots) =>
    list.map((c) => {
      const top = place(c.code, first)
      y += ROOT_GAP
      return top
    })

  const tops = placeAll(family)
  if (family.length) {
    nodes.push({
      id: PEOPLE, name: g.head ? `${g.head} 등 개인` : '개인주주', sub: '총수 일가·임원', x: PAD, y: (tops[0] + tops[tops.length - 1]) / 2, loop: false,
    })
    family.forEach((c) => links.push({ from: PEOPLE, to: c.code, pct: c.person }))
  }
  placeAll(others)

  const stakes: Link[] = [
    ...(family.length ? byCap.filter((c) => c.person >= 0.1).map((c) => ({ from: PEOPLE, to: c.code, pct: c.person })) : []),
    ...g.edges.filter((e) => e.pct >= 0.1),
  ]
  return { nodes, links, stakes, width: PAD * 2 + cols * (W + GAP_X) - GAP_X, height: y - GAP_Y - ROOT_GAP + PAD }
}

/** Right-angled connector with rounded corners. */
function elbow(a: Node, b: Node) {
  const x1 = a.x + W
  const y1 = a.y + H / 2
  const y2 = b.y + H / 2
  const xm = x1 + TRUNK
  const dy = y2 - y1
  if (Math.abs(dy) < 1) return `M${x1},${y1} H${b.x}`
  const r = Math.min(7, Math.abs(dy) / 2)
  const s = Math.sign(dy)
  return `M${x1},${y1} H${xm - r} Q${xm},${y1} ${xm},${y1 + s * r} V${y2 - s * r} Q${xm},${y2} ${xm + r},${y2} H${b.x}`
}
