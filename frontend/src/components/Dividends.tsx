import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { fetchFundamentals, type BacktestResult, type Fundamentals, type SeriesResult } from '../api'
import { dividendOption, dpsOption, payoutOption, seriesColor, sharesOption } from '../charts'
import { money, moneyKo, moneyShort, pct, pct2, type Currency } from '../format'
import type { ChartTheme } from '../theme'
import EChart from './EChart'
import { Panel, pfVar, Seg } from './Panel'
import { navigate } from '../router'

type Props = { r: BacktestResult; t: ChartTheme; ccy: Currency }

const MONTHS = Array.from({ length: 12 }, (_, i) => i + 1)

export default function DividendTab({ r, t, ccy }: Props) {
  const port = r.series.find((s) => s.kind === 'portfolio')!
  const st = port.dividend_stats
  const anyPayer = r.assets.some((a) => a.dividend_profile?.pays_dividends)
  if (!st) return null

  return (
    <>
      {st.total > 0 || st.forward_annual > 0 ? (
        <>
          <IncomeKpis r={r} st={port} ccy={ccy} t={t} />
          <AnnualPanel r={r} port={port} ccy={ccy} t={t} />
          <CalendarPanel port={port} ccy={ccy} t={t} />
        </>
      ) : (
        <div className="panel empty-panel">이 기간에 받은 배당금이 없어요.</div>
      )}
      {anyPayer && <StockDividendPanel r={r} port={port} ccy={ccy} t={t} />}
      {(port.dividend_ledger?.length ?? 0) > 0 && <DividendLedger r={r} port={port} ccy={ccy} t={t} />}
    </>
  )
}

// --------------------------------------------------------------------------- //
// Income KPIs

function IncomeKpis({ r, st: port, ccy, t }: { r: BacktestResult; st: SeriesResult; ccy: Currency; t: ChartTheme }) {
  const st = port.dividend_stats!
  const reinvest = r.meta.dividends === 'reinvest'
  const final = port.metrics.final_value
  const effect = reinvest ? final - st.alt_final_value : st.alt_final_value - final
  const cells: [string, ReactNode, ReactNode][] = [
    ['누적 배당금', moneyKo(st.total, ccy), <>투자원금의 {pct(st.payback)}</>],
    ['최근 12개월 배당', moneyKo(st.ttm, ccy), <>월평균 {moneyKo(st.ttm_monthly_avg, ccy)}</>],
    [
      '예상 연 배당',
      moneyKo(st.forward_annual, ccy),
      <>월 {moneyKo(st.forward_annual / 12, ccy)}</>,
    ],
    ['현재 배당수익률', pct2(st.forward_yield), <>평가금액 대비</>],
    ['원금 대비 배당률', pct2(st.yoc_ttm), <>최근 12개월</>],
    reinvest
      ? ['배당 재투자 효과', <span className={effect >= 0 ? 'up' : 'down'}>{signedKo(effect, ccy)}</span>, <>현금 보유 시 {moneyKo(st.alt_final_value, ccy)}</>]
      : ['재투자했다면', <span className={effect >= 0 ? 'up' : 'down'}>{signedKo(effect, ccy)}</span>, <>최종 {moneyKo(st.alt_final_value, ccy)}</>],
  ]
  return (
    <section className="div-kpis" style={pfVar(seriesColor(port, t))} aria-label="배당 요약">
      {cells.map(([label, value, sub]) => (
        <div key={label} className="div-kpi">
          <span className="div-kpi-label">{label}</span>
          <span className="div-kpi-value mono">{value}</span>
          <span className="div-kpi-sub">{sub}</span>
        </div>
      ))}
    </section>
  )
}

function signedKo(v: number, ccy: Currency) {
  return (v >= 0 ? '+' : '-') + moneyKo(Math.abs(v), ccy)
}

// --------------------------------------------------------------------------- //
// Annual received + yield on cost

