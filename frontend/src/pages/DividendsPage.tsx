import { useEffect, useMemo, useState } from 'react'
import { fetchDividends, type DividendPayment, type StockDividends } from '../api'
import { dividendCalendarOption, dpsOption, yieldHistoryOption } from '../charts'
import EChart from '../components/EChart'
import { fmtLocal } from '../components/Dividends'
import { Panel } from '../components/Panel'
import StockPicker, { usePicked } from '../components/StockPicker'
import { moneyKo, pct, pct2, type Currency } from '../format'
import type { ChartTheme } from '../theme'

const DEFAULTS = ['KO', '005930.KS', 'SCHD', 'AAPL']
const PAGE = 40

export default function DividendsPage({ active, t }: { active: boolean; t: ChartTheme }) {
  const { symbols, add, remove, max, added } = usePicked('backtest.lookup.dividends', DEFAULTS, active)
  const [names, setNames] = useState<Record<string, string>>({})
  const [data, setData] = useState<Record<string, StockDividends>>({})
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [sel, setSel] = useState('')
  const [amount, setAmount] = useState('10000000')
  const [skipFlagged, setSkipFlagged] = useState(true)
  useEffect(() => {
    if (added) setSel(added)
  }, [added])

  const key = symbols.join(',')
  useEffect(() => {
    if (!active || !key) return
    const missing = key.split(',').filter((s) => !data[s])
    if (!missing.length) return
    const ctl = new AbortController()
    setLoading(true)
    setError(null)
    fetchDividends(missing, ctl.signal)
      .then((items) => setData((d) => ({ ...d, ...items })))
      .catch((e) => {
        if ((e as Error).name !== 'AbortError') setError((e as Error).message || '불러오지 못했어요.')
      })
      .finally(() => setLoading(false))
    return () => ctl.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, active])

  const rows = symbols.map((s) => data[s]).filter(Boolean) as StockDividends[]
  const name = (s: string) => data[s]?.name ?? names[s] ?? s.replace(/\.(KS|KQ)$/, '')
  const cur = rows.find((x) => x.symbol === sel && x.profile) ?? rows.find((x) => x.profile?.pays_dividends)
  const flagged = rows.reduce((a, x) => a + recentPayments(x).filter((h) => h.flag).length, 0)
  const invest = Number(amount.replace(/,/g, '')) || 0

  return (
    <div className="page">
      <header className="page-head">
        <h1>배당 조회</h1>
      </header>

      <StockPicker
        symbols={symbols}
        names={Object.fromEntries(symbols.map((s) => [s, name(s)]))}
        max={max}
        onAdd={(s, n) => {
          setNames((x) => ({ ...x, [s]: n }))
          add(s)
          setSel(s)
        }}
        onRemove={remove}
        backtestName="배당 조회 종목"
      />

      {error && <p className="run-error">{error}</p>}
      {!symbols.length ? (
        <div className="panel empty-panel">종목을 추가하세요</div>
      ) : (
        <Panel
          title="비교"
          aside={
            <span className="rank-tools">
              {flagged > 0 && (
                <label className="check" title="평소의 1.5배 이상인 지급(특별배당·데이터 오류 의심)">
                  <input type="checkbox" checked={skipFlagged} onChange={(e) => setSkipFlagged(e.target.checked)} />
                  특별배당 {flagged}건 제외
                </label>
              )}
              <label className="calc">
                투자금
                <input
                  inputMode="numeric"
                  value={Number(amount || 0).toLocaleString('ko-KR')}
                  onChange={(e) => setAmount(e.target.value.replace(/[^0-9]/g, ''))}
                  aria-label="투자금"
                />
                원
              </label>
            </span>
          }
          note="최근 12개월 주당 배당 ÷ 현재 주가로 배당수익률을 계산해요(분할·병합 반영, 현재 주식 기준). 예상 연 배당은 투자금 × 배당수익률(세전)이에요. 특별배당은 평소보다 1.5배 이상 큰 지급이고, 오른 뒤 유지되거나 해마다 같은 때 나오는 큰 배당은 들어가지 않아요. 제외하면 정기 배당과 함께 준 것은 평소 금액으로 바꾸고, 따로 준 것은 빼요. 아래 캘린더에도 똑같이 적용돼요. 5년 평균과 성장률에는 특별배당이 들어 있어요."
        >
          <div className="table-wrap">
            <table className="tbl div-stock-tbl clickable">
              <thead>
                <tr>
                  <th scope="col">종목</th>
                  <th scope="col">현재가</th>
                  <th scope="col">지급 주기</th>
                  <th scope="col">주당 배당 (12개월)</th>
                  <th scope="col">배당수익률</th>
                  <th scope="col">5년 평균</th>
                  <th scope="col">배당 성장 5년</th>
                  <th scope="col">10년</th>
                  <th scope="col">연속 증가</th>
                  <th scope="col">최근 지급</th>
                  <th scope="col">예상 연 배당</th>
                </tr>
              </thead>
              <tbody>
                {symbols.map((s) => {
                  const x = data[s]
                  if (!x)
                    return (
                      <tr key={s}>
                        <th scope="row">{name(s)}</th>
                        <td colSpan={10} className="muted center">
                          {loading ? '불러오는 중…' : '–'}
                        </td>
                      </tr>
                    )
                  const p = x.profile
                  const c = (x.currency ?? 'USD') as Currency
                  const dps = recentPayments(x).reduce((a, h) => a + (skipFlagged ? h.regular : h.dps_adj), 0)
                  const dy = x.last_close ? dps / x.last_close : null
                  return (
                    <tr
                      key={s}
                      className={cur?.symbol === s ? 'focus' : ''}
                      onClick={() => p?.pays_dividends && setSel(s)}
                      tabIndex={p?.pays_dividends ? 0 : -1}
                      onKeyDown={(e) => e.key === 'Enter' && p?.pays_dividends && setSel(s)}
                    >
                      <th scope="row" className="name-cell">
                        <span>
                          {x.name}
                          <small>{s.replace(/\.(KS|KQ)$/, '')}</small>
                        </span>
                      </th>
                      <td>{x.last_close != null ? fmtLocal(x.last_close, c, true) : '–'}</td>
                      {x.error || !p ? (
                        <td colSpan={9} className="muted center">
                          {x.error ?? '데이터 없음'}
                        </td>
                      ) : !p.pays_dividends ? (
                        <td colSpan={9} className="muted center">
                          배당 없음
                        </td>
                      ) : (
                        <>
                          <td>
                            <span className="freq">{p.frequency}</span>
                          </td>
                          <td>{fmtLocal(dps, c, true)}</td>
                          <td className="em">
                            {pct2(dy)}
                            {!skipFlagged && recentFlagged(x) && (
                              <small className="flag-warn" title="최근 12개월에 평소보다 큰 지급(특별배당 또는 데이터 오류)이 있어 수익률이 부풀려졌을 수 있어요.">
                                {' '}
                                ⚠
                              </small>
                            )}
                          </td>
                          <td>{pct2(p.avg_yield_5y)}</td>
                          <td className={p.growth_5y != null && p.growth_5y < 0 ? 'flag-warn' : ''}>{pct(p.growth_5y, true)}</td>
                          <td className={p.growth_10y != null && p.growth_10y < 0 ? 'flag-warn' : ''}>{pct(p.growth_10y, true)}</td>
                          <td>
                            {p.increase_streak > 0 ? `${p.increase_streak}년` : '–'}
                            {p.cuts_10y > 0 && <small className="cut"> 삭감 {p.cuts_10y}회/10년</small>}
                          </td>
                          <td>{x.history?.[0]?.date ?? '–'}</td>
                          <td className="em">{dy != null ? moneyKo(invest * dy, 'KRW') : '–'}</td>
                        </>
                      )}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </Panel>
      )}

      {rows.some((x) => x.profile?.pays_dividends) && <DividendCalendar rows={rows} invest={invest} skipFlagged={skipFlagged} t={t} />}

      {cur?.profile && <StockDetail x={cur} t={t} />}
    </div>
  )
}

function StockDetail({ x, t }: { x: StockDividends; t: ChartTheme }) {
  const p = x.profile!
  const c = (x.currency ?? 'USD') as Currency
  const color = t.series[0]
  const dps = useMemo(() => dpsOption(p, c, color, t), [p, c, color, t])
  const yld = useMemo(() => yieldHistoryOption(p, color, t), [p, color, t])
  const [limit, setLimit] = useState(PAGE)
  const hist = x.history ?? []
  const hasSplit = hist.some((h) => Math.abs(h.dps - h.dps_adj) > 1e-9)

  return (
    <Panel
      title={`${x.name} 배당 상세`}
      aside={<span className="panel-aside">{x.data_start?.slice(0, 4)}년부터</span>}
      note="주당 배당은 분할·병합을 반영한 현재 주식 기준이에요. 지급 이력의 주당 배당금은 당시 기준(이후 분할 되돌림)이고 날짜는 배당락일이에요. 연도별 배당수익률은 연간 배당 ÷ 연말 주가예요."
    >
      <div className="sub-chart-grid first">
        <div className="sub-chart">
          <div className="sub-chart-head">
            <h4>연도별 주당 배당금</h4>
            <span className="muted">{c === 'KRW' ? '원' : '달러'}</span>
          </div>
          <EChart option={dps} height={240} ariaLabel={`${x.name} 연도별 주당 배당금`} />
        </div>
        <div className="sub-chart">
          <div className="sub-chart-head">
            <h4>연도별 배당수익률</h4>
            {p.avg_yield_5y != null && (
              <span className="muted">
                <span className="line-key dashed" aria-hidden />
                5년 평균 {pct2(p.avg_yield_5y)}
              </span>
            )}
          </div>
          <EChart option={yld} height={240} ariaLabel={`${x.name} 연도별 배당수익률`} />
        </div>
      </div>

      <div className="sub-chart">
        <div className="sub-chart-head">
          <h4>지급 이력</h4>
          <span className="muted">
            {hist.length.toLocaleString()}회
          </span>
        </div>
        <div className="table-wrap">
          <table className="tbl ledger">
            <thead>
              <tr>
                <th scope="col">배당락일</th>
                <th scope="col">주당 배당금</th>
                {hasSplit && <th scope="col">현재 주식 기준</th>}
                <th scope="col">직전 주가 대비</th>
              </tr>
            </thead>
            <tbody>
              {hist.slice(0, limit).map((h) => (
                <tr key={h.date}>
                  <td>{h.date}</td>
                  <td className="em">
                    {h.flag && <FlagBadge h={h} />}
                    {fmtLocal(h.dps, c, true)}
                  </td>
                  {hasSplit && <td>{fmtLocal(h.dps_adj, c, true)}</td>}
                  <td>{pct2(h.yield)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {hist.length > limit && (
          <button type="button" className="more-btn" onClick={() => setLimit((l) => l + PAGE * 2)}>
            더 보기 ({(hist.length - limit).toLocaleString()}회 남음)
          </button>
        )}
      </div>
    </Panel>
  )
}

/** Expected dividend income per month if the amount is split equally across the stocks. */
function DividendCalendar({ rows, invest, skipFlagged, t }: { rows: StockDividends[]; invest: number; skipFlagged: boolean; t: ChartTheme }) {
  const { series, total, paying, months } = useMemo(() => {
    const valid = rows.filter((x) => x.profile && x.last_close && x.last_date)
    const each = valid.length ? invest / valid.length : 0
    const list = valid.map((x) => {
      const values = Array(12).fill(0) as number[]
      for (const h of recentPayments(x)) {
        values[new Date(h.date).getMonth()] += (each * (skipFlagged ? h.regular : h.dps_adj)) / x.last_close!
      }
      return { name: x.name, values }
    })
    const shown = list.filter((s) => s.values.some((v) => v > 0))
    // keep the categorical palette to 8 hues: fold the rest into "기타"
    const series = shown.length > 8
      ? [...shown.slice(0, 7), { name: '기타', values: shown.slice(7).reduce((acc, s) => acc.map((v, i) => v + s.values[i]), Array(12).fill(0) as number[]) }]
      : shown
    const months = Array.from({ length: 12 }, (_, i) => series.reduce((a, s) => a + s.values[i], 0))
    return { series, total: months.reduce((a, v) => a + v, 0), paying: months.filter((v) => v > 0).length, months }
  }, [rows, invest, skipFlagged])
  const option = useMemo(() => dividendCalendarOption(series, t), [series, t])
  const best = months.indexOf(Math.max(...months))

  return (
    <Panel
      title="월별 배당 캘린더"
      aside={<span className="panel-aside">{moneyKo(invest, 'KRW')} 균등 투자</span>}
      note="최근 12개월 실제 지급 기록(배당락일이 속한 달)을 현재 주가로 환산한 세전 예상치예요. 실제 입금은 보통 배당락 후 2주~2달 뒤이고, 미국 주식은 환율 영향을 받습니다."
    >
      <div className="cal-summary">
        <div>
          <span>연 예상 배당</span>
          <strong>{moneyKo(total, 'KRW')}</strong>
        </div>
        <div>
          <span>월평균</span>
          <strong>{moneyKo(total / 12, 'KRW')}</strong>
        </div>
        <div>
          <span>배당 나오는 달</span>
          <strong>{paying}개월</strong>
        </div>
        <div>
          <span>가장 많은 달</span>
          <strong>{total > 0 ? `${best + 1}월 · ${moneyKo(months[best], 'KRW')}` : '–'}</strong>
        </div>
      </div>
      <EChart option={option} height={260} ariaLabel="월별 예상 배당" />
    </Panel>
  )
}

/** Payments in the 12 months up to the stock's last data day (newest first). */
function recentPayments(x: StockDividends) {
  if (!x.last_date || !x.history) return []
  const cutoff = new Date(x.last_date)
  cutoff.setFullYear(cutoff.getFullYear() - 1)
  const out = []
  for (const h of x.history) {
    if (new Date(h.date) <= cutoff) break
    out.push(h)
  }
  return out
}

const recentFlagged = (x: StockDividends) => recentPayments(x).some((h) => h.flag)

function FlagBadge({ h }: { h: DividendPayment }) {
  const outlier = h.flag === 'outlier'
  return (
    <span
      className={`flag-badge ${outlier ? 'outlier' : ''}`}
      title={`평소 지급액(주변 지급의 중앙값)의 ${h.ratio?.toFixed(1)}배. ${
        outlier ? '특별배당이거나 데이터 오류일 수 있어요. 공시로 확인해 보세요.' : '특별배당으로 보여요.'
      }`}
    >
      {outlier ? '이상치?' : '특별'} ×{h.ratio?.toFixed(1)}
    </span>
  )
}
