import { Fragment, useEffect, useMemo, useState } from 'react'
import { fetchKrCancel, type CancelCompany, type KrCancel } from '../api'
import { HELD_COLS, HeldPanel, type HeldKey } from '../components/OwnShares'
import { Panel, Seg } from '../components/Panel'
import { moneyShort, pct, pct2 } from '../format'
import { navigate, onNavigate, pageOf } from '../router'

type SortKey = 'ratio' | 'cancelled' | 'bought' | 'share' | 'day'
const COLS: [SortKey, string][] = [
  ['ratio', '줄어드는 주식'],
  ['cancelled', '소각 결정액'],
  ['bought', '자사주 매입액'],
  ['share', '매입 대비 소각'],
  ['day', '최근 결정'],
]
type View = 'held' | 'all' | 'cancelled' | 'kept'
const PAGE = 50

const VIEWS: [View, string][] = [
  ['held', '보유 자사주'],
  ['all', '전체'],
  ['cancelled', '소각 결정'],
  ['kept', '매입만 하고 소각 결정 없음'],
]
/** The two tables have their own columns, so each view keeps to the orders it knows. */
type Settings = { v: View; sort: SortKey | HeldKey }
const DEFAULTS: Settings = { v: 'held', sort: 'undecided' }
const FIRST: Record<View, SortKey | HeldKey> = { held: 'undecided', all: 'ratio', cancelled: 'ratio', kept: 'bought' }

function fromUrl(): Settings | null {
  const q = new URLSearchParams(location.search)
  if (!q.has('v') && !q.has('sort')) return null
  const v = VIEWS.find(([k]) => k === q.get('v'))?.[0] ?? 'all' // links from before the view of holdings may name the order only
  const known: [SortKey | HeldKey, string][] = v === 'held' ? HELD_COLS : COLS
  return { v, sort: known.find(([k]) => k === q.get('sort'))?.[0] ?? (v === 'held' ? 'undecided' : 'ratio') }
}

const sortValue = (c: CancelCompany, k: SortKey): number | string | null => (k === 'day' ? c.events[0]?.day ?? null : c[k])

