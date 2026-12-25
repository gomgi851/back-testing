import { Fragment, useEffect, useMemo, useState } from 'react'
import { fetchKrValueup, fetchKrValueupOne, type KrValueup, type KrValueupOne, type PlanCompany, type PlanMetric, type PlanRef, type PlanTarget, type PlanYear } from '../api'
import { Panel, Seg } from '../components/Panel'
import { pct, pct2 } from '../format'
import { navigate, onNavigate, pageOf } from '../router'

type Ratio = Exclude<PlanMetric, 'pbr'>
type View = PlanMetric | 'cancel' | 'all'
const VIEWS: [View, string][] = [
  ['roe', 'ROE'],
  ['payout', '배당성향'],
  ['return', '주주환원율'],
  ['pbr', 'PBR'],
  ['cancel', '자사주 소각'],
  ['all', '전체 공시'],
]
const NAMES: Record<PlanMetric, string> = { roe: 'ROE', payout: '배당성향', return: '주주환원율', pbr: 'PBR' }
const KINDS: Record<PlanRef['kind'], string> = { plan: '계획', progress: '이행현황', restated: '고배당 재공시', short: '약식' }
/** Right end of the shared scale; figures beyond it sit on the edge. */
const SCALE: Record<Ratio, number> = { roe: 0.25, payout: 1, return: 1.2 }

type SortKey = 'gap' | 'target' | 'year' | 'recent' | 'day'
const SORTS: SortKey[] = ['gap', 'target', 'year', 'recent', 'day']
type Settings = { v: View; sort: SortKey }
const DEFAULTS: Settings = { v: 'roe', sort: 'gap' }
const PAGE = 60

function fromUrl(): Settings | null {
  const q = new URLSearchParams(location.search)
  if (!q.has('v') && !q.has('sort')) return null
  return { v: VIEWS.find(([k]) => k === q.get('v'))?.[0] ?? DEFAULTS.v, sort: SORTS.find((k) => k === q.get('sort')) ?? DEFAULTS.sort }
}

export const kindUrl = (id: string) => `https://kind.krx.co.kr/common/disclsviewer.do?method=search&acptno=${id}`
const plain = (v: number) => `${+(v * 100).toFixed(1)}`

export function targetText(t: PlanTarget): string {
  const [unit, show] = t.metric === 'pbr' ? ['배', (v: number) => `${v}`] : ['%', plain]
  return `${show(t.low)}${t.high > t.low ? `~${show(t.high)}` : ''}${unit}${t.limit ? ` ${t.limit}` : ''}`
}
export const times = (v: number | null) => (v == null ? '–' : `${v.toFixed(2)}배`)
const point = (v: number) => `${v > 0 ? '+' : ''}${(v * 100).toFixed(1)}%p`

/** Results of the last years as dots, the latest one brightest, against the target. */
function Strip({ t, years }: { t: PlanTarget; years: PlanYear[] }) {
  const metric = t.metric as Ratio
  const x = (v: number) => 6 + 188 * Math.min(1, Math.max(0, v / SCALE[metric]))
  const dots = years.map((y) => y[metric])
  return (
    <svg className="plan-strip" viewBox="0 0 200 24" width="200" height="24" role="img" aria-label={`목표 ${targetText(t)}, 최근 실적 ${pct(dots[dots.length - 1])}`}>
      <line x1="6" x2="194" y1="12" y2="12" className="axis" />
      <rect x={x(t.low) - 1.5} width={Math.max(3, x(t.high) - x(t.low) + 3)} y="4" height="16" rx="1.5" className="aim" />
      {dots.map((v, i) => v != null && <circle key={i} cx={x(v)} cy="12" r="4" opacity={[0.3, 0.55, 1][i + 3 - dots.length]} />)}
    </svg>
  )
}

function Actual({ y, metric }: { y: PlanYear | undefined; metric: Ratio }) {
  if (!y) return <>–</>
  if (metric !== 'roe' && y.loss) return <span className="muted">적자</span>
  const v = y[metric]
  return <span className={metric !== 'roe' && v != null && v > 1 ? 'flag-warn' : ''}>{pct(v)}</span>
}

const latest = (c: PlanCompany, m: Ratio) => c.years[c.years.length - 1]?.[m] ?? null

