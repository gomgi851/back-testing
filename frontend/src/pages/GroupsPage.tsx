import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { fetchGroup, seenGroup, fetchGroups, fetchSplits, type GroupCompany, type GroupDetail, type UnlistedCompany, type CompanyNews, type GroupRow, type SplitCase } from '../api'
import { splitOption } from '../charts'
import Discounts from '../components/Discounts'
import EChart from '../components/EChart'
import Fixes, { Structure, type CaseKey } from '../components/Fixes'
import OwnershipChart, { unlistedId } from '../components/OwnershipChart'
import { Panel } from '../components/Panel'
import { moneyShort, pct } from '../format'
import { navigate, sendToBacktest } from '../router'
import type { ChartTheme } from '../theme'

const p1 = (v: number | null | undefined) => (v == null ? '–' : `${v.toFixed(1)}%`)
const share = (v: number | null | undefined) => (v == null ? '–' : `${(v * 100).toFixed(0)}%`)
const won = (v: number) => moneyShort(v, 'KRW')
const day = (d: string) => d.replaceAll('-', '.')
const tone = (v: number | null | undefined) => (v == null || v === 0 ? '' : v > 0 ? 'up' : 'down')

const groupFromUrl = () => new URLSearchParams(location.search).get('g') ?? ''

type View = 'map' | 'compare' | 'splits' | 'issues'
const VIEWS: [View, string][] = [
  ['map', '지분 구조'],
  ['compare', '그룹 비교'],
  ['splits', '분할 사례'],
  ['issues', '문제점과 해법'],
]

export default function GroupsPage({ active, t }: { active: boolean; t: ChartTheme }) {
  const [rows, setRows] = useState<GroupRow[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [id, setId] = useState(() => groupFromUrl() || 'samsung')
  const shown = useRef(id)
  shown.current = id
  const [view, setView] = useState<View>('map')
  // the company selected in the diagram; kept here so that it survives a change of tab
  const [sel, setSel] = useState<string | null>(null)
  // set when the company was picked from the comparison: its card is then brought into view
  const jump = useRef(false)

  // a link such as /groups?g=lg picks the group, also when the page is already open
  useEffect(() => {
    const g = groupFromUrl()
    if (!active || !g || g === shown.current) return
    setId(g)
    setSel(null)
    setView('map')
  }, [active])

  // the first visit fetches every group in the background; poll until all are ready
  useEffect(() => {
    if (!active || !loading) return
    const ctl = new AbortController()
    let timer = 0
    let tries = 0
    const tick = () =>
      fetchGroups(ctl.signal)
        .then((r) => {
          setRows(r.groups)
          setError(null)
          if (!r.loading) setLoading(false)
          else if (++tries < 40) timer = window.setTimeout(tick, 2000)
          else setLoading(false)
        })
        .catch((e) => {
          if ((e as Error).name === 'AbortError') return
          setError((e as Error).message || '불러오지 못했어요.')
          setLoading(false)
        })
    tick()
    return () => {
      ctl.abort()
      clearTimeout(timer)
    }
  }, [active, loading])

  const [company, setCompany] = useState<CaseKey>('doosan')
  const toFix = (anchor: string, c?: CaseKey) => {
    if (c) setCompany(c)
    const el = document.getElementById(anchor)
    if (el instanceof HTMLDetailsElement) el.open = true
    el?.scrollIntoView({ block: 'start' })
    el?.focus({ preventScroll: true })
  }

  const [sort, setSort] = useState<SortKey>('cap')
  const pick = (g: string, company: string | null = null) => {
    setId(g)
    setSel(company)
    jump.current = company != null
    setView('map')
    history.replaceState(null, '', `/groups?g=${g}`)
  }

  return (
    <div className="page">
      <header className="page-head">
        <h1>기업구조</h1>
      </header>

      {error && <p className="run-error">{error}</p>}
      <nav className="tabs sub-tabs" role="tablist" aria-label="기업구조">
        {VIEWS.map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={view === k} className={view === k ? 'on' : ''} onClick={() => setView(k)}>
            {label}
          </button>
        ))}
      </nav>

      {view === 'map' && (
        <>
          <div className="pills" role="group" aria-label="그룹 선택">
            {rows.map((r) => (
              <button key={r.id} type="button" className={r.id === id ? 'on' : ''} aria-pressed={r.id === id} onClick={() => pick(r.id)}>
                {r.name}
              </button>
            ))}
          </div>
          <GroupPanel key={id} id={id} active={active} sel={sel} onSelect={setSel} jump={jump} t={t} />
        </>
      )}
      {view === 'compare' && <Overview rows={rows} loading={loading} id={id} sort={sort} onSort={setSort} onPick={pick} />}
      {view === 'splits' && <Splits active={active} t={t} />}
      {view === 'issues' && (
        <>
          <Issues rows={rows} toSplits={() => setView('splits')} toGroup={pick} toFix={toFix} />
          <Fixes t={t} jump={toFix} company={company} onCompany={setCompany} />
          <Rules />
        </>
      )}
    </div>
  )
}