export default function CancelPage({ active }: { active: boolean }) {
  const [data, setData] = useState<KrCancel | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [cfg, setCfg] = useState<Settings>(() => (active && fromUrl()) || DEFAULTS)
  const view = cfg.v
  const sort = (view === 'held' ? 'ratio' : cfg.sort) as SortKey
  const [query, setQuery] = useState('')
  const [limit, setLimit] = useState(PAGE)
  const [open, setOpen] = useState<string | null>(null)

  // the address carries view and order: a link or the back button sets them, any other visit keeps them
  useEffect(() => {
    if (!active) return
    const read = () => pageOf(location.pathname) === 'cancel' && setCfg((c) => fromUrl() ?? { ...c })
    read()
    return onNavigate(read)
  }, [active])
  useEffect(() => {
    if (active && pageOf(location.pathname) === 'cancel') history.replaceState(null, '', `/cancel?${new URLSearchParams(cfg)}`)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cfg])

  useEffect(() => {
    if (!active) return
    const ctl = new AbortController()
    let timer: number | undefined
    const tick = () =>
      fetchKrCancel(ctl.signal)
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
  const rows = useMemo(() => {
    const q = query.trim().toLowerCase()
    return (ready?.companies ?? [])
      .filter((c) =>
        q
          ? c.name.toLowerCase().includes(q) || c.code.toLowerCase().includes(q)
          : view === 'all' || (view === 'cancelled' ? c.events.length > 0 : !c.events.length && !c.pending),
      )
      .sort((a, b) => {
        const x = sortValue(a, sort)
        const y = sortValue(b, sort)
        if (x == null || y == null) return Number(x == null) - Number(y == null)
        return x < y ? 1 : x > y ? -1 : b.bought - a.bought
      })
  }, [ready, query, view, sort])

  return (
    <div className="page">
      <header className="page-head">
        <h1>자사주 소각</h1>
      </header>
      <div className="rank-controls screen-controls">
        <Seg
          label="보기"
          value={view}
          onChange={(v) => {
            setCfg({ v, sort: FIRST[v] })
            setLimit(PAGE)
          }}
          options={VIEWS}
        />
        <label className="field grow">
          <span className="field-label">검색</span>
          <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="회사 검색" />
        </label>
      </div>

      {view === 'held' && (
        <HeldPanel active={active} query={query} sort={cfg.sort as HeldKey} onSort={(k) => setCfg({ v: 'held', sort: k })} filings={ready?.companies ?? []} />
      )}
      {view !== 'held' && error && <p className="run-error">{error}</p>}
      {view !== 'held' && !ready && !error && (
        <p className="muted center">{data?.status === 'loading' && data.error ? '공시 자료를 받지 못했어요. 잠시 뒤 다시 받아요.' : '공시 자료를 모으는 중…'}</p>
      )}
      {view !== 'held' && ready && (
        <Panel
          title={`${rows.length.toLocaleString()}곳`}
          aside={(ready.left > 0 || ready.paused) && <span className="panel-aside">
                {ready.paused && !ready.left ? '공시 목록을 받지 못했어요' : `공시 ${ready.left.toLocaleString()}건 ${ready.refreshing ? '읽는 중' : '남음'}`}
                {!ready.refreshing && ', 나중에 다시 읽어요'}
              </span>}
          note={`${ready.since}년부터 KIND에 올라온 주식소각결정을 회사별로 모았어요. 정정 공시는 마지막 내용으로 바꿔 넣어요. 줄어드는 주식은 소각할 보통주 ÷ 그때의 발행주식 총수를 이어서 계산한 값이에요. 소각 결정액은 회사가 적은 금액이라 장부가, 종가, 액면가 등 기준이 회사마다 달라요. 매입 대비 소각은 그래서 금액이 아닌 주식 수로 나눠요. 우선주도 넣고, 액면분할·무상증자·주식배당·인적분할로 달라진 주식 수는 지금 기준에 맞춰요. ${ready.since}년 전에 산 주식이나 합병으로 받은 주식을 없애면 매입 대비 소각이 100%를 넘을 수 있어요. 결정과 실제 소각은 다를 수 있고, 소각이 끝났는지는 확인하지 않아요. 상환우선주 상환, 자회사의 소각, 철회한 결정은 뺐고, 감자로 없앤 주식은 다른 공시라 나오지 않아요.`}
        >
          <div className="table-wrap">
            <table className="tbl clickable cancel-tbl">
              <thead>
                <tr>
                  <th scope="col">회사</th>
                  {COLS.map(([k, label]) => (
                    <th key={k} scope="col" aria-sort={sort === k ? 'descending' : 'none'}>
                      <button type="button" className={`sort-btn ${sort === k ? 'on' : ''}`} onClick={() => setCfg({ v: view, sort: k })}>
                        {label}
                        <span aria-hidden>▼</span>
                      </button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.slice(0, limit).map((c) => {
                  const toggle = () => setOpen((o) => (o === c.code ? null : c.code))
                  return (
                    <Fragment key={c.code}>
                      <tr className={open === c.code ? 'focus' : ''} onClick={toggle}>
                        <th scope="row" className="name-cell">
                          <span>
                            <button type="button" className="row-btn" aria-expanded={open === c.code}>
                              {c.name}
                            </button>
                            <small>
                              {c.code}
                              {c.pending && ', 확인 중'}
                            </small>
                          </span>
                        </th>
                        <td className="em">{!c.events.length ? '–' : c.preferred_only ? '우선주만' : pct2(c.ratio)}</td>
                        <td>{c.cancelled != null && c.events.length ? moneyShort(c.cancelled, 'KRW') : '–'}</td>
                        <td>{c.bought ? moneyShort(c.bought, 'KRW') : '–'}</td>
                        <td>{!c.bought ? '–' : c.pending || (c.events.length && c.share == null && ready.refreshing) ? '확인 중' : c.events.length ? pct(c.share) : <span className="flag-warn">보통주 소각 결정 없음</span>}</td>
                        <td>{c.events[0]?.day ?? '–'}</td>
                      </tr>
                      {open === c.code && (
                        <tr className="rank-detail-row">
                          <td colSpan={COLS.length + 1}>
                            <div className="rank-detail">
                              <div className="rank-links">
                                <button type="button" className="ghost-btn" onClick={() => navigate('/stock', `?s=${c.symbol}`)}>
                                  종목 분석
                                </button>
                              </div>
                              {c.events.length > 0 && <Decisions c={c} />}
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  )
                })}
                {!rows.length && (
                  <tr>
                    <td colSpan={COLS.length + 1} className="muted center">
                      {query ? '검색 결과가 없어요.' : '해당하는 회사가 없어요.'}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          {rows.length > limit && (
            <button type="button" className="more-btn" onClick={() => setLimit((l) => l + PAGE * 2)}>
              더 보기 ({(rows.length - limit).toLocaleString()}곳 남음)
            </button>
          )}
        </Panel>
      )}
    </div>
  )
}

/** The filings behind the sums, newest first. */
export function Decisions({ c }: { c: CancelCompany }) {
  return (
    <table className="tbl ledger">
          <thead>
            <tr>
              <th scope="col">공시일</th>
              <th scope="col">소각 주식</th>
              <th scope="col">발행주식 대비</th>
              <th scope="col">금액</th>
              <th scope="col">취득 방법</th>
              <th scope="col">소각 예정일</th>
              <th scope="col">공시</th>
            </tr>
          </thead>
          <tbody>
            {c.events.map((e) => (
              <tr key={e.id}>
                <td>{e.day}</td>
                <td>
                  {e.shares > 0 && `${e.shares.toLocaleString('ko-KR')}주`}
                  {e.preferred > 0 && <small className="screen-sub">우선주 {e.preferred.toLocaleString('ko-KR')}주</small>}
                </td>
                <td>{e.shares > 0 ? pct2(e.ratio) : '–'}</td>
                <td>
                  {e.amount != null ? moneyShort(e.amount, 'KRW') : '–'}
                  {e.amount != null && e.shares > 0 && e.preferred > 0 && <small className="screen-sub">우선주 포함</small>}
                </td>
                <td>{e.method}</td>
                <td>{e.planned ?? '미정'}</td>
                <td>
                  <a href={`https://kind.krx.co.kr/common/disclsviewer.do?method=search&acptno=${e.id}`} target="_blank" rel="noreferrer">
                    {e.corrected ? `${e.corrected} 정정` : '원문'}
                  </a>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
  )
}
