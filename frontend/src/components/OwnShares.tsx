import { Fragment, useEffect, useMemo, useState } from 'react'
import { fetchKrTreasury, type CancelCompany, type KrTreasury, type OwnShares } from '../api'
import { moneyShort, pct2 } from '../format'
import { navigate } from '../router'
import { Decisions } from '../pages/CancelPage'
import { Panel } from './Panel'

export type HeldKey = 'ratio' | 'decided' | 'undecided' | 'value'
export const HELD_COLS: [HeldKey, string][] = [
  ['ratio', '보유 자사주'],
  ['decided', '소각 결정'],
  ['undecided', '결정 없음'],
  ['value', '결정 없는 물량의 시가'],
]
const PAGE = 50
const FULL = 0.3 // right end of the bars
const wide = (v: number) => `${Math.min(100, (v / FULL) * 100)}%`

/** What the company holds of itself, the part it has decided to cancel first. Same scale in every row. */
function Bar({ c }: { c: OwnShares }) {
  if (c.ratio == null) return <span className="own-bar" />
  const decided = Math.min(c.decided ?? 0, c.ratio)
  return (
    <span className={`own-bar ${c.checking ? 'unsure' : ''}`} aria-hidden>
      <i className="decided" style={{ width: wide(decided) }} />
      <i style={{ width: `${Math.min(100 - parseFloat(wide(decided)), ((c.ratio - decided) / FULL) * 100)}%` }} />
      {c.ratio > FULL && <b>›</b>}
    </span>
  )
}

export function heldText(c: Pick<OwnShares, 'ratio' | 'under'>): string {
  return c.ratio != null ? pct2(c.ratio) : `${pct2(c.under)} 이하`
}

