import { useLayoutEffect, useMemo, useRef } from 'react'
import type { GroupDetail } from '../api'
import { moneyShort } from '../format'

const W = 152
const H = 46
const LEVEL_GAP = 36 // between a company and the row below it
const COL_GAP = 20
const STACK_GAP = 8
const INDENT = 22 // stacked companies sit right of their trunk line
const TRUNK = 8
const PAD = 16
const PEOPLE = 'people'

type Node = { id: string; name: string; sub: string; pct: number | null; x: number; y: number; loop: boolean; unlisted?: boolean; issue?: boolean; alert?: boolean }
type Link = { from: string; to: string; d: string }
type Stake = { from: string; to: string; pct: number | null }

/**
 * Ownership tree, owners on top: every company hangs on its largest listed owner (or on the unlisted
 * company in between, drawn as an outline), so lines never cross. Companies that own nothing listed are stacked under their owner to keep the chart narrow.
 * All other stakes appear as labels on the boxes once a company is selected.
 */
export default function OwnershipChart({ g, selected, onSelect }: { g: GroupDetail; selected: string | null; onSelect: (code: string | null) => void }) {
  const { nodes, links, stakes, width, height } = useMemo(() => layout(g), [g])
  const wrap = useRef<HTMLDivElement>(null)
  // on narrow screens the map scrolls sideways: start at the top owner, not at the left edge
  useLayoutEffect(() => {
    const el = wrap.current
    const top = nodes.find((n) => n.id === PEOPLE) ?? nodes.find((n) => n.y === PAD)
    if (el && top) el.scrollLeft = ((top.x + W / 2) / width) * el.scrollWidth - el.clientWidth / 2
  }, [nodes, width])
  const owners = new Map(stakes.filter((s) => s.to === selected).map((s) => [s.from, s.pct]))
  const owned = new Map(stakes.filter((s) => s.from === selected).map((s) => [s.to, s.pct]))
  const touches = (l: Link) => selected != null && (l.from === selected || l.to === selected)
  const toggle = (id: string) => onSelect(id === selected ? null : id)

  return (
    <>
      <div className="own-wrap" ref={wrap}>
        <svg
          className="own-svg"
          viewBox={`0 0 ${width} ${height}`}
          style={{ width: '100%', maxWidth: width, minWidth: Math.min(width, 800) }}
          role="group"
          aria-label={`${g.name} 그룹 지분 구조도`}
        >
          {[...links]
            .sort((a, b) => Number(touches(a)) - Number(touches(b)))
            .map((l) => (
              <path key={l.to} className={`own-line ${touches(l) ? 'on' : selected ? 'dim' : ''}`} d={l.d} />
            ))}
          {nodes.map((n) => {
            const role = n.id === selected ? 'on' : owners.has(n.id) ? 'owner' : owned.has(n.id) ? 'owned' : selected ? 'dim' : ''
            const sub =
              role === 'owner' ? stakeText('주주', owners.get(n.id)) : role === 'owned' ? stakeText('보유', owned.get(n.id)) : n.sub
            return (
              <g
                key={n.id}
                className={`own-node ${role} ${n.id === PEOPLE ? 'people' : n.unlisted ? 'unlisted' : ''} ${n.issue ? 'issue' : ''}`}
                transform={`translate(${n.x},${n.y})`}
                tabIndex={0}
                role="button"
                aria-pressed={n.id === selected}
                aria-label={[n.name, n.id === PEOPLE ? '' : n.unlisted ? '비상장·기타' : '상장', sub, n.alert ? '쟁점 있음' : ''].filter(Boolean).join(' ')}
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
                {n.pct != null && (!selected || role === 'on') && (
                  <text className="own-pct" x={W - 12} y={36}>
                    {n.pct.toFixed(1)}%
                  </text>
                )}
                {(n.loop || n.alert) && (
                  <text className="own-loop" x={W - 11} y={19}>
                    {n.loop && '↺'}
                    {n.alert && '!'}
                  </text>
                )}
              </g>
            )
          })}
        </svg>
      </div>
      <p className="own-legend">
        <span>
          <i className="listed" /> 상장
        </span>
        {nodes.some((n) => n.unlisted) && (
          <span>
            <i className="unlisted" /> 비상장·기타
          </span>
        )}
        <span>
          <i className="owner" /> 주주
        </span>
        <span>
          <i className="owned" /> 보유
        </span>
        {nodes.some((n) => n.loop) && (
          <span>
            <b>↺</b> 순환출자
          </span>
        )}
        {nodes.some((n) => n.alert) && (
          <span>
            <b>!</b> 쟁점
          </span>
        )}
      </p>
    </>
  )
}

