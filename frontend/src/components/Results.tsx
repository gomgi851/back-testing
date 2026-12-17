import { useMemo, useState, type CSSProperties, type ReactNode } from 'react'
import type { BacktestResult, SeriesResult } from '../api'
import { annualOption, dividendOption, drawdownOption, growthOption, seriesColor } from '../charts'
import { days, money, moneyKo, num, pct, REBALANCE_LABEL, type Currency } from '../format'
import type { ChartTheme } from '../theme'
import EChart from './EChart'

type Props = { result: BacktestResult; theme: ChartTheme; onShare: () => void; shared: boolean }

type Tab = 'perf' | 'returns' | 'risk' | 'dividends' | 'assets'
const TABS: [Tab, string][] = [
  ['perf', '성과'],
  ['returns', '수익률'],
  ['risk', '위험'],
  ['dividends', '배당'],
  ['assets', '종목 구성'],
]

const pfVar = (color: string) => ({ '--pf': color }) as CSSProperties

export default function Results({ result: r, theme: t, onShare, shared }: Props) {
  const ccy = r.meta.base_currency as Currency
  const [tab, setTab] = useState<Tab>('perf')
  const ports = r.series.filter((s) => s.kind === 'portfolio')
  const benches = r.series.filter((s) => s.kind === 'benchmark')
  const [focusKey, setFocusKey] = useState(ports[0]?.key ?? r.series[0].key)
  const focus = r.series.find((s) => s.key === focusKey) ?? r.series[0]
  const m0 = r.series[0].metrics
  const hasContrib = m0.total_contributed > m0.start_value

  return (
    <div className="results">
      <header className="res-head">
        <div className="res-title-wrap">
          <h2 className="res-title">
            <span className="tag">RESULT</span> 백테스트 결과
          </h2>
          <p className="res-meta mono">
            {r.meta.start} → {r.meta.end} <i>·</i> {num(m0.years, 1)}Y <i>·</i> {ccy} <i>·</i> 배당{' '}
            {r.meta.dividends === 'reinvest' ? '재투자' : '현금'} <i>·</i> {REBALANCE_LABEL[r.meta.rebalance]}
            {r.meta.fx_used && (
              <>
                {' '}
                <i>·</i> USD/KRW 일별 환산
              </>
            )}
          </p>
        </div>
        <div className="res-actions">
          <button type="button" className="ghost-btn" onClick={onShare}>
            {shared ? '복사됨 ✓' : '링크 복사'}
          </button>
          <button type="button" className="ghost-btn" onClick={() => downloadCsv(r)}>
            CSV ↓
          </button>
        </div>
      </header>

      {r.meta.warnings.length > 0 && (
        <details className="warn-box">
          <summary>⚠ 데이터 확인 필요 {r.meta.warnings.length}건</summary>
          <ul>
            {r.meta.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </details>
      )}

      <KpiStrip s={focus} ccy={ccy} t={t} hasContrib={hasContrib} />

      <Leaderboard
        series={r.series}
        values={r.timeseries.values}
        ccy={ccy}
        t={t}
        focusKey={focus.key}
        onFocus={setFocusKey}
      />
      <Insight ports={ports} benches={benches} />

      <nav className="tabs" role="tablist" aria-label="결과 상세">
        {TABS.map(([k, label], i) => (
          <button
            key={k}
            type="button"
            role="tab"
            aria-selected={tab === k}
            className={tab === k ? 'on' : ''}
            onClick={() => setTab(k)}
          >
            <span className="fkey">F{i + 1}</span>
            {label}
          </button>
        ))}
      </nav>

      <div className="tab-body" role="tabpanel">
        {tab === 'perf' && <PerfTab r={r} t={t} ccy={ccy} hasContrib={hasContrib} />}
        {tab === 'returns' && <ReturnsTab r={r} t={t} />}
        {tab === 'risk' && <RiskTab r={r} t={t} />}
        {tab === 'dividends' && <DividendTab r={r} t={t} ccy={ccy} />}
        {tab === 'assets' && <AssetsTab r={r} t={t} />}
      </div>
    </div>
  )
}

// --------------------------------------------------------------------------- //

function KpiStrip({ s, ccy, t, hasContrib }: { s: SeriesResult; ccy: Currency; t: ChartTheme; hasContrib: boolean }) {
  const m = s.metrics
  const gain = m.final_value - m.total_contributed
  const cells: [string, ReactNode, string?][] = [
    ['연평균 CAGR', pct(m.cagr), (m.cagr ?? 0) >= 0 ? 'up' : 'down'],
    hasContrib ? ['IRR', pct(m.irr)] : ['누적 수익률', pct(m.total_return, true), m.total_return >= 0 ? 'up' : 'down'],
    ['최대 낙폭', pct(m.max_drawdown), 'down'],
    ['변동성', pct(m.volatility)],
    ['샤프', num(m.sharpe)],
    ['소르티노', num(m.sortino)],
  ]
  return (
    <section className="kpi" style={pfVar(seriesColor(s, t))} aria-label={`${s.name} 핵심 지표`}>
      <div className="kpi-main">
        <div className="kpi-name">
          <span className="pf-dot" aria-hidden />
          {s.name}
          {s.kind === 'benchmark' && <span className="tag dim">BENCH</span>}
        </div>
        <div className="kpi-value mono">{moneyKo(m.final_value, ccy)}</div>
        <div className="kpi-sub mono">
          {moneyKo(m.total_contributed, ccy)} 투자 →{' '}
          <b className={gain >= 0 ? 'up' : 'down'}>
            {gain >= 0 ? '+' : ''}
            {moneyKo(gain, ccy)}
          </b>
        </div>
      </div>
      <dl className="kpi-cells">
        {cells.map(([label, value, tone]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd className={`mono ${tone ?? ''}`}>{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

function Sparkline({ values, color }: { values: number[]; color: string }) {
  const W = 120
  const H = 30
  const n = values.length
  const step = Math.max(1, Math.floor(n / W))
  const pts: number[] = []
  for (let i = 0; i < n; i += step) pts.push(values[i])
  pts.push(values[n - 1])
  const lo = Math.min(...pts)
  const hi = Math.max(...pts)
  const y = (v: number) => H - 2 - ((v - lo) / (hi - lo || 1)) * (H - 4)
  const d = pts.map((v, i) => `${i ? 'L' : 'M'}${((i / (pts.length - 1)) * W).toFixed(1)},${y(v).toFixed(1)}`).join('')
  return (
    <svg className="spark" viewBox={`0 0 ${W} ${H}`} width={W} height={H} aria-hidden>
      <path d={`${d}L${W},${H}L0,${H}Z`} fill={color} opacity="0.12" />
      <path d={d} fill="none" stroke={color} strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
    </svg>
  )
}

function Leaderboard({
  series,
  values,
  ccy,
  t,
  focusKey,
  onFocus,
}: {
  series: SeriesResult[]
  values: Record<string, number[]>
  ccy: Currency
  t: ChartTheme
  focusKey: string
  onFocus: (k: string) => void
}) {
  const ranked = [...series].sort((a, b) => (b.metrics.cagr ?? -9) - (a.metrics.cagr ?? -9)).map((s) => s.key)
  const maxCagr = Math.max(...series.map((s) => Math.abs(s.metrics.cagr ?? 0)), 1e-9)
  const maxDd = Math.max(...series.map((s) => Math.abs(s.metrics.max_drawdown)), 1e-9)
  return (
    <section className="board" aria-label="포트폴리오 비교">
      <div className="table-wrap">
        <table className="tbl board-tbl">
          <thead>
            <tr>
              <th scope="col" className="rank">#</th>
              <th scope="col">이름</th>
              <th scope="col" className="hide-sm">추이</th>
              <th scope="col">최종 금액</th>
              <th scope="col">CAGR</th>
              <th scope="col">MDD</th>
              <th scope="col" className="hide-sm">샤프</th>
            </tr>
          </thead>
          <tbody>
            {series.map((s) => {
              const color = seriesColor(s, t)
              const m = s.metrics
              return (
                <tr
                  key={s.key}
                  className={`${s.key === focusKey ? 'focus' : ''} ${s.kind}`}
                  onClick={() => onFocus(s.key)}
                  style={pfVar(color)}
                  tabIndex={0}
                  onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onFocus(s.key)}
                  aria-label={`${s.name} 자세히 보기`}
                >
                  <td className="rank mono">{ranked.indexOf(s.key) + 1}</td>
                  <th scope="row" className="name-cell">
                    <span className={`line-key ${s.kind === 'benchmark' ? 'dashed' : ''}`} style={{ borderColor: color }} aria-hidden />
                    <span>
                      {s.name}
                      {s.note && <small>{s.note}</small>}
                    </span>
                  </th>
                  <td className="hide-sm">
                    <Sparkline values={values[s.key]} color={color} />
                  </td>
                  <td className="mono">{moneyKo(m.final_value, ccy)}</td>
                  <td className="mono bar-td">
                    <span className={(m.cagr ?? 0) >= 0 ? 'up' : 'down'}>{pct(m.cagr)}</span>
                    <span className="mini-bar" aria-hidden>
                      <span style={{ width: `${(Math.abs(m.cagr ?? 0) / maxCagr) * 100}%`, background: color }} />
                    </span>
                  </td>
                  <td className="mono bar-td">
                    <span>{pct(m.max_drawdown)}</span>
                    <span className="mini-bar neg" aria-hidden>
                      <span style={{ width: `${(Math.abs(m.max_drawdown) / maxDd) * 100}%` }} />
                    </span>
                  </td>
                  <td className="mono hide-sm">{num(m.sharpe)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function Insight({ ports, benches }: { ports: SeriesResult[]; benches: SeriesResult[] }) {
  const best = [...ports].sort((a, b) => (b.metrics.cagr ?? -1) - (a.metrics.cagr ?? -1))[0]
  const bench = benches[0]
  if (!best || !bench || best.metrics.cagr == null || bench.metrics.cagr == null) return null
  const diff = (best.metrics.cagr - bench.metrics.cagr) * 100
  return (
    <p className="insight">
      <span className="tag">INSIGHT</span>
      {withJosa(best.name, '이', '가')} {bench.name}보다 연 <b className="mono">{Math.abs(diff).toFixed(2)}%p</b>{' '}
      {diff >= 0 ? '높은 수익률을 냈어요' : '낮은 수익률을 냈어요'}
    </p>
  )
}

function Panel({ title, aside, children, note }: { title: string; aside?: ReactNode; children: ReactNode; note?: ReactNode }) {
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

function Seg<T extends string>({
  value,
  options,
  onChange,
  label,
}: {
  value: T
  options: [T, string][]
  onChange: (v: T) => void
  label: string
}) {
  return (
    <div className="segmented small" role="radiogroup" aria-label={label}>
      {options.map(([v, text]) => (
        <button
          key={v}
          type="button"
          role="radio"
          aria-checked={value === v}
          className={value === v ? 'on' : ''}
          onClick={() => onChange(v)}
        >
          {text}
        </button>
      ))}
    </div>
  )
}

// ---- tabs ------------------------------------------------------------------ //

function PerfTab({ r, t, ccy, hasContrib }: { r: BacktestResult; t: ChartTheme; ccy: Currency; hasContrib: boolean }) {
  const [scale, setScale] = useState<'linear' | 'log'>('linear')
  const growth = useMemo(() => growthOption(r, t, scale === 'log'), [r, t, scale])
  return (
    <>
      <Panel
        title="자산 성장"
        aside={
          <Seg
            label="세로축"
            value={scale}
            onChange={setScale}
            options={[
              ['linear', '일반'],
              ['log', '로그'],
            ]}
          />
        }
      >
        <EChart option={growth} height={400} ariaLabel="평가금액 추이 차트" />
      </Panel>
      <Panel
        title="성과 지표"
        note={
          <>
            CAGR·변동성·샤프는 시간가중수익률(TWR) 기준이라 적립금 유입의 영향을 받지 않아요.
            {hasContrib && ' IRR은 적립 시점을 반영한 금액가중수익률이에요.'} 변동성·샤프·소르티노는 월간 수익률 기준이고
            무위험수익률은 0%로 가정했어요.
          </>
        }
      >
        <SummaryTable series={r.series} ccy={ccy} t={t} hasContrib={hasContrib} />
      </Panel>
    </>
  )
}

function ReturnsTab({ r, t }: { r: BacktestResult; t: ChartTheme }) {
  const [view, setView] = useState<'chart' | 'table'>('chart')
  const annual = useMemo(() => annualOption(r, t), [r, t])
  const [key, setKey] = useState(r.series[0].key)
  const s = r.series.find((x) => x.key === key) ?? r.series[0]
  return (
    <>
      <Panel
        title="연도별 수익률"
        aside={
          <Seg
            label="보기"
            value={view}
            onChange={setView}
            options={[
              ['chart', '차트'],
              ['table', '표'],
            ]}
          />
        }
        note="첫해와 마지막 해는 기간 일부만 반영된 수익률이에요."
      >
        {view === 'chart' ? (
          <EChart option={annual} height={320} ariaLabel="연도별 수익률 차트" />
        ) : (
          <AnnualTable series={r.series} t={t} />
        )}
      </Panel>
      <Panel
        title="월별 수익률"
        aside={<SeriesSelect series={r.series} value={key} onChange={setKey} />}
        note="단위 %. 상승은 빨강, 하락은 파랑이에요(±10%에서 가장 진함)."
      >
        <MonthlyHeatmap s={s} t={t} />
      </Panel>
    </>
  )
}

function RiskTab({ r, t }: { r: BacktestResult; t: ChartTheme }) {
  const dd = useMemo(() => drawdownOption(r, t), [r, t])
  const [key, setKey] = useState(r.series[0].key)
  const s = r.series.find((x) => x.key === key) ?? r.series[0]
  return (
    <>
      <Panel title="고점 대비 하락률">
        <EChart option={dd} height={300} ariaLabel="낙폭 차트" />
      </Panel>
      <Panel title="큰 하락 구간 Top 5" aside={<SeriesSelect series={r.series} value={key} onChange={setKey} />}>
        <DrawdownTable s={s} />
      </Panel>
    </>
  )
}

function DividendTab({ r, t, ccy }: { r: BacktestResult; t: ChartTheme; ccy: Currency }) {
  const ports = r.series.filter((s) => s.kind === 'portfolio')
  const has = ports.some((s) => Object.keys(s.dividends_by_year).length > 0)
  const opt = useMemo(() => dividendOption(r, t), [r, t])
  if (!has) return <div className="panel empty-panel">이 기간에 받은 배당금이 없어요.</div>
  return (
    <>
      <div className="div-tiles">
        {ports.map((s) => {
          const years = Object.keys(s.dividends_by_year).sort()
          const last = years.length > 1 ? years[years.length - 2] : years[0] // last full year
          return (
            <div key={s.key} className="div-tile" style={pfVar(seriesColor(s, t))}>
              <span className="div-name">
                <span className="pf-dot" aria-hidden />
                {s.name}
              </span>
              <span className="div-total">{moneyKo(s.metrics.total_dividends ?? 0, ccy)}</span>
              <span className="muted">
                누적 배당{last ? ` · ${last}년 ${moneyKo(s.dividends_by_year[last] ?? 0, ccy)}` : ''}
              </span>
            </div>
          )
        })}
      </div>
      <Panel
        title="연도별 배당금 수령액"
        note={`배당락일 기준 보유 수량 × 주당 배당금(${ccy === 'KRW' ? '원화' : '달러'} 환산). ${
          r.meta.dividends === 'reinvest' ? '받은 즉시 같은 종목에 재투자했어요.' : '재투자하지 않고 현금으로 보유했어요.'
        }`}
      >
        <EChart option={opt} height={300} ariaLabel="연도별 배당금 차트" />
      </Panel>
      <DividendLedger r={r} ports={ports} ccy={ccy} t={t} />
    </>
  )
}

const PAGE = 50

function fmtLocal(v: number, c: Currency, perShare = false) {
  if (c === 'KRW') return `${(perShare ? +v.toFixed(2) : Math.round(v)).toLocaleString('ko-KR')}원`
  return '$' + v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: perShare ? 4 : 2 })
}

function DividendLedger({
  r,
  ports,
  ccy,
  t,
}: {
  r: BacktestResult
  ports: SeriesResult[]
  ccy: Currency
  t: ChartTheme
}) {
  const [pk, setPk] = useState(ports[0].key)
  const [sym, setSym] = useState('')
  const [year, setYear] = useState('')
  const [limit, setLimit] = useState(PAGE)
  const port = ports.find((s) => s.key === pk) ?? ports[0]
  const all = port.dividend_ledger ?? []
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
    const lines = rows.map((x) =>
      [x.date, names[x.symbol] ?? x.symbol, x.symbol, x.currency, x.dps, x.shares, x.amount_local, x.amount].join(','),
    )
    const blob = new Blob(['\ufeff' + [head.join(','), ...lines].join('\n')], { type: 'text/csv;charset=utf-8' })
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
          {ports.length > 1 && (
            <select className="select-sm" value={pk} aria-label="포트폴리오" onChange={(e) => reset(() => setPk(e.target.value))}>
              {ports.map((s) => (
                <option key={s.key} value={s.key}>
                  {s.name}
                </option>
              ))}
            </select>
          )}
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
            CSV ↓
          </button>
        </div>
      }
      note={
        <>
          지급일은 배당락일 기준이에요(실제 입금은 보통 몇 주 뒤). 주당 배당금과 보유 주수는 그 당시 기준(이후 분할·병합
          되돌림)이며, 소수점 매수를 가정해요.
          {r.meta.dividends === 'reinvest' && ' 받은 배당은 같은 종목에 재투자되어 이후 보유 주수가 늘어나요.'}
          {showBase && ` 환산 금액은 배당락일 환율 기준이에요.`}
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
        <p className="muted center" style={{ padding: 24 }}>
          해당 조건의 배당 내역이 없어요.
        </p>
      ) : (
        <div className="table-wrap tall">
          <table className="tbl ledger">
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

function AssetsTab({ r, t }: { r: BacktestResult; t: ChartTheme }) {
  const ports = r.series.filter((s) => s.kind === 'portfolio')
  return (
    <>
      <Panel
        title="종목별 성과"
        note="가격 CAGR은 분할·병합만 반영한 수익률, 총수익 CAGR은 배당을 배당락일 종가에 재투자한 수익률이에요(모두 기준통화 환산). 분할·병합은 주가와 보유 수량에 자동 반영돼요."
      >
        <AssetTable r={r} />
      </Panel>
      <Panel title="비중 변화 (목표 → 종료 시점)">
        <div className="holdings">
          {ports.map((s) => (
            <div key={s.key}>
              <h4 className="holding-title">
                <span className="pf-dot" style={{ background: seriesColor(s, t) }} aria-hidden />
                {s.name}
              </h4>
              <ul className="holding-list">
                {s.holdings!.map((h) => (
                  <li key={h.symbol}>
                    <span className="h-name">{h.name}</span>
                    <span className="h-bars" aria-hidden>
                      <span className="h-target" style={{ width: `${h.target_weight * 100}%` }} />
                      <span
                        className="h-final"
                        style={{ width: `${Math.min(100, h.final_weight * 100)}%`, background: seriesColor(s, t) }}
                      />
                    </span>
                    <span className="h-val">
                      <span className="muted">{pct(h.target_weight)}</span> → <b>{pct(h.final_weight)}</b>
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </Panel>
    </>
  )
}

// ---- building blocks ------------------------------------------------------ //

function SeriesSelect({
  series,
  value,
  onChange,
}: {
  series: SeriesResult[]
  value: string
  onChange: (k: string) => void
}) {
  return (
    <select className="select-sm" value={value} onChange={(e) => onChange(e.target.value)} aria-label="대상 선택">
      {series.map((s) => (
        <option key={s.key} value={s.key}>
          {s.name}
        </option>
      ))}
    </select>
  )
}

function NameCell({ s, t }: { s: SeriesResult; t: ChartTheme }) {
  return (
    <th scope="row" className="name-cell">
      <span
        className={`line-key ${s.kind === 'benchmark' ? 'dashed' : ''}`}
        style={{ borderColor: seriesColor(s, t) }}
        aria-hidden
      />
      <span>
        {s.name}
        {s.note && <small>{s.note}</small>}
      </span>
    </th>
  )
}

function SummaryTable({
  series,
  ccy,
  t,
  hasContrib,
}: {
  series: SeriesResult[]
  ccy: Currency
  t: ChartTheme
  hasContrib: boolean
}) {
  return (
    <div className="table-wrap">
      <table className="tbl">
        <thead>
          <tr>
            <th scope="col">이름</th>
            <th scope="col">최종 금액</th>
            <th scope="col">누적</th>
            <th scope="col">CAGR</th>
            {hasContrib && <th scope="col">IRR</th>}
            <th scope="col">변동성</th>
            <th scope="col">MDD</th>
            <th scope="col">샤프</th>
            <th scope="col">소르티노</th>
            <th scope="col">최고의 해</th>
            <th scope="col">최악의 해</th>
            <th scope="col">상승 월</th>
          </tr>
        </thead>
        <tbody>
          {series.map((s) => {
            const m = s.metrics
            return (
              <tr key={s.key}>
                <NameCell s={s} t={t} />
                <td>{money(m.final_value, ccy)}</td>
                <td>{pct(m.total_return, true)}</td>
                <td className="em">{pct(m.cagr)}</td>
                {hasContrib && <td>{pct(m.irr)}</td>}
                <td>{pct(m.volatility)}</td>
                <td title={`${m.mdd_peak} → ${m.mdd_trough}`}>{pct(m.max_drawdown)}</td>
                <td>{num(m.sharpe)}</td>
                <td>{num(m.sortino)}</td>
                <td>{m.best_year ? `${pct(m.best_year.return, true)} ’${m.best_year.year.slice(2)}` : '–'}</td>
                <td>{m.worst_year ? `${pct(m.worst_year.return, true)} ’${m.worst_year.year.slice(2)}` : '–'}</td>
                <td>{pct(m.positive_months)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function AnnualTable({ series, t }: { series: SeriesResult[]; t: ChartTheme }) {
  const years = Array.from(new Set(series.flatMap((s) => Object.keys(s.annual_returns))))
    .sort()
    .reverse()
  return (
    <div className="table-wrap tall">
      <table className="tbl">
        <thead>
          <tr>
            <th scope="col">연도</th>
            {series.map((s) => (
              <th scope="col" key={s.key}>
                <span className="pf-dot sm" style={{ background: seriesColor(s, t) }} aria-hidden /> {s.name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {years.map((y) => (
            <tr key={y}>
              <th scope="row">{y}</th>
              {series.map((s) => (
                <td key={s.key}>{pct(s.annual_returns[y], true)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function AssetTable({ r }: { r: BacktestResult }) {
  return (
    <div className="table-wrap">
      <table className="tbl">
        <thead>
          <tr>
            <th scope="col">종목</th>
            <th scope="col">가격 CAGR</th>
            <th scope="col">총수익 CAGR</th>
            <th scope="col">배당 효과</th>
            <th scope="col">변동성</th>
            <th scope="col">MDD</th>
            <th scope="col">배당</th>
            <th scope="col">분할·병합</th>
          </tr>
        </thead>
        <tbody>
          {r.assets.map((a) => (
            <tr key={a.symbol}>
              <th scope="row" className="name-cell">
                <span>
                  {a.name}
                  <small>
                    {a.symbol} · {a.currency} · {a.data_start.slice(0, 4)}년~
                  </small>
                </span>
              </th>
              <td>{pct(a.price_cagr)}</td>
              <td className="em">{pct(a.total_return_cagr)}</td>
              <td>
                {a.total_return_cagr != null && a.price_cagr != null
                  ? `+${num((a.total_return_cagr - a.price_cagr) * 100)}%p`
                  : '–'}
              </td>
              <td>{pct(a.volatility)}</td>
              <td>{pct(a.max_drawdown)}</td>
              <td>
                {a.dividend_count > 0 ? (
                  <details className="inline-details">
                    <summary>{a.dividend_count}회</summary>
                    <ul>
                      {a.recent_dividends.map((d) => (
                        <li key={d.date}>
                          {d.date} · {a.currency === 'KRW' ? `${num(d.amount, 0)}원` : `$${num(d.amount, 4)}`}
                        </li>
                      ))}
                    </ul>
                  </details>
                ) : (
                  <span className="muted">없음</span>
                )}
              </td>
              <td>
                {a.splits.length ? (
                  a.splits.map((s) => (
                    <div key={s.date} className="split">
                      {s.date}{' '}
                      <b>{s.ratio >= 1 ? `${+s.ratio.toFixed(4)}:1 분할` : `1:${+(1 / s.ratio).toFixed(2)} 병합`}</b>
                    </div>
                  ))
                ) : (
                  <span className="muted">없음</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function DrawdownTable({ s }: { s: SeriesResult }) {
  if (!s.drawdowns.length) return <p className="muted">하락 구간이 없어요.</p>
  return (
    <div className="table-wrap">
      <table className="tbl">
        <thead>
          <tr>
            <th scope="col">낙폭</th>
            <th scope="col">고점</th>
            <th scope="col">저점</th>
            <th scope="col">회복</th>
            <th scope="col">하락 기간</th>
            <th scope="col">회복 기간</th>
          </tr>
        </thead>
        <tbody>
          {s.drawdowns.map((d) => (
            <tr key={d.peak}>
              <th scope="row" className="em">
                {pct(d.depth)}
              </th>
              <td>{d.peak}</td>
              <td>{d.trough}</td>
              <td>{d.recovery ?? <span className="tag-open">진행 중</span>}</td>
              <td>{days(d.decline_days)}</td>
              <td>{days(d.recovery_days)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function MonthlyHeatmap({ s, t }: { s: SeriesResult; t: ChartTheme }) {
  const byYear = new Map<string, (number | undefined)[]>()
  for (const [ym, v] of Object.entries(s.monthly_returns)) {
    const [y, m] = ym.split('-')
    if (!byYear.has(y)) byYear.set(y, Array(12).fill(undefined))
    byYear.get(y)![Number(m) - 1] = v
  }
  const years = [...byYear.keys()].sort().reverse()
  const bg = (v: number | undefined) => {
    if (v == null) return undefined
    const k = Math.min(Math.abs(v) / 0.1, 1)
    return { background: `color-mix(in oklab, ${v >= 0 ? t.up : t.down} ${Math.round(k * 55)}%, transparent)` }
  }
  return (
    <div className="table-wrap tall">
      <table className="tbl heat">
        <thead>
          <tr>
            <th scope="col">연도</th>
            {Array.from({ length: 12 }, (_, i) => (
              <th scope="col" key={i}>
                {i + 1}월
              </th>
            ))}
            <th scope="col">연간</th>
          </tr>
        </thead>
        <tbody>
          {years.map((y) => (
            <tr key={y}>
              <th scope="row">{y}</th>
              {byYear.get(y)!.map((v, i) => (
                <td key={i} style={bg(v)}>
                  {v == null ? '' : (v * 100).toFixed(1)}
                </td>
              ))}
              <td className="em">{pct(s.annual_returns[y], true)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function downloadCsv(r: BacktestResult) {
  const keys = r.series.map((s) => s.key)
  const esc = (s: string) => (/[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s)
  const header = ['date', '투입원금', ...r.series.map((s) => `${s.name} 평가금액`), ...r.series.map((s) => `${s.name} 낙폭`)]
  const lines = [header.map(esc).join(',')]
  r.timeseries.dates.forEach((d, i) => {
    lines.push(
      [
        d,
        r.timeseries.contributed[i],
        ...keys.map((k) => r.timeseries.values[k][i]),
        ...keys.map((k) => r.timeseries.drawdowns[k][i]),
      ].join(','),
    )
  })
  const url = URL.createObjectURL(new Blob(['﻿' + lines.join('\n')], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = `backtest_${r.meta.start}_${r.meta.end}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

/** Korean subject particle: picks 이/가 from the final syllable's batchim. */
function withJosa(word: string, withBatchim: string, without: string): string {
  const last = word.trim().slice(-1)
  const code = last.charCodeAt(0) - 0xac00
  if (code < 0 || code > 11171) {
    // digits / latin: read aloud in Korean
    const map: Record<string, boolean> = { '0': true, '1': true, '3': true, '6': true, '7': true, '8': true, L: true, M: true, N: true, R: true }
    const b = map[last.toUpperCase()]
    return b === undefined ? `${word}${without}` : `${word}${b ? withBatchim : without}`
  }
  return `${word}${code % 28 ? withBatchim : without}`
}