export function HeldPanel({
  active,
  query,
  sort,
  onSort,
  filings,
}: {
  active: boolean
  query: string
  sort: HeldKey
  onSort: (k: HeldKey) => void
  filings: CancelCompany[]
}) {
  const [data, setData] = useState<KrTreasury | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [limit, setLimit] = useState(PAGE)
  const [open, setOpen] = useState<string | null>(null)
  useEffect(() => {
    if (!active) return
    const ctl = new AbortController()
    let timer: number | undefined
    const tick = () =>
      fetchKrTreasury(ctl.signal)
        .then((r) => {
          setData(r)
          setError(null)
          if (r.status === 'loading') timer = window.setTimeout(tick, r.error ? 15_000 : 3000)
          else if (r.refreshing) timer = window.setTimeout(tick, 30_000)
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
      .filter((c) => !q || c.name.toLowerCase().includes(q) || c.code.toLowerCase().includes(q))
      .sort((a, b) => {
        const [x, y] = [a[sort], b[sort]]
        if (x == null || y == null) return Number(x == null) - Number(y == null) || (b.ratio ?? b.under ?? 0) - (a.ratio ?? a.under ?? 0)
        return y - x || (b.ratio ?? 0) - (a.ratio ?? 0)
      })
  }, [ready, query, sort])

  if (error && !ready) return <p className="run-error">{error}</p>
  if (!ready)
    return (
      <p className="muted center">
        {data?.status === 'loading' && data.error
          ? '자사주 자료를 받지 못했어요. 잠시 뒤 다시 받아요.'
          : `자사주 자료를 모으는 중…${data?.status === 'loading' && data.total ? ` ${data.done} / ${data.total}` : ''}`}
      </p>
    )
  const read = new Date(ready.read_at * 1000).toLocaleDateString('ko-KR', { month: 'long', day: 'numeric' })
  return (
    <Panel
      title={`${rows.length.toLocaleString()}곳`}
      aside={<span className="panel-aside">보유 없음 {ready.none.toLocaleString()}곳</span>}
      note={`보유 자사주는 회사가 가진 자기 보통주 ÷ 발행한 보통주예요(WiseReport, ${read} 이후에 받은 값). 소각 결정은 이미 가진 주식을 없애기로 공시했지만 아직 발행주식 수에서 빠지지 않은 물량이에요. 앞으로 사서 없앨 주식은 넣지 않아요. 결정 없음은 나머지예요. 소각 공시를 찾지 못했다는 뜻이고, 법을 어겼다는 뜻이 아니에요. 2026년 3월 6일 시행된 개정 상법은 자사주를 원칙적으로 소각하게 해요. 그 전에 직접 취득한 주식은 시행 6개월 뒤부터 1년 안에 소각해야 해요. 소각하면 외국인 지분 제한을 어기게 되는 회사는 그만큼을 시행 3년 안에 처분해야 해요. 신탁 취득분과 주주총회 승인 같은 예외가 있고, 회사마다 어떻게 적용되는지는 확인하지 않아요. 5% 이상 주주가 많아 자사주가 표에 나오지 않는 회사는 상한만 적어요. 소각이 막 반영됐거나, 예정일이 한 달 넘게 지났는데 주식 수가 그대로거나, 공시와 수량이 맞지 않으면 확인 중으로 둬요. 우선주는 뺐어요. 막대의 오른쪽 끝은 30%예요.`}
    >
      <div className="table-wrap">
        <table className="tbl clickable cancel-tbl own-tbl">
          <thead>
            <tr>
              <th scope="col">회사</th>
              <th scope="col" className="own-key">
                <i className="decided" /> 소각 결정 <i /> 결정 없음
              </th>
              {HELD_COLS.map(([k, label]) => (
                <th key={k} scope="col" aria-sort={sort === k ? 'descending' : 'none'}>
                  <button type="button" className={`sort-btn ${sort === k ? 'on' : ''}`} onClick={() => onSort(k)}>
                    {label}
                    <span aria-hidden>▼</span>
                  </button>
                </th>
              ))}
              <th scope="col">밸류업 계획의 소각</th>
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, limit).map((c) => {
              const filed = filings.find((x) => x.code === c.code)
              return (
                <Fragment key={c.code}>
                  <tr className={open === c.code ? 'focus' : ''} onClick={() => setOpen((o) => (o === c.code ? null : c.code))}>
                    <th scope="row" className="name-cell">
                      <span>
                        <button type="button" className="row-btn" aria-expanded={open === c.code}>
                          {c.name}
                        </button>
                        <small>{c.code}</small>
                      </span>
                    </th>
                    <td>
                      <Bar c={c} />
                    </td>
                    <td>
                      {heldText(c)}
                      {c.shares != null && <small className="screen-sub">{c.shares.toLocaleString('ko-KR')}주</small>}
                    </td>
                    <td>
                      {c.checking ? <span className="muted">확인 중</span> : c.decided ? pct2(c.decided) : '–'}
                      {!!c.decided && <small className="screen-sub">예정 {c.planned ?? '미정'}</small>}
                    </td>
                    <td className="em">{c.undecided != null ? pct2(c.undecided) : c.checking ? <span className="muted">확인 중</span> : '–'}</td>
                    <td>{c.value ? moneyShort(c.value, 'KRW') : '–'}</td>
                    <td>{c.promise ? '있음' : c.promise_known ? '–' : <span className="muted">확인 중</span>}</td>
                  </tr>
                  {open === c.code && (
                    <tr className="rank-detail-row">
                      <td colSpan={HELD_COLS.length + 3}>
                        <div className="rank-detail">
                          <div className="rank-links">
                            <button type="button" className="ghost-btn" onClick={() => navigate('/stock', `?s=${c.symbol}`)}>
                              종목 분석
                            </button>
                          </div>
                          {c.promise && <p className="own-promise">밸류업 계획: {c.promise}</p>}
                          {c.shares != null && c.ratio != null && (
                            <p className="muted">
                              시가총액 {moneyShort(c.market_cap, 'KRW')}, 자사주를 빼면 {moneyShort(c.market_cap * (1 - c.ratio), 'KRW')}
                            </p>
                          )}
                          {filed && filed.events.length > 0 && <Decisions c={filed} />}
                        </div>
                      </td>
                    </tr>
                  )}
                </Fragment>
              )
            })}
            {!rows.length && (
              <tr>
                <td colSpan={HELD_COLS.length + 3} className="muted center">
                  {query ? '검색 결과가 없어요. 보유한 자사주가 없는 회사는 나오지 않아요.' : '해당하는 회사가 없어요.'}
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
  )
}