const stakeText = (label: string, pct: number | null | undefined) => (pct == null ? label : `${label} · ${pct.toFixed(1)}%`)
/** Id of an unlisted company in the chart; listed ones use their code. */
export const unlistedId = (name: string) => `via:${name}`

function layout(g: GroupDetail) {
  type Item = Pick<GroupDetail['companies'][number], 'code' | 'name' | 'cap' | 'person' | 'parent'> & { known?: boolean; unlisted?: boolean; status?: string | null }
  const drawn = g.unlisted ?? []
  const names = new Set(drawn.map((u) => u.name))
  const idOf = unlistedId
  const between = new Map<string, Item>(
    drawn.map((u) => {
      const parent = !u.owner || u.owner === PEOPLE ? null : names.has(u.owner) ? idOf(u.owner) : u.owner
      return [idOf(u.name), { code: idOf(u.name), name: u.name, cap: 0, person: u.owner === PEOPLE ? (u.pct ?? 0) : 0, parent, known: u.owner != null, unlisted: true, status: u.news?.status }]
    }),
  )
  const edges: Stake[] = [...g.edges]
  for (const u of drawn) {
    const item = between.get(idOf(u.name))!
    if (item.parent) edges.push({ from: item.parent, to: item.code, pct: u.pct })
    for (const o of u.others) edges.push({ from: names.has(o.code) ? idOf(o.code) : o.code, to: item.code, pct: o.pct })
  }
  const listed = g.companies.map((c): Item => {
    for (const h of c.holders) if (h.kind === 'company' && names.has(h.name)) edges.push({ from: idOf(h.name), to: c.code, pct: h.pct })
    const item = { code: c.code, name: c.name, cap: c.cap, person: c.person, parent: c.parent, status: c.news?.status }
    if (!c.via || !names.has(c.via.name)) return item
    // unlisted owners are placed by the size of what hangs on them
    for (let u = between.get(idOf(c.via.name)); u; u = u.parent ? between.get(u.parent) : undefined) u.cap += c.cap
    return { ...item, parent: idOf(c.via.name) }
  })
  const byCap = [...listed, ...between.values()].sort((a, b) => b.cap - a.cap)
  const known = new Set(byCap.map((c) => c.code))
  const parentOf = new Map(byCap.map((c) => [c.code, c.parent && known.has(c.parent) ? c.parent : null]))
  const levelOf = new Map(g.companies.map((c) => [c.code, c.level]))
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

  const nodes: Node[] = []
  const links: Link[] = []
  const placed = new Set<string>()
  let bottom = 0
  const pctOf = (from: string, to: string) => edges.find((e) => e.from === from && e.to === to)?.pct ?? null
  const kidsOf = (code: string) => byCap.filter((k) => parentOf.get(k.code) === code && !placed.has(k.code))
  const add = (code: string, x: number, y: number, pct: number | null) => {
    const c = info.get(code)!
    placed.add(code)
    bottom = Math.max(bottom, y + H)
    const sub = c.unlisted ? (c.status ?? (c.known ? '비상장' : '비상장·기타 법인')) : moneyShort(c.cap, 'KRW')
    nodes.push({ id: code, name: c.name, sub, pct, x, y, loop: closesLoop.has(code), unlisted: !!c.unlisted, issue: !!c.status && c.unlisted, alert: !!c.status && !c.unlisted })
  }

  /** Place a company and everything below it from ``left`` on; returns the width used and its centre. */
  const place = (code: string, left: number, y: number, pct: number | null, isRoot: boolean): { width: number; cx: number } => {
    placed.add(code)
    const kids = kidsOf(code)
    const below = y + H + LEVEL_GAP
    const leaves = kids.filter((k) => !kidsOf(k.code).length)
    // a single leaf, or a holding company with leaves only, reads better side by side
    const row = leaves.length === 1 || (isRoot && leaves.length === kids.length)
    const stack = row ? [] : leaves
    const branches = row ? kids : kids.filter((k) => !stack.includes(k))

    if (!branches.length) {
      stack.forEach((k, i) => {
        const ky = y + H + 14 + i * (H + STACK_GAP)
        add(k.code, left + INDENT, ky, pctOf(code, k.code))
        links.push({ from: code, to: k.code, d: down(left + TRUNK, y + H, left + INDENT, ky + H / 2) })
      })
      add(code, left, y, pct)
      return { width: stack.length ? W + INDENT : W, cx: left + W / 2 }
    }

    let x = left
    const centres: { code: string; cx: number }[] = []
    for (const k of branches) {
      const r = place(k.code, x, below, pctOf(code, k.code), false)
      centres.push({ code: k.code, cx: r.cx })
      x += r.width + COL_GAP
    }
    const trunk = x + TRUNK
    const anchors = [...centres.map((c) => c.cx), ...(stack.length ? [trunk] : [])]
    const right = stack.length ? x + INDENT + W : x - COL_GAP
    const cx = Math.max(left + W / 2, (anchors[0] + anchors[anchors.length - 1]) / 2)
    centres.forEach((c) => links.push({ from: code, to: c.code, d: bus(cx, y + H, c.cx, below) }))
    stack.forEach((k, i) => {
      const ky = below + i * (H + STACK_GAP)
      add(k.code, x + INDENT, ky, pctOf(code, k.code))
      links.push({ from: code, to: k.code, d: bus(cx, y + H, trunk, ky + H / 2 - R) + ` Q${trunk},${ky + H / 2} ${trunk + R},${ky + H / 2} H${x + INDENT}` })
    })
    add(code, cx - W / 2, y, pct)
    return { width: Math.max(right, cx + W / 2) - left, cx }
  }

  let x = PAD
  const top = family.length ? PAD + H + LEVEL_GAP : PAD
  const heads = family.map((c) => {
    const r = place(c.code, x, top, c.person, true)
    x += r.width + COL_GAP * 1.5
    return { code: c.code, cx: r.cx }
  })
  if (heads.length) {
    const cx = (heads[0].cx + heads[heads.length - 1].cx) / 2
    nodes.push({ id: PEOPLE, name: g.head ? `${g.head} 등 개인` : '개인주주', sub: '총수 일가·임원', pct: null, x: cx - W / 2, y: PAD, loop: false })
    heads.forEach((h) => links.push({ from: PEOPLE, to: h.code, d: bus(cx, PAD + H, h.cx, top) }))
  }
  others.forEach((c) => {
    x += place(c.code, x, top, null, true).width + COL_GAP * 1.5
  })

  const stakes: Stake[] = [
    ...(family.length ? byCap.filter((c) => c.person >= 0.1).map((c) => ({ from: PEOPLE, to: c.code, pct: c.person })) : []),
    ...edges.filter((e) => e.pct == null || e.pct >= 0.1),
  ]
  return { nodes, links, stakes, width: x - COL_GAP * 1.5 + PAD, height: bottom + PAD }
}

const R = 7 // corner radius

/** From an owner's bottom edge down to a shared horizontal line, across, and down to the target. */
function bus(x1: number, y1: number, x2: number, y2: number) {
  const dx = x2 - x1
  if (Math.abs(dx) < 1) return `M${x1},${y1} V${y2}`
  const ym = y1 + LEVEL_GAP / 2
  const r = Math.min(R, Math.abs(dx) / 2)
  const s = Math.sign(dx)
  return `M${x1},${y1} V${ym - r} Q${x1},${ym} ${x1 + s * r},${ym} H${x2 - s * r} Q${x2},${ym} ${x2},${ym + r} V${y2}`
}

/** Straight down along a trunk line, then right into a stacked box. */
function down(x: number, y1: number, x2: number, y2: number) {
  return `M${x},${y1} V${y2 - R} Q${x},${y2} ${x + R},${y2} H${x2}`
}