function AnnualPanel({ r, port, ccy, t }: { r: BacktestResult; port: SeriesResult; ccy: Currency; t: ChartTheme }) {
  const opt = useMemo(() => dividendOption(r, t), [r, t])
  const st = port.dividend_stats!
  const years = Object.keys(port.dividends_by_year).sort()
  const growth = annualGrowth(port.dividends_by_year)
  const [view, setView] = useState<'chart' | 'table'>('chart')
  return (
    <Panel
      title="연도별 배당 수령액"
      aside={
        <span className="rank-tools">
          {growth != null && <span className="panel-aside">연평균 <b className="mono">{pct(growth)}</b></span>}
          <Seg
            label="보기"
            value={view}
            onChange={setView}
            options={[
              ['chart', '차트'],
              ['table', '표'],
            ]}
          />
        </span>
      }
      note={`배당락일 기준 보유 수량 × 주당 배당금(${ccy === 'KRW' ? '원화' : '달러'} 환산). ${
        r.meta.dividends === 'reinvest' ? '받은 즉시 같은 종목에 재투자했어요.' : '재투자하지 않고 현금으로 보유했어요.'
      } 원금 대비 배당률은 그해 배당 ÷ 그해 말까지 투입한 원금이에요.`}
    >
      {view === 'chart' ? (
        <EChart option={opt} height={260} ariaLabel="연도별 배당금 차트" />
      ) : (
        <div className="table-wrap">
          <table className="tbl">
            <thead>
              <tr>
                <th scope="col">연도</th>
                <th scope="col">받은 배당</th>
                <th scope="col">원금 대비</th>
              </tr>
            </thead>
            <tbody>
              {[...years].reverse().map((y) => (
                <tr key={y}>
                  <th scope="row">{y}</th>
                  <td>{money(port.dividends_by_year[y], ccy)}</td>
                  <td>{pct2(st.yoc_by_year[y])}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  )
}

/** CAGR of annual dividends received between the first and last full years. */
function annualGrowth(byYear: Record<string, number>): number | null {
  const ys = Object.keys(byYear).sort()
  if (ys.length < 4) return null
  const a = ys[1] // first year is often partial
  const b = ys[ys.length - 2] // last year is often partial
  const n = Number(b) - Number(a)
  if (n < 2 || !(byYear[a] > 0) || !(byYear[b] > 0)) return null
  return (byYear[b] / byYear[a]) ** (1 / n) - 1
}

// --------------------------------------------------------------------------- //
// Monthly calendar

function CalendarPanel({ port, ccy, t }: { port: SeriesResult; ccy: Currency; t: ChartTheme }) {
  const st = port.dividend_stats!
  const grid = new Map<string, number[]>()
  for (const [ym, v] of Object.entries(st.monthly)) {
    const [y, m] = ym.split('-')
    if (!grid.has(y)) grid.set(y, Array(12).fill(0))
    grid.get(y)![Number(m) - 1] += v
  }
  const years = [...grid.keys()].sort().reverse()
  const max = Math.max(...[...grid.values()].flat(), 1)
  // how often each month paid, across the years shown
  const payMonths = MONTHS.map((m) => years.filter((y) => grid.get(y)![m - 1] > 0).length)
  const color = seriesColor(port, t)
  const cell = (v: number) =>
    v > 0 ? { background: `color-mix(in oklab, ${color} ${Math.round(12 + (v / max) * 60)}%, transparent)` } : undefined

  return (
    <Panel
      title="월별 배당 캘린더"
      note="배당락일이 속한 달 기준이에요. 색이 진할수록 많이 받은 달이에요. 실제 입금은 보통 몇 주 뒤예요."
    >
      <div className="table-wrap monthly-wrap">
        <table className="tbl heat div-heat monthly" role="table" aria-label="월별 배당 캘린더">
          <thead role="rowgroup">
            <tr role="row">
              <th role="columnheader" scope="col">연도</th>
              {MONTHS.map((m) => (
                <th role="columnheader" scope="col" key={m}>
                  {m}월
                </th>
              ))}
              <th role="columnheader" scope="col">합계</th>
            </tr>
          </thead>
          <tbody role="rowgroup">
            {years.map((y) => {
              const row = grid.get(y)!
              return (
                <tr role="row" key={y}>
                  <th role="rowheader" scope="row">{y}</th>
                  {row.map((v, i) => (
                    <td role="cell" key={i} style={cell(v)} title={v > 0 ? money(v, ccy) : undefined}>
                      <span aria-hidden="true">{i + 1}월</span>
                      {v > 0 ? moneyShort(v, ccy) : ''}
                    </td>
                  ))}
                  <td role="cell" className="em">
                    <span aria-hidden="true">합계</span>{moneyShort(row.reduce((a, b) => a + b, 0), ccy)}
                  </td>
                </tr>
              )
            })}
          </tbody>
          <tfoot role="rowgroup">
            <tr role="row">
              <th role="rowheader" scope="row">지급 횟수</th>
              {payMonths.map((n, i) => (
                <td role="cell" key={i}>
                  <span aria-hidden="true">{i + 1}월</span>{n ? `${n}회` : ''}
                </td>
              ))}
              <td role="cell" className="em" />
            </tr>
          </tfoot>
        </table>
      </div>
    </Panel>
  )
}

// --------------------------------------------------------------------------- //
// Per-stock dividend profile

export function fmtLocal(v: number, c: Currency, perShare = false) {
  if (c === 'KRW') return `${(perShare ? +v.toFixed(2) : Math.round(v)).toLocaleString('ko-KR')}원`
  return '$' + v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: perShare ? 4 : 2 })
}

function StockDividendPanel({ r, port, ccy, t }: { r: BacktestResult; port: SeriesResult; ccy: Currency; t: ChartTheme }) {
  const st = port.dividend_stats!
  const bySym = Object.fromEntries(st.by_symbol.map((x) => [x.symbol, x]))
  const payers = r.assets.filter((a) => a.dividend_profile?.pays_dividends)
  const [sel, setSel] = useState(payers[0]?.symbol ?? '')
  const asset = payers.find((a) => a.symbol === sel) ?? payers[0]
  const color = seriesColor(port, t)
  const opt = useMemo(
    () => (asset ? dpsOption(asset.dividend_profile, asset.currency, color, t) : null),
    [asset, color, t],
  )

  return (
    <Panel
      title="종목별 배당"
      aside={
        <button
          type="button"
          className="ghost-btn sm"
          onClick={() => navigate('/buyback', `?s=${r.assets.map((a) => a.symbol).join(',')}`)}
        >
          주주환원
        </button>
      }
      note={
        <>
          주당 배당금·수익률·성장률은 그 종목의 전체 배당 이력(백테스트 종료일까지)으로 계산하며, 분할·병합을 반영한 현재
          주식 기준이에요. 배당수익률은 최근 12개월 주당 배당 ÷ 종료일 주가예요. 연속 증가는 데이터가 있는 범위 안에서만
          셉니다. 특별배당이 있던 해는 성장률이 튈 수 있어요.
        </>
      }
    >
      <div className="table-wrap">
        <table className="tbl div-stock-tbl">
          <thead>
            <tr>
              <th scope="col">종목</th>
              <th scope="col">지급 주기</th>
              <th scope="col">주당 배당</th>
              <th scope="col">배당수익률</th>
              <th scope="col">성장 5년</th>
              <th scope="col">10년</th>
              <th scope="col">연속 증가</th>
              <th scope="col">받은 배당</th>
              <th scope="col">예상 연 배당</th>
            </tr>
          </thead>
          <tbody>
            {r.assets.map((a) => {
              const p = a.dividend_profile
              const b = bySym[a.symbol]
              const cheap = p.current_yield != null && p.avg_yield_5y != null && p.current_yield > p.avg_yield_5y * 1.2
              return (
                <tr key={a.symbol} className={a.symbol === asset?.symbol ? 'focus' : ''}>
                  <th scope="row" className="name-cell">
                    <span>
                      {a.name}
                      <small>{a.symbol.replace(/\.(KS|KQ)$/, '')}</small>
                    </span>
                  </th>
                  {p.pays_dividends ? (
                    <>
                      <td>
                        <span className="freq">{p.frequency}</span>
                      </td>
                      <td>{fmtLocal(p.ttm_dps, a.currency, true)}</td>
                      <td className="em">
                        {pct2(p.current_yield)}
                        {cheap && (
                          <span className="hint-badge" title="현재 수익률이 5년 평균보다 20% 이상 높아요(주가가 상대적으로 낮거나 배당이 늘었어요)">
                            ↑평균
                          </span>
                        )}
                      </td>
                      <td className={p.growth_5y != null && p.growth_5y < 0 ? 'flag-warn' : ''}>{pct(p.growth_5y, true)}</td>
                      <td className={p.growth_10y != null && p.growth_10y < 0 ? 'flag-warn' : ''}>{pct(p.growth_10y, true)}</td>
                      <td>
                        {p.increase_streak > 0 ? `${p.increase_streak}년` : '–'}
                        {p.cuts_10y > 0 && <small className="cut"> 삭감 {p.cuts_10y}회/10년</small>}
                      </td>
                    </>
                  ) : (
                    <td colSpan={6} className="muted center">
                      배당 없음
                    </td>
                  )}
                  <td>
                    {moneyKo(b?.received ?? 0, ccy)}
                    <small className="share"> {pct(b?.share ?? 0)}</small>
                  </td>
                  <td>{b && b.forward_annual > 0 ? moneyKo(b.forward_annual, ccy) : '–'}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      {asset && opt && (
        <div className="sub-chart">
          <div className="sub-chart-head">
            <h4>연도별 주당 배당금</h4>
            {payers.length > 1 && (
              <select className="select-sm" value={asset.symbol} aria-label="종목 선택" onChange={(e) => setSel(e.target.value)}>
                {payers.map((a) => (
                  <option key={a.symbol} value={a.symbol}>
                    {a.name}
                  </option>
                ))}
              </select>
            )}
            <span className="muted">{asset.currency === 'KRW' ? '원' : '달러'}</span>
          </div>
          <EChart option={opt} height={240} ariaLabel={`${asset.name} 연도별 주당 배당금`} />
        </div>
      )}
    </Panel>
  )
}

export const tone = (v: number | null) => (v == null ? '' : v >= 0 ? 'up' : 'down')

// --------------------------------------------------------------------------- //
// Shareholder return: dividends + buybacks (company level)

export function ShareholderReturnPanel({
  symbols,
  names: given,
  t,
  onNames,
}: {
  symbols: string[]
  names: Record<string, string>
  t: ChartTheme
  onNames?: (names: Record<string, string>) => void
}) {
  const [data, setData] = useState<Record<string, Fundamentals> | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [sel, setSel] = useState('')

  useEffect(() => {
    const ctl = new AbortController()
    setData(null)
    setError(null)
    fetchFundamentals(symbols, ctl.signal)
      .then((d) => {
        setData(d)
        onNames?.(Object.fromEntries(Object.values(d).map((f) => [f.symbol, f.name ?? f.symbol])))
      })
      .catch((e) => {
        if ((e as Error).name !== 'AbortError') setError((e as Error).message || '불러오지 못했어요.')
      })
    return () => ctl.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [symbols])

  const names = (s: string) => data?.[s]?.name ?? given[s] ?? s.replace(/\.(KS|KQ)$/, '')
  const avail = data ? symbols.filter((s) => data[s]?.available) : []
  const cur = data && (data[sel]?.available ? data[sel] : data[avail[0]])
  const payoutOpt = useMemo(() => (cur ? payoutOption(cur, t) : null), [cur, t])
  const sharesOpt = useMemo(
    () => (cur && Object.keys(cur.shares_by_year ?? {}).length > 1 ? sharesOption(cur, t.series[0], t) : null),
    [cur, t],
  )

  return (
    <Panel
      title="비교"
      note={
        <>
          회사 전체 기준이에요(Yahoo Finance 재무제표, 최근 4~5개 회계연도). 수익률은 최근 회계연도 금액 ÷ 현재 시가총액,
          주주환원율은 (현금배당 + 자사주 매입) ÷ 순이익이에요. 자사주를 사도 소각하지 않으면 주식 수가 줄지 않으니
          <b> 발행주식 수 변화</b>를 함께 보세요(연중 중앙값, 분할 반영, 우선주 혼입 등으로 오차가 있을 수 있는 참고값).
          ETF는 해당 없음.
        </>
      }
    >
      {error ? (
        <p className="muted center pad">{error}</p>
      ) : !data ? (
        <p className="muted center pad">불러오는 중…</p>
      ) : (
        <>
          <div className="table-wrap">
            <table className="tbl sr-tbl">
              <thead>
                <tr>
                  <th scope="col">종목</th>
                  <th scope="col">시가총액</th>
                  <th scope="col">배당 수익률</th>
                  <th scope="col">자사주 매입 수익률</th>
                  <th scope="col">주주환원 수익률</th>
                  <th scope="col">주주환원율</th>
                  <th scope="col">배당성향</th>
                  <th scope="col">자사주 비중</th>
                  <th scope="col">주식 수 1년</th>
                  <th scope="col">연평균 3년</th>
                </tr>
              </thead>
              <tbody>
                {symbols.map((s) => {
                  const f = data[s]
                  const ccy = (f?.currency === 'KRW' ? 'KRW' : 'USD') as Currency
                  return (
                    <tr key={s} className={cur && cur.symbol === s ? 'focus' : ''}>
                      <th scope="row" className="name-cell">
                        <span>
                          {names(s)}
                          <small>
                            {s.replace(/\.(KS|KQ)$/, '')}
                            {f?.latest_year ? ` · FY${f.latest_year}` : ''}
                          </small>
                        </span>
                      </th>
                      {f?.available ? (
                        <>
                          <td>{f.market_cap ? moneyShort(f.market_cap, ccy) : '–'}</td>
                          <td>{pct2(f.dividend_yield_cf)}</td>
                          <td className="em">{pct2(f.buyback_yield)}</td>
                          <td className="em">{pct2(f.shareholder_yield)}</td>
                          <td>{pct(f.total_payout_ratio)}</td>
                          <td>{pct(f.payout_ratio)}</td>
                          <td>{pct(f.buyback_share)}</td>
                          <td>{pct2(f.shares_change_1y, true)}</td>
                          <td>{pct2(f.shares_cagr_3y, true)}</td>
                        </>
                      ) : (
                        <td colSpan={9} className="muted center">
                          {f?.quote_type && f.quote_type !== 'EQUITY' ? 'ETF·펀드는 해당 없음' : '데이터 없음'}
                        </td>
                      )}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>

          {cur && (
            <div className="sub-chart-grid">
              <div className="sub-chart">
                <div className="sub-chart-head">
                  <h4>현금배당 vs 자사주 매입</h4>
                  {avail.length > 1 && (
                    <select className="select-sm" value={cur.symbol} aria-label="종목 선택" onChange={(e) => setSel(e.target.value)}>
                      {avail.map((s) => (
                        <option key={s} value={s}>
                          {names(s)}
                        </option>
                      ))}
                    </select>
                  )}
                  <span className="muted">{cur.currency === 'KRW' ? '원' : '달러'}</span>
                </div>
                {payoutOpt && <EChart option={payoutOpt} height={260} ariaLabel="현금배당과 자사주 매입 차트" />}
              </div>
              {sharesOpt && (
                <div className="sub-chart">
                  <div className="sub-chart-head">
                    <h4>발행주식 수 추이</h4>
                    {cur.shares_cagr_5y != null && (
                      <span className="muted">
                        5년 연평균 <b className="mono">{pct2(cur.shares_cagr_5y, true)}</b>
                      </span>
                    )}
                  </div>
                  <EChart option={sharesOpt} height={260} ariaLabel="발행주식 수 추이 차트" />
                </div>
              )}
            </div>
          )}
        </>
      )}
    </Panel>
  )
}

// --------------------------------------------------------------------------- //
// Ledger

const PAGE = 50

function DividendLedger({ r, port, ccy, t }: { r: BacktestResult; port: SeriesResult; ccy: Currency; t: ChartTheme }) {
  const [sym, setSym] = useState('')
  const [year, setYear] = useState('')
  const [limit, setLimit] = useState(PAGE)
  const all = useMemo(() => port.dividend_ledger ?? [], [port])
  const names = useMemo(() => Object.fromEntries(r.assets.map((a) => [a.symbol, a.name])), [r.assets])
  const symbols = useMemo(() => Array.from(new Set(all.map((x) => x.symbol))), [all])
  const years = useMemo(() => Array.from(new Set(all.map((x) => x.date.slice(0, 4)))), [all])
  const rows = all.filter((x) => (!sym || x.symbol === sym) && (!year || x.date.startsWith(year)))
  const total = rows.reduce((a, x) => a + x.amount, 0)
  const showBase = rows.some((x) => x.currency !== ccy)

  const reset = (fn: () => void) => {
    fn()
    setLimit(PAGE)
  }

  const exportCsv = () => {
    const head = ['지급일(배당락일)', '종목', '코드', '통화', '주당 배당금', '보유 주수', '받은 금액(현지)', `받은 금액(${ccy})`]
    const esc = (s: string) => (/[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s)
    const lines = rows.map((x) =>
      [x.date, esc(names[x.symbol] ?? x.symbol), x.symbol, x.currency, x.dps, x.shares, x.amount_local, x.amount].join(','),
    )
    const blob = new Blob(['﻿' + [head.join(','), ...lines].join('\n')], { type: 'text/csv;charset=utf-8' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = `dividends_${port.name}.csv`
    a.click()
    URL.revokeObjectURL(a.href)
  }

  return (
    <Panel
      title="배당 지급 내역"
      aside={
        <div className="ledger-filters">
          <select className="select-sm" value={sym} aria-label="종목" onChange={(e) => reset(() => setSym(e.target.value))}>
            <option value="">전체 종목</option>
            {symbols.map((s) => (
              <option key={s} value={s}>
                {names[s] ?? s}
              </option>
            ))}
          </select>
          <select className="select-sm" value={year} aria-label="연도" onChange={(e) => reset(() => setYear(e.target.value))}>
            <option value="">전체 기간</option>
            {years.map((y) => (
              <option key={y} value={y}>
                {y}년
              </option>
            ))}
          </select>
          <button type="button" className="ghost-btn sm" onClick={exportCsv} disabled={!rows.length}>
            CSV
          </button>
        </div>
      }
      note={
        <>
          지급일은 배당락일 기준이에요(실제 입금은 보통 몇 주 뒤). 주당 배당금과 보유 주수는 그 당시 기준(이후 분할·병합
          되돌림)이며, 소수점 매수를 가정해요.
          {r.meta.dividends === 'reinvest' && ' 받은 배당은 같은 종목에 재투자되어 이후 보유 주수가 늘어나요.'}
          {showBase && ' 환산 금액은 배당락일 환율 기준이에요.'}
        </>
      }
    >
      <div className="ledger-summary" style={pfVar(seriesColor(port, t))}>
        <span>
          <b className="mono">{rows.length.toLocaleString()}</b>건
        </span>
        <span>
          합계 <b className="mono">{money(total, ccy)}</b>
        </span>
      </div>
      {rows.length === 0 ? (
        <p className="muted center pad">해당 조건의 배당 내역이 없어요.</p>
      ) : (
        <div className="table-wrap">
          <table className="tbl ledger named">
            <thead>
              <tr>
                <th scope="col">지급일</th>
                <th scope="col">종목</th>
                <th scope="col">주당 배당금</th>
                <th scope="col">보유 주수</th>
                <th scope="col">받은 금액</th>
                {showBase && <th scope="col">{ccy === 'KRW' ? '원화 환산' : '달러 환산'}</th>}
              </tr>
            </thead>
            <tbody>
              {rows.slice(0, limit).map((x, i) => (
                <tr key={`${x.date}-${x.symbol}-${i}`}>
                  <td>{x.date}</td>
                  <th scope="row" className="ledger-name">
                    {names[x.symbol] ?? x.symbol}
                    <small>{x.symbol.replace(/\.(KS|KQ)$/, '')}</small>
                  </th>
                  <td>{fmtLocal(x.dps, x.currency, true)}</td>
                  <td>{x.shares.toLocaleString('ko-KR', { maximumFractionDigits: 2 })}주</td>
                  <td className="em">{fmtLocal(x.amount_local, x.currency)}</td>
                  {showBase && <td>{x.currency === ccy ? '' : money(x.amount, ccy)}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {rows.length > limit && (
        <button type="button" className="more-btn" onClick={() => setLimit((l) => l + PAGE * 2)}>
          더 보기 ({(rows.length - limit).toLocaleString()}건 남음)
        </button>
      )}
    </Panel>
  )
}