type SortKey = 'listed' | 'cap' | 'dup' | 'control' | 'look' | 'gap' | 'loops' | 'holding' | 'issues'
const COLS: [SortKey, string, (r: GroupRow) => number | null | undefined][] = [
  ['listed', '상장사', (r) => r.listed],
  ['cap', '시가총액 합', (r) => r.total_cap],
  ['dup', '중복 계산', (r) => r.double_counted],
  ['control', '지배 지분', (r) => (r.head ? r.control : null)],
  ['look', '개인 실질 지분', (r) => (r.head ? r.family_look_through : null)],
  ['gap', '차이', (r) => (r.head && r.control != null && r.family_look_through != null ? r.control - r.family_look_through : null)],
  ['loops', '순환출자', (r) => r.loops],
  ['holding', '상장 지분 ÷ 시총', (r) => r.root?.listed_ratio],
  ['issues', '쟁점', (r) => r.issues?.length],
]

function Overview({
  rows,
  loading,
  id,
  sort,
  onSort,
  onPick,
}: {
  rows: GroupRow[]
  loading: boolean
  id: string
  sort: SortKey
  onSort: (k: SortKey) => void
  onPick: (g: string, company?: string) => void
}) {
  const value = COLS.find(([k]) => k === sort)![2]
  const gapOf = COLS.find(([k]) => k === 'gap')![2]
  // largest first; ties by size, groups without the figure last
  const sorted = [...rows].sort((a, b) => (value(b) ?? -Infinity) - (value(a) ?? -Infinity) || (b.total_cap ?? 0) - (a.total_cap ?? 0))
  return (
    <Panel
      title="그룹 비교"
      aside={loading && rows.length > 0 ? <span className="panel-aside">지분 자료 받는 중… {rows.filter((r) => r.ready).length}/{rows.length}</span> : undefined}
      note="중복 계산은 그룹 시가총액 중 같은 그룹의 다른 상장사가 들고 있는 몫이에요. 지배 지분은 최대주주와 특수관계인의 합계, 실질 지분은 개인(총수 일가·임원)의 몫을 상장 계열사 지분을 따라 끝까지 계산한 값이고 둘 다 시가총액으로 가중 평균했어요. 차이는 지배 지분에서 개인 실질 지분을 뺀 값이에요. 비상장사를 거친 지분은 주주가 확인된 곳만 넣어서 실질 지분은 실제보다 낮을 수 있어요."
    >
      <div className="table-wrap">
        <table className="tbl clickable groups-tbl">
          <thead>
            <tr>
              <th scope="col">그룹</th>
              {COLS.map(([k, label]) => (
                <th key={k} scope="col" className={k === 'issues' ? 'groups-issues' : undefined} aria-sort={sort === k ? 'descending' : 'none'}>
                  <button type="button" className={`sort-btn ${sort === k ? 'on' : ''}`} onClick={() => onSort(k)}>
                    {label}
                    <span aria-hidden>▼</span>
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {!rows.length && (
              <tr>
                <td colSpan={COLS.length + 1} className="muted center">
                  {loading ? '불러오는 중…' : '자료가 없어요.'}
                </td>
              </tr>
            )}
            {sorted.map((r) => (
              <tr
                key={r.id}
                className={r.id === id ? 'focus' : ''}
                tabIndex={0}
                onClick={() => onPick(r.id)}
                onKeyDown={(e) => e.key === 'Enter' && e.target === e.currentTarget && onPick(r.id)}
              >
                <th scope="row">{r.name}</th>
                {!r.ready ? (
                  <td colSpan={COLS.length} className="muted center">
                    {loading ? '지분 자료 받는 중…' : '자료를 받지 못했어요'}
                  </td>
                ) : (
                  <>
                    <td>{r.listed}개</td>
                    <td>{won(r.total_cap ?? 0)}</td>
                    <td>{share(r.double_counted)}</td>
                    <td>{r.head ? p1(r.control) : <span className="muted">총수 없음</span>}</td>
                    <td>{r.head ? p1(r.family_look_through) : '–'}</td>
                    <td>{gapOf(r) == null ? '–' : `${gapOf(r)!.toFixed(1)}%p`}</td>
                    <td>{r.loops ? <span className="flag-badge">! {r.loops}개</span> : <span className="muted">없음</span>}</td>
                    <td>
                      {r.root ? (
                        <>
                          {r.root.name} <b>{share(r.root.listed_ratio)}</b>
                        </>
                      ) : (
                        '–'
                      )}
                    </td>
                    <td className="groups-issues">
                      {r.issues?.length ? (
                        r.issues.map((s) => (
                          <button
                            key={s.name}
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation()
                              onPick(r.id, s.code ?? unlistedId(s.name))
                            }}
                          >
                            {s.name} <b>{s.status}</b>
                          </button>
                        ))
                      ) : (
                        <span className="muted">–</span>
                      )}
                    </td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  )
}

function GroupPanel({
  id,
  active,
  sel,
  onSelect,
  jump,
  t,
}: {
  id: string
  active: boolean
  sel: string | null
  onSelect: (company: string | null) => void
  jump: { current: boolean }
  t: ChartTheme
}) {
  const [g, setG] = useState<GroupDetail | null>(() => seenGroup(id))
  const [error, setError] = useState<string | null>(null)
  const card = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!active || g) return
    const ctl = new AbortController()
    fetchGroup(id, ctl.signal)
      .then(setG)
      .catch((e) => (e as Error).name !== 'AbortError' && setError((e as Error).message || '불러오지 못했어요.'))
    return () => ctl.abort()
  }, [id, active, g])
  useEffect(() => {
    if (!g || !jump.current) return
    jump.current = false
    card.current?.focus({ preventScroll: true })
    card.current?.scrollIntoView({ block: 'nearest' })
  }, [g, jump])

  if (!g)
    return (
      <Panel title="지분 구조">
        {error ? <p className="run-error">{error}</p> : <p className="muted center">지분 자료를 불러오는 중… 처음에는 몇 초 걸려요.</p>}
      </Panel>
    )

  const names = Object.fromEntries(g.companies.map((c) => [c.code, c.name]))
  const cur = g.companies.find((c) => c.code === sel)
  const curUnlisted = g.unlisted?.find((u) => unlistedId(u.name) === sel)
  return (
    <>
    <Panel
      title={`${g.name} 그룹 지분 구조`}
      aside={
        <button
          type="button"
          className="ghost-btn sm"
          onClick={() =>
            sendToBacktest({
              name: `${g.name} 그룹`,
              assets: g.companies.map((c) => ({ symbol: c.symbol, name: c.name, tag: c.symbol.endsWith('.KQ') ? 'KOSDAQ' : 'KOSPI' })),
            })
          }
        >
          균등 백테스트
        </button>
      }
      note="구조도의 %는 바로 위 주주의 지분이고, 선은 가장 큰 상장 주주(맨 위는 개인)만 이었어요. 개인 지분 합계보다 많이 가진 최대주주가 비상장사나 외부 회사면 점선 상자로 넣었고, 그 위 주주는 보도로 확인된 곳만 이었어요. 규모가 크거나 상장이 이슈인 비상장 계열사도 골라 넣었어요. 비상장사 지분율은 보도나 공시 시점 기준이고(개인 실질 지분은 비상장사의 자사주를 빼고 계산해요), 확인하지 못한 곳은 비워 뒀어요. 지분율은 최대주주·특수관계인 신고 기준(보통주)이에요. 리츠와 아주 작은 계열사도 뺐습니다. 상장 지분 가치는 보유 지분율 × 상대 회사 시가총액이며, 지주사의 자체 사업·비상장 자회사·빚·우선주는 넣지 않았어요. 보험사가 가진 지분에는 보험 계약자의 몫도 섞여 있습니다."
    >
      <div className="div-kpis four">
        <Kpi label="상장사 시가총액 합" value={won(g.total_cap)} sub={`그중 ${share(g.double_counted)}는 계열사끼리 가진 몫`} />
        <Kpi label="지배 지분 (가중 평균)" value={p1(g.control)} sub="최대주주 + 특수관계인" />
        <Kpi
          label="개인 실질 지분"
          value={g.head ? p1(g.family_look_through) : '–'}
          sub={g.head ? `직접 보유는 ${p1(g.family_direct)}` : '지배하는 개인 주주가 없어요'}
        />
        <Kpi
          label="순환출자"
          value={g.loops.length ? `${g.loops.length}개` : '없음'}
          sub={g.loops.length ? g.loops[0].concat(g.loops[0][0]).map((c) => names[c]).join(' → ') : '상장사 기준'}
        />
      </div>

      <div className="own-head">
        <h4>지분 구조도</h4>
      </div>
      <OwnershipChart g={g} selected={sel} onSelect={onSelect} />
      <div ref={card} className="own-focus" tabIndex={-1}>
        {cur && <CompanyCard c={cur} />}
        {curUnlisted && <UnlistedCard u={curUnlisted} names={names} />}
      </div>

    </Panel>
    <Discounts group={id} root={g.root} active={active} t={t} />
    <Panel title="상장사">
      <div className="table-wrap">
        <table className="tbl clickable groups-tbl">
          <thead>
            <tr>
              <th scope="col">회사</th>
              <th scope="col">시가총액</th>
              <th scope="col">상장 모회사</th>
              <th scope="col">지배 지분</th>
              <th scope="col">개인 실질</th>
              <th scope="col">차이</th>
              <th scope="col">상장 지분 ÷ 시총</th>
              <th scope="col">유동주식</th>
              <th scope="col">국민연금</th>
            </tr>
          </thead>
          <tbody>
            {g.companies.map((c) => (
              <tr
                key={c.code}
                className={c.code === sel ? 'focus' : ''}
                tabIndex={0}
                onClick={() => onSelect(c.code === sel ? null : c.code)}
                onKeyDown={(e) => e.key === 'Enter' && onSelect(c.code === sel ? null : c.code)}
              >
                <th scope="row" className="name-cell">
                  <span>
                    {c.name}
                    <small>{c.code}</small>
                  </span>
                </th>
                <td>{won(c.cap)}</td>
                <td>
                  {c.parent ? (
                    <>
                      {names[c.parent]} {p1(c.holders.find((h) => h.code === c.parent)?.pct)}
                    </>
                  ) : c.via?.owner ? (
                    <span title={`${c.via.name} 경유`}>
                      {names[c.via.owner]} {c.via.owner_pct == null ? '미확인' : p1((c.via.pct * c.via.owner_pct) / 100)}
                    </span>
                  ) : (
                    <span className="muted">–</span>
                  )}
                </td>
                <td>{p1(c.control)}</td>
                <td>{g.head ? p1(c.look_through) : '–'}</td>
                <td>{g.head && c.control != null ? `${(c.control - c.look_through).toFixed(1)}%p` : '–'}</td>
                <td>{c.listed_ratio ? share(c.listed_ratio) : <span className="muted">–</span>}</td>
                <td>{p1(c.float)}</td>
                <td>{p1(c.nps)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {g.missing.length > 0 && <p className="muted small">자료를 받지 못한 회사: {g.missing.join(', ')}</p>}
      {g.outdated && <p className="flag-warn small">자료를 새로 받지 못해 {day(g.outdated)} 자료가 섞여 있어요</p>}
    </Panel>
    </>
  )
}

function Kpi({ label, value, sub }: { label: string; value: string; sub: string }) {
  return (
    <div className="div-kpi">
      <span className="div-kpi-label">{label}</span>
      <strong className="div-kpi-value">{value}</strong>
      <span className="div-kpi-sub">{sub}</span>
    </div>
  )
}

function News({ n }: { n: CompanyNews }) {
  return (
    <div className="own-news">
      <h5>{n.status ?? '소식'}</h5>
      <p>
        {n.text}{' '}
        <a href={n.source} target="_blank" rel="noreferrer">
          {day(n.date)} 보도
        </a>
      </p>
    </div>
  )
}

function UnlistedCard({ u, names }: { u: UnlistedCompany; names: Record<string, string> }) {
  const owners = [...(u.owner ? [{ code: u.owner, pct: u.pct }] : []), ...u.others]
  return (
    <div className="own-card">
      <div className="own-card-head">
        <strong>{u.name}</strong>
        <span className="muted">{u.owner ? '비상장' : '비상장·기타 법인'}</span>
      </div>
      <div className="own-card-cols">
        <div>
          <h5>주요 주주</h5>
          {owners.length ? (
            <ul>
              {owners.map((o) => (
                <li key={o.code}>
                  <span>{o.code === 'people' ? '총수 일가' : (names[o.code] ?? o.code)}</span>
                  <b>{o.pct == null ? <span className="muted">미확인</span> : `${o.pct.toFixed(1)}%`}</b>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted small">확인된 주주가 없어요</p>
          )}
        </div>
        {u.news && <News n={u.news} />}
      </div>
    </div>
  )
}

function CompanyCard({ c }: { c: GroupCompany }) {
  return (
    <div className="own-card">
      <div className="own-card-head">
        <strong>{c.name}</strong>
        <span className="muted">{won(c.cap)}</span>
        <button type="button" className="ghost-btn sm" onClick={() => navigate('/stock', `?s=${c.symbol}`)}>
          종목 분석
        </button>
        <button type="button" className="ghost-btn sm" onClick={() => navigate('/dividends', `?add=${c.symbol}`)}>
          배당 조회
        </button>
      </div>
      <div className="own-card-cols">
        <div>
          <h5>주요 주주 (최대주주 측)</h5>
          <ul>
            {c.holders.map((h) => (
              <li key={h.name}>
                <span>
                  {h.name}
                  <small>{{ listed: '상장 계열사', person: '개인', foundation: '재단', company: '비상장·기타 법인', institution: '기관', self: '자사' }[h.kind]}</small>
                </span>
                <b>{h.pct.toFixed(1)}%</b>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h5>가지고 있는 상장 계열사</h5>
          {c.holds.length ? (
            <ul>
              {c.holds.map((h) => (
                <li key={h.code}>
                  <span>
                    {h.name}
                    <small>{h.pct.toFixed(1)}%</small>
                  </span>
                  <b>{won(h.value)}</b>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted small">없음</p>
          )}
        </div>
        {c.news && <News n={c.news} />}
      </div>
    </div>
  )
}

function Splits({ active, t }: { active: boolean; t: ChartTheme }) {
  const [cases, setCases] = useState<SplitCase[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [kind, setKind] = useState<SplitCase['kind']>('physical')
  const [sel, setSel] = useState('lgchem')
  useEffect(() => {
    if (!active || cases) return
    const ctl = new AbortController()
    fetchSplits(ctl.signal)
      .then(setCases)
      .catch((e) => (e as Error).name !== 'AbortError' && setError((e as Error).message || '불러오지 못했어요.'))
    return () => ctl.abort()
  }, [active, cases])

  const list = (cases ?? []).filter((c) => c.kind === kind)
  const cur = list.find((c) => c.id === sel) ?? list[0]
  const option = useMemo(() => (cur ? splitOption(cur, t) : null), [cur, t])
  const behind = (k: 'y1' | 'now') => list.filter((c) => (c.returns[k].excess ?? 0) < 0).length

  return (
    <Panel
      title="물적분할·인적분할 사례"
      aside={
        <div className="segmented small" role="group" aria-label="분할 방식">
          <button type="button" className={kind === 'physical' ? 'on' : ''} onClick={() => setKind('physical')}>
            물적분할
          </button>
          <button type="button" className={kind === 'spinoff' ? 'on' : ''} onClick={() => setKind('spinoff')}>
            인적분할
          </button>
        </div>
      }
      note="물적분할은 떼어낸 회사를 모회사가 100% 갖는 방식, 인적분할은 기존 주주가 새 회사 주식을 지분율대로 받는 방식이에요. 발표 직전 거래일 종가에서 시작한 주가 수익률이에요. 배당은 주식과 코스피 모두 뺐습니다. 인적분할은 새로 받은 주식까지 합친 가치로 계산했어요. 널리 알려진 사례만 골랐기 때문에 물적분할 전체의 평균이 아니고, 주가에는 업황 등 다른 원인도 함께 들어 있어요. 코스피도 일부 대형주의 움직임에 크게 좌우됩니다."
    >
      {list.length > 0 && (
        <p className="split-lead">
          코스피보다 뒤처진 사례 <b>1년 뒤 {behind('y1')}/{list.length}</b> · <b>지금까지 {behind('now')}/{list.length}</b>
        </p>
      )}
      {error && <p className="run-error">{error}</p>}
      {!cases && !error && <p className="muted center">주가를 불러오는 중…</p>}
      {list.length > 0 && (
        <div className="table-wrap">
          <table className="tbl clickable groups-tbl">
            <thead>
              <tr>
                <th scope="col">회사 → 떼어낸 회사</th>
                <th scope="col">발표</th>
                <th scope="col">신설회사 상장</th>
                <th scope="col">1년 뒤</th>
                <th scope="col">코스피 대비</th>
                <th scope="col">3년 뒤</th>
                <th scope="col">코스피 대비</th>
                <th scope="col">지금까지</th>
                <th scope="col">코스피 대비</th>
              </tr>
            </thead>
            <tbody>
              {list.map((c) => (
                <tr
                  key={c.id}
                  className={cur?.id === c.id ? 'focus' : ''}
                  tabIndex={0}
                  onClick={() => setSel(c.id)}
                  onKeyDown={(e) => e.key === 'Enter' && setSel(c.id)}
                >
                  <th scope="row" className="name-cell">
                    <span>
                      {c.parent_name} → {c.child_name}
                      <small>{c.business}</small>
                    </span>
                  </th>
                  <td>{day(c.announced)}</td>
                  <td>{c.listed ? day(c.listed) : <span className="muted">비상장</span>}</td>
                  {(['y1', 'y3', 'now'] as const).flatMap((k) => [
                    <td key={k} className={tone(c.returns[k].holder)}>
                      {pct(c.returns[k].holder, true)}
                    </td>,
                    <td key={`${k}x`} className={tone(c.returns[k].excess)}>
                      {c.returns[k].excess == null ? '–' : `${c.returns[k].excess! > 0 ? '+' : ''}${(c.returns[k].excess! * 100).toFixed(0)}%p`}
                    </td>,
                  ])}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {cur && option && (
        <div className="sub-chart">
          <div className="sub-chart-head">
            <h4>
              {cur.parent_name} → {cur.child_name}
            </h4>
            <span className="muted">{day(cur.base_date)} = 100</span>
          </div>
          <EChart option={option} height={280} ariaLabel={`${cur.parent_name} 분할 발표 이후 주가와 코스피`} />
          <p className="muted small">
            {cur.note}
            {cur.child_return != null && ` 신설회사 주가는 상장 첫날 종가 대비 ${pct(cur.child_return, true)}예요.`}{' '}
            <a href={cur.source} target="_blank" rel="noreferrer">
              출처
            </a>
          </p>
        </div>
      )}
    </Panel>
  )
}

/** The usual complaints about Korean stocks, each with a number from the tables above. */
type IssuesProps = { rows: GroupRow[]; toSplits: () => void; toGroup: (id: string) => void; toFix: (anchor: string, company?: CaseKey) => void }
function Issues({ rows, toSplits, toGroup, toFix }: IssuesProps) {
  const ready = rows.filter((r) => r.ready)
  const max = (f: (r: GroupRow) => number) => (ready.length ? ready.reduce((a, b) => (f(b) > f(a) ? b : a)) : null)
  const dup = max((r) => r.double_counted ?? 0)
  const gap = max((r) => (r.head ? (r.control ?? 0) - (r.family_look_through ?? 0) : -1))
  const hold = ready.filter((r) => (r.root?.listed_ratio ?? 0) > 1)
  const loop = ready.filter((r) => r.loops)
  const items: { title: string; fact: string | null; text: string; check: string; fix: [label: string, anchor: string, company?: CaseKey]; more?: { label: string; go: () => void }; figure?: ReactNode }[] = [
    {
      title: '중복상장',
      fix: ['메리츠 사례 보기', 'fix-meritz'],
      fact: dup && `${dup.name} 그룹 시총의 ${share(dup.double_counted)}가 계열사끼리 가진 몫`,
      text: '모회사와 자회사가 함께 상장돼 같은 이익이 두 번 거래돼요. 자회사 주식을 직접 살 수 있으니 모회사를 살 이유가 줄어듭니다.',
      check: '모회사를 살 때는 이익이 어느 회사에서 나오는지, 자회사를 직접 사는 것보다 나은지 비교해 보세요.',
    },
    {
      title: '지주사 할인',
      fix: ['메리츠가 합친 이유 보기', 'fix-flow'],
      fact: hold.length ? `상장 지분 가치보다 시총이 작은 대표 회사: ${hold.map((r) => r.root!.name).join(', ')}` : null,
      text: '지주사 시가총액이 가진 지분의 가치보다 낮은 경우가 많아요. 자회사 돈을 마음대로 쓸 수 없고, 팔 계획이 없는 지분이라 시장이 깎아서 봅니다.',
      check: '할인 폭만 보고 사기보다 배당, 자사주 소각처럼 할인이 줄어들 계기가 있는지 보세요.',
      more: hold.length ? { label: '할인율 추이 보기', go: () => toGroup(hold[0].id) } : undefined,
    },
    {
      title: '적은 지분으로 큰 지배',
      fix: ['두산 사례 보기', 'fix-cases', 'doosan'],
      figure: (
        <Structure
          label="예시: 개인이 지주사 30%, 지주사가 사업회사 40%를 가지면 개인의 실제 몫은 12%"
          boxes={[
            { id: 'p', x: 0, y: 0, name: '개인', kind: 'people' },
            { id: 'h', x: 0, y: 90, name: '지주사' },
            { id: 'b', x: 0, y: 180, name: '사업회사', sub: '개인의 몫 12%' },
          ]}
          links={[
            ['p', 'h', '30%'],
            ['h', 'b', '40%'],
          ]}
        />
      ),
      fact: gap && gap.head ? `${gap.name}: 지배 ${p1(gap.control)}, 개인 실질 ${p1(gap.family_look_through)}` : null,
      text: '계열사 지분을 거치면 적은 돈으로 많은 의결권을 쓸 수 있어요. 지배주주의 이익과 일반주주의 이익이 갈릴 수 있는 지점입니다.',
      check: '합병 비율, 내부거래, 유상증자처럼 이해가 엇갈리는 결정을 회사가 과거에 어떻게 했는지 확인해 보세요.',
    },
    {
      title: '순환출자',
      fix: ['고려아연 사례 보기', 'fix-cases', 'zinc'],
      figure: (
        <Structure
          label="예시: A가 B를, B가 C를, C가 다시 A를 보유하는 고리"
          boxes={[
            { id: 'a', x: 0, y: 0, name: 'A' },
            { id: 'b', x: 190, y: 0, name: 'B' },
            { id: 'c', x: 190, y: 90, name: 'C' },
          ]}
          links={[
            ['a', 'b'],
            ['b', 'c'],
            ['c', 'a'],
          ]}
        />
      ),
      fact: loop.length ? `${loop.map((r) => r.name).join(', ')} 그룹에 남아 있음 (이 페이지의 상장사 기준)` : null,
      text: 'A가 B를, B가 C를, C가 다시 A를 갖는 고리예요. 같은 자본이 여러 번 의결권으로 쓰입니다. 해소 방식에 따라 회사별 유불리가 달라져요.',
      check: '구조 개편 기대만으로 오르내리는 일이 잦으니, 개편이 없어도 괜찮은 가격인지 따져 보세요.',
    },
    {
      title: '물적분할 뒤 상장',
      fix: ['달라진 규칙 보기', 'rule-split'],
      figure: (
        <Structure
          label="예시: 모회사가 100% 가졌던 자회사가 새 주식을 팔아 상장하면 모회사 70%, 새 주주 30%"
          boxes={[
            { id: 'o', x: 0, y: 0, name: '기존 주주', kind: 'people' },
            { id: 'n', x: 190, y: 90, name: '새 주주', sub: '자회사에 돈을 넣음', kind: 'unlisted' },
            { id: 'm', x: 0, y: 90, name: '모회사', sub: '상장' },
            { id: 's', x: 95, y: 190, name: '성장 자회사', sub: '새로 상장' },
          ]}
          links={[
            ['o', 'm'],
            ['m', 's', '100% → 70%'],
            ['n', 's', '30%'],
          ]}
        />
      ),
      fact: null,
      more: { label: '분할 사례 보기', go: toSplits },
      text: '성장 사업을 자회사로 떼어 새 주식을 팔아 상장하면 모회사가 가진 몫이 줄고, 그 사업을 직접 살 수 있어 모회사를 살 이유도 약해져요. 대신 자회사에 투자금이 들어오니, 그 돈으로 얼마나 크는지가 중요합니다.',
      check: '큰돈이 필요한 성장 사업이 회사 안에 있다면, 자금을 어떻게 마련할 계획인지 살펴보세요.',
    },
    {
      title: '인색한 주주환원',
      fix: ['메리츠 환원율 보기', 'fix-payout'],
      fact: null,
      more: { label: '주주환원 랭킹 보기', go: () => navigate('/ranking') },
      text: '번 돈을 제대로 투자하지도, 주주에게 돌려주지도 않으면 자기자본 대비 이익률(ROE)이 낮아져요. 시장이 회사를 순자산보다 싸게 치는 흔한 이유입니다.',
      check: '자사주는 사는 것보다 소각하는지가 중요해요. 발행주식 수가 실제로 줄었는지 확인하세요.',
    },
  ]
  return (
    <Panel
      title="한국 주식의 문제점"
    >
      <div className="checklist">
        {items.map((x) => (
          <details key={x.title} className="check-card issue">
            <summary>
              <span className="check-title">{x.title}</span>
              {x.fact && <small className="issue-fact">{x.fact}</small>}
            </summary>
            {x.figure && (
              <div className="issue-figure">
                <small>예시</small>
                {x.figure}
              </div>
            )}
            <p>{x.text}</p>
            <p className="issue-check">{x.check}</p>
            <div className="issue-go">
              <button type="button" className="ghost-btn sm" onClick={() => toFix(x.fix[1], x.fix[2])}>
                {x.fix[0]}
              </button>
              {x.more && (
                <button type="button" className="ghost-btn sm" onClick={x.more.go}>
                  {x.more.label}
                </button>
              )}
            </div>
          </details>
        ))}
      </div>
    </Panel>
  )
}

const RULES: { id?: string; date: string; title: string; text: string; url: string }[] = [
  {
    id: 'rule-split',
    date: '2022.12',
    title: '물적분할 반대주주에게 주식매수청구권',
    text: '상장사가 물적분할을 결의하면 반대한 주주가 회사에 주식을 사 달라고 요구할 수 있게 됐어요. 시행령 개정안이 12월 20일 국무회의를 통과했습니다.',
    url: 'https://www.fsc.go.kr/no010101/79125',
  },
  {
    date: '2025.07',
    title: '1차 상법 개정: 이사의 충실의무를 주주까지',
    text: '7월 22일 공포. 이사가 회사뿐 아니라 주주에게도 충실해야 한다고 법에 적었어요.',
    url: 'https://www.lawtimes.co.kr/news/articleView.html?idxno=209523',
  },
  {
    date: '2026.03',
    title: '3차 상법 개정: 자사주 원칙적 소각',
    text: '3월 6일 시행. 새로 산 자사주는 1년 안에 소각하는 것이 원칙이고, 계속 가지려면 주주총회 승인을 받아야 해요.',
    url: 'https://www.moj.go.kr/bbs/moj/182/491790/download.do',
  },
  {
    date: '2026.08',
    title: '중복상장 원칙 금지, 예외 허용',
    text: '8월 3일 시행된 거래소 규정이에요. 물적분할한 자회사를 상장하려면 모회사 주주의 동의를 받아야 하고, 이때 최대주주 의결권은 3%까지만 인정돼요.',
    url: 'https://news.nate.com/view/20260731n25963',
  },
  {
    date: '2026.09',
    title: '2차 상법 개정: 집중투표제 의무화',
    text: '9월 10일부터 자산 2조 원 이상 상장사는 정관으로 집중투표제를 막을 수 없어요. 일반주주가 원하는 이사를 뽑을 가능성이 커졌습니다.',
    url: 'https://www.lawtimes.co.kr/news/articleView.html?idxno=217140',
  },
  {
    date: '2026.12',
    title: '주가 누르기 방지법: 낮은 주가로 상속세 줄이기 제한',
    text: '12월 2일 국회를 통과했어요. 주가순자산비율(PBR)이 0.8배 미만인 상장사는 상속·증여 때 시가 대신 다른 평가 방법을 적용할 수 있어요. 업종 안에서 PBR이 높은 편이거나 주주환원 요건을 채운 회사, 경영난을 겪는 회사는 빠져요. 2028년 1월 이후 상속·증여분부터예요.',
    url: 'https://news.bizwatch.co.kr/article/market/2026/12/03/0001',
  },
]

function Rules() {
  return (
    <Panel title="달라지는 규칙" note="2026년 12월 25~27일에 확인한 내용이에요. 법률 해석이 아니니 정확한 내용은 원문에서 확인하세요.">
      <ol className="rules">
        {RULES.map((r) => (
          <li key={r.title}>
            <time>{r.date}</time>
            <details id={r.id} tabIndex={r.id ? -1 : undefined}>
              <summary>{r.title}</summary>
              <p>
                {r.text}{' '}
                <a href={r.url} target="_blank" rel="noreferrer">
                  출처
                </a>
              </p>
            </details>
          </li>
        ))}
      </ol>
    </Panel>
  )
}