export default function ValueupPage({ active }: { active: boolean }) {
  const [data, setData] = useState<KrValueup | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [cfg, setCfg] = useState<Settings>(() => (active && fromUrl()) || DEFAULTS)
  const { v: view, sort } = cfg
  const [query, setQuery] = useState('')
  const [limit, setLimit] = useState(PAGE)
  const [open, setOpen] = useState<string | null>(null)

  // the address carries view and order: a link or the back button sets them, any other visit keeps them
  useEffect(() => {
    if (!active) return
    const read = () => pageOf(location.pathname) === 'valueup' && setCfg((c) => fromUrl() ?? { ...c })
    read()
    return onNavigate(read)
  }, [active])
  useEffect(() => {
    if (active && pageOf(location.pathname) === 'valueup') history.replaceState(null, '', `/valueup?${new URLSearchParams(cfg)}`)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cfg])

  useEffect(() => {
    if (!active) return
    const ctl = new AbortController()
    let timer: number | undefined
    const tick = () =>
      fetchKrValueup(ctl.signal)
        .then((r) => {
          setData(r)
          setError(null)
          if (r.status === 'loading') timer = window.setTimeout(tick, r.error ? 15_000 : 3000)
          else if (r.refreshing || r.left || r.paused) timer = window.setTimeout(tick, r.refreshing ? 30_000 : 300_000)
        })
        .catch((e) => {
          if ((e as Error).name === 'AbortError') return
          setError((e as Error).message || '불러오지 못했어요.')
          timer = window.setTimeout(tick, 15_000)
        })
    tick()
    return () => {
      ctl.abort()
      window.clearTimeout(timer)
    }
  }, [active])

  const ready = data?.status === 'ready' ? data : null
  const q = query.trim().toLowerCase()
  const found = useMemo(() => (ready?.companies ?? []).filter((c) => !q || c.name.toLowerCase().includes(q) || c.code.toLowerCase().includes(q)), [ready, q])
  const aim = view === 'cancel' || view === 'all' ? null : view
  const ratio = aim === 'pbr' ? null : aim
  const rows = useMemo(() => {
    const list = found.flatMap<{ c: PlanCompany; t: PlanTarget | null }>((c) =>
      aim ? c.targets.filter((t) => t.metric === aim).map((t) => ({ c, t })) : view === 'cancel' && !c.cancel ? [] : [{ c, t: null }],
    )
    if (!aim) return list.sort((a, b) => day(b.c, view).localeCompare(day(a.c, view)))
    const value = ({ c, t }: { c: PlanCompany; t: PlanTarget | null }) =>
      sort === 'gap' ? t!.gap : sort === 'target' ? -t!.low : sort === 'year' ? t!.year : sort === 'recent' ? neg(ratio ? latest(c, ratio) : c.pbr) : -Number(t!.filing.day.replaceAll('-', ''))
    return list.sort((a, b) => {
      const x = value(a)
      const y = value(b)
      if (x == null || y == null) return Number(x == null) - Number(y == null)
      return x - y
    })
  }, [found, view, aim, ratio, sort])

  // the years most companies report; another one is named in the cell
  const heads = useMemo(() => {
    const n = new Map<number, number>()
    for (const c of ready?.companies ?? []) for (const y of c.years) n.set(y.year, (n.get(y.year) ?? 0) + 1)
    return [...n].sort((a, b) => b[1] - a[1]).slice(0, 3).map(([y]) => y).sort()
  }, [ready])

  const columns = ratio ? 9 : aim ? 6 : 5
  const head = (k: SortKey, label: string, up = false) => (
    <th scope="col" aria-sort={sort !== k ? 'none' : up ? 'ascending' : 'descending'}>
      <button type="button" className={`sort-btn ${sort === k ? 'on' : ''}`} onClick={() => setCfg({ v: view, sort: k })}>
        {label}
        <span aria-hidden>{up ? '▲' : '▼'}</span>
      </button>
    </th>
  )
  const count = new Set(rows.map((r) => r.c.code)).size

  return (
    <div className="page">
      <header className="page-head">
        <h1>밸류업 약속과 실제</h1>
      </header>
      <div className="rank-controls screen-controls">
        <Seg
          label="지표"
          value={view}
          onChange={(v) => {
            setCfg({ v, sort })
            setLimit(PAGE)
            setOpen(null)
          }}
          options={VIEWS}
        />
        <label className="field grow">
          <span className="field-label">검색</span>
          <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="회사 검색" />
        </label>
      </div>

      {error && <p className="run-error">{error}</p>}
      {!ready && !error && (
        <p className="muted center">{data?.status === 'loading' && data.error ? '공시 자료를 받지 못했어요. 잠시 뒤 다시 받아요.' : '공시 자료를 모으는 중…'}</p>
      )}
      {ready && (
        <Panel
          title={`${count.toLocaleString()}곳`}
          aside={
            <span className="panel-aside">
              공시 {ready.companies.length.toLocaleString()}곳{ready.none != null && `, 공시 없음 ${ready.none.toLocaleString()}곳`}
              {ready.left > 0 && `, ${ready.left.toLocaleString()}건 ${ready.refreshing ? '읽는 중' : '남음'}`}
            </span>
          }
          note="KIND의 기업가치 제고 계획 공시 본문에서 숫자로 적힌 목표를 자동으로 읽었어요. 뜻이 분명하지 않은 문장과 첨부 파일에만 있는 목표는 빠지니, 행을 열어 원문을 함께 보세요. 새 계획이 나오면 옛 목표는 쓰지 않고, 이행현황이나 고배당 재공시에 없는 목표는 직전 계획에서 가져와요. 실적은 연결 지배주주 기준 사업연도 값이에요. 배당성향은 배당 ÷ 순이익, 주주환원율은 (배당 + 자사주 매입) ÷ 순이익이라 소각액으로 세는 회사와 다를 수 있어요. 차이는 최근 실적 − 목표(범위면 낮은 쪽)이고, 별도·조정 이익·여러 해 평균처럼 기준이 다른 목표는 계산하지 않아요. 현재 PBR은 현재 주가 ÷ 최근 분기 주당순자산이에요. 목표 시점이 아직 오지 않은 경우가 많아 달성 여부를 뜻하지 않아요. 소각 결정은 계획을 공시하기 30일 전부터 세요. 고배당기업 여부는 회사가 스스로 판단해 신고한 값이에요."
        >
          <div className="table-wrap">
            <table className={`tbl clickable cancel-tbl plan-tbl ${aim ? '' : 'words'}`}>
              <thead>
                <tr>
                  <th scope="col">회사</th>
                  {ratio ? (
                    <>
                      {head('target', '목표')}
                      {head('year', '시점', true)}
                      {heads.map((y, i) =>
                        i === heads.length - 1 ? <Fragment key={y}>{head('recent', `${y}`)}</Fragment> : <th key={y} scope="col">{y}</th>,
                      )}
                      <th scope="col" className="plan-scale">
                        <span>0%</span>
                        <span>{SCALE[ratio] * 100}%</span>
                      </th>
                      {head('gap', '차이', true)}
                      {head('day', '공시일')}
                    </>
                  ) : aim ? (
                    <>
                      {head('target', '목표')}
                      {head('year', '시점', true)}
                      {head('recent', '현재 PBR')}
                      {head('gap', '차이', true)}
                      {head('day', '공시일')}
                    </>
                  ) : view === 'cancel' ? (
                    <>
                      <th scope="col">회사가 적은 말</th>
                      <th scope="col">계획 뒤 소각 결정</th>
                      <th scope="col">최근 결정</th>
                      <th scope="col">공시일</th>
                    </>
                  ) : (
                    <>
                      <th scope="col">읽은 목표</th>
                      <th scope="col">종류</th>
                      <th scope="col">고배당기업 신고</th>
                      <th scope="col">공시일</th>
                    </>
                  )}
                </tr>
              </thead>
              <tbody>
                {rows.slice(0, limit).map(({ c, t }, i) => {
                  const id = `${c.code}:${t ? `${t.low}-${t.high}` : ''}`
                  return (
                    <Fragment key={`${id}:${i}`}>
                      <tr className={open === id ? 'focus' : ''} onClick={() => setOpen((o) => (o === id ? null : id))}>
                        <th scope="row" className="name-cell">
                          <span>
                            <button type="button" className="row-btn" aria-expanded={open === id}>
                              {c.name}
                            </button>
                            <small>
                              {c.code}
                              {c.pending && ', 확인 중'}
                            </small>
                          </span>
                        </th>
                        {t && ratio ? (
                          <>
                            <td className="em">{targetText(t)}</td>
                            <td>{t.year ?? '–'}</td>
                            {heads.map((y, k) => {
                              const own = c.years[c.years.length - heads.length + k]
                              return (
                                <td key={y}>
                                  <Actual y={own} metric={ratio} />
                                  {own && own.year !== y && <small className="screen-sub">{own.year}</small>}
                                </td>
                              )
                            })}
                            <td className="plan-scale">
                              <Strip t={t} years={c.years} />
                            </td>
                            <td>{t.basis ? <span className="flag-warn">{t.basis}</span> : t.gap == null ? '–' : point(t.gap)}</td>
                            <td>{t.filing.day}</td>
                          </>
                        ) : t ? (
                          <>
                            <td className="em">{targetText(t)}</td>
                            <td>{t.year ?? '–'}</td>
                            <td>{times(c.pbr)}</td>
                            <td>{t.basis ? <span className="flag-warn">{t.basis}</span> : t.gap == null ? '–' : `${t.gap > 0 ? '+' : ''}${t.gap.toFixed(2)}배`}</td>
                            <td>{t.filing.day}</td>
                          </>
                        ) : view === 'cancel' && c.cancel ? (
                          <>
                            <td className="plan-words">{c.cancel.quote}</td>
                            <td>{c.cancel.after?.count ? `${c.cancel.after.count}건, ${pct2(c.cancel.after.ratio)}` : <span className="muted">{c.cancel.after ? '없음' : '확인 중'}</span>}</td>
                            <td>{c.cancel.after?.day ?? '–'}</td>
                            <td>{c.cancel.since}</td>
                          </>
                        ) : (
                          <>
                            <td className="plan-words">
                              {c.targets.length ? c.targets.map((x) => `${NAMES[x.metric]} ${targetText(x)}`).join(', ') : <span className="muted">{c.filing ? '본문에서 읽은 숫자 없음' : '확인 중'}</span>}
                            </td>
                            <td>{c.filing ? KINDS[c.filing.kind] : '–'}</td>
                            <td>{c.high_dividend == null ? '–' : c.high_dividend ? '해당' : '미해당'}</td>
                            <td>{c.filing?.day ?? '–'}</td>
                          </>
                        )}
                      </tr>
                      {open === id && (
                        <tr className="rank-detail-row">
                          <td colSpan={columns}>
                            <Detail c={c} />
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  )
                })}
                {!rows.length && (
                  <tr>
                    <td colSpan={columns} className="muted center">
                      {q ? (found.length ? '이 지표의 목표는 읽지 못했어요. 전체 공시에서 볼 수 있어요.' : '공시한 회사 중에 없어요.') : '해당하는 회사가 없어요.'}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          {rows.length > limit && (
            <button type="button" className="more-btn" onClick={() => setLimit((l) => l + PAGE * 2)}>
              더 보기 ({(rows.length - limit).toLocaleString()}개 남음)
            </button>
          )}
        </Panel>
      )}
    </div>
  )
}

const neg = (v: number | null) => (v == null ? null : -v)
const day = (c: PlanCompany, view: View) => (view === 'cancel' ? c.cancel?.since : c.filing?.day) ?? ''

function Detail({ c }: { c: PlanCompany }) {
  const [one, setOne] = useState<KrValueupOne | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    const ctl = new AbortController()
    fetchKrValueupOne(c.code, ctl.signal)
      .then(setOne)
      .catch((e) => (e as Error).name !== 'AbortError' && setFailed(true))
    return () => ctl.abort()
  }, [c.code])
  const full = one?.status === 'ready' ? one.company : null
  return (
    <div className="rank-detail">
      <div className="rank-links">
        <button type="button" className="ghost-btn" onClick={() => navigate('/stock', `?s=${c.symbol}`)}>
          종목 분석
        </button>
      </div>
      {full ? <PlanText c={full} /> : <p className="muted">{failed ? '본문을 불러오지 못했어요.' : '불러오는 중…'}</p>}
    </div>
  )
}

/** Targets with the sentence each one was read from, then the filing in the company's own words. */
export function PlanText({ c }: { c: PlanCompany }) {
  return (
    <div className="plan-text">
      {c.targets.length > 0 && (
        <dl>
          {c.targets.map((t, i) => (
            <div key={i}>
              <dt>
                {NAMES[t.metric]} {targetText(t)}
                <small>
                  {[t.year && `${t.year}년`, t.basis, t.filing.id !== c.filing?.id && `${t.filing.day} 공시`].filter(Boolean).join(', ')}
                </small>
              </dt>
              <dd>{t.quote}</dd>
            </div>
          ))}
        </dl>
      )}
      {c.text && (
        <div>
          <h4>{c.filed?.[0]?.day} 공시 본문</h4>
          <p>{c.text}</p>
          {c.pbr_plan && <p>{c.pbr_plan}</p>}
        </div>
      )}
      {c.filed && (
        <ul>
          {c.filed.map((f) => (
            <li key={f.id}>
              <a href={kindUrl(f.id)} target="_blank" rel="noreferrer">
                {f.day} {KINDS[f.kind]}{f.corrected && ` (${f.corrected} 정정)`} 원문
              </a>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
