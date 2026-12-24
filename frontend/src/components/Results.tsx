import { useMemo, useState } from 'react'
import type { BacktestResult, SeriesResult } from '../api'
import { annualOption, drawdownOption, growthOption, seriesColor } from '../charts'
import { days, moneyKo, num, pct, type Currency } from '../format'
import type { ChartTheme } from '../theme'
import GainPanel from './Attribution'
import EChart from './EChart'
import DividendTab from './Dividends'
import HoldingTab, { CorrelationPanel } from './Holding'
import { Panel, Seg, SeriesSelect } from './Panel'

type Props = { result: BacktestResult; theme: ChartTheme; onShare: () => void; shared: boolean }

type Tab = 'perf' | 'returns' | 'holding' | 'risk' | 'dividends' | 'assets'
const TABS: [Tab, string][] = [
  ['perf', '지표'],
  ['returns', '수익률'],
  ['holding', '보유 기간'],
  ['risk', '위험'],
  ['dividends', '배당'],
  ['assets', '종목'],
]

export default function Results({ result: r, theme: t, onShare, shared }: Props) {
  const ccy = r.meta.base_currency as Currency
  const [tab, setTab] = useState<Tab>('perf')
  const ports = r.series.filter((s) => s.kind === 'portfolio')
  const [focusKey, setFocusKey] = useState(ports[0]?.key ?? r.series[0].key)
  const focus = r.series.find((s) => s.key === focusKey) ?? r.series[0]
  const m0 = r.series[0].metrics
  const hasContrib = m0.total_contributed > m0.start_value

  return (
    <div className="results">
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

      <Hero r={r} focus={focus} onFocus={setFocusKey} ccy={ccy} t={t} hasContrib={hasContrib} onShare={onShare} shared={shared} />

      <nav className="tabs" role="tablist" aria-label="결과 상세">
        {TABS.map(([k, label]) => (
          <button
            key={k}
            type="button"
            role="tab"
            aria-selected={tab === k}
            className={tab === k ? 'on' : ''}
            onClick={() => setTab(k)}
          >
            {label}
          </button>
        ))}
      </nav>

      <div className="tab-body" role="tabpanel">
        {tab === 'perf' && <PerfTab r={r} t={t} hasContrib={hasContrib} />}
        {tab === 'returns' && <ReturnsTab r={r} t={t} />}
        {tab === 'holding' && <HoldingTab r={r} t={t} />}
        {tab === 'risk' && <RiskTab r={r} t={t} />}
        {tab === 'dividends' && <DividendTab r={r} t={t} ccy={ccy} />}
        {tab === 'assets' && <AssetsTab r={r} t={t} />}
      </div>
    </div>
  )
}

// --------------------------------------------------------------------------- //

const RANGES = [1, 3, 5, 10]

/** The answer first: what it became, how it got there, and how the alternatives did. */
function Hero({
  r,
  focus,
  onFocus,
  ccy,
  t,
  hasContrib,
  onShare,
  shared,
}: {
  r: BacktestResult
  focus: SeriesResult
  onFocus: (k: string) => void
  ccy: Currency
  t: ChartTheme
  hasContrib: boolean
  onShare: () => void
  shared: boolean
}) {
  const [scale, setScale] = useState<'linear' | 'log'>('linear')
  const [range, setRange] = useState('0')
  const m = focus.metrics
  const ranges = RANGES.filter((y) => y < m.years)
  const years = ranges.includes(Number(range)) ? Number(range) : 0
  const growth = useMemo(() => growthOption(r, t, scale === 'log', years), [r, t, scale, years])
  const gain = m.final_value - m.total_contributed
  const stats: [string, string][] = [
    ['연평균 수익률', pct(m.cagr)],
    ...(hasContrib ? ([['금액가중 수익률', pct(m.irr)]] as [string, string][]) : []),
    ['최대 낙폭', pct(m.max_drawdown)],
    ['변동성', pct(m.volatility)],
    ['샤프 지수', num(m.sharpe)],
    ['소르티노 지수', num(m.sortino)],
  ]
  return (
    <section aria-label="백테스트 결과">
      <div className="hero-top">
        <div>
          <h1 className="hero-name">{focus.name}</h1>
          <div className="hero-value">{moneyKo(m.final_value, ccy)}</div>
          <p className="hero-gain">
            <b className={gain >= 0 ? 'up' : 'down'}>
              {gain >= 0 ? '+' : ''}
              {moneyKo(gain, ccy)}
              {!hasContrib && ` (${pct(m.total_return, true)})`}
            </b>
            <span>
              {r.meta.start.replaceAll('-', '.')} – {r.meta.end.replaceAll('-', '.')}
            </span>
          </p>
        </div>
        <div className="res-actions">
          <button type="button" className="ghost-btn" onClick={onShare}>
            {shared ? '복사됨' : '링크 복사'}
          </button>
          <button type="button" className="ghost-btn" onClick={() => downloadCsv(r)}>
            CSV
          </button>
        </div>
      </div>

      <div className="hero-chart">
        <EChart option={growth} height={340} ariaLabel="평가금액 추이 차트" />
      </div>
      <div className="hero-ctl">
        <Seg
          label="차트 기간"
          value={String(years)}
          onChange={setRange}
          options={[...ranges.map((y) => [String(y), `${y}년`] as [string, string]), ['0', '전체']]}
        />
        <Seg
          label="세로축"
          value={scale}
          onChange={setScale}
          options={[
            ['linear', '일반'],
            ['log', '로그'],
          ]}
        />
      </div>

      <div className="versus" role="group" aria-label="비교">
        {r.series.map((s) => (
          <button key={s.key} type="button" aria-pressed={s.key === focus.key} title={s.note || undefined} onClick={() => onFocus(s.key)}>
            <span className="v-name">
              <span className="line-key" style={{ borderColor: seriesColor(s, t) }} aria-hidden />
              {s.name}
            </span>
            <span className="v-value">{moneyKo(s.metrics.final_value, ccy)}</span>
            <span className="v-rate">연 {pct(s.metrics.cagr)}</span>
          </button>
        ))}
        {hasContrib && (
          <div>
            <span className="v-name">
              <span className="line-key dotted" aria-hidden />
              투입 원금
            </span>
            <span className="v-value">{moneyKo(m.total_contributed, ccy)}</span>
          </div>
        )}
      </div>

      <dl className="stats">
        {stats.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

// ---- tabs ------------------------------------------------------------------ //

function PerfTab({ r, t, hasContrib }: { r: BacktestResult; t: ChartTheme; hasContrib: boolean }) {
  return (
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
      <SummaryTable series={r.series} t={t} hasContrib={hasContrib} />
    </Panel>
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
        note="상승은 빨강, 하락은 파랑이에요(±10%에서 가장 진함)."
      >
        <MonthlyHeatmap s={s} t={t} />
      </Panel>
    </>
  )
}

function RiskTab({ r, t }: { r: BacktestResult; t: ChartTheme }) {
  const [key, setKey] = useState(r.series[0].key)
  const s = r.series.find((x) => x.key === key) ?? r.series[0]
  const dd = useMemo(() => drawdownOption(r, t, s.key), [r, t, s.key])
  return (
    <>
      <Panel title="고점 대비 하락률" aside={<SeriesSelect series={r.series} value={s.key} onChange={setKey} />}>
        <EChart option={dd} height={300} ariaLabel="낙폭 차트" />
      </Panel>
      <Panel title="큰 하락 구간" aside={<span className="panel-aside">{s.name}</span>}>
        <DrawdownTable s={s} />
      </Panel>
    </>
  )
}

function AssetsTab({ r, t }: { r: BacktestResult; t: ChartTheme }) {
  const ports = r.series.filter((s) => s.kind === 'portfolio')
  return (
    <>
      {ports.map((s) => <GainPanel key={s.key} r={r} s={s} />)}
      <Panel
        title="종목별 성과"
        note="가격 CAGR은 분할·병합만 반영한 수익률, 총수익 CAGR은 배당을 배당락일 종가에 재투자한 수익률이에요(모두 기준통화 환산). 분할·병합은 주가와 보유 수량에 자동 반영돼요."
      >
        <AssetTable r={r} />
      </Panel>
      <CorrelationPanel r={r} t={t} />
      <Panel title="비중 변화">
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
                      <span className="muted">목표 {pct(h.target_weight)}</span> → <b>{pct(h.final_weight)}</b>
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

function NameCell({ s, t }: { s: SeriesResult; t: ChartTheme }) {
  return (
    <th scope="row" className="name-cell">
      <span
        className="line-key"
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
  t,
  hasContrib,
}: {
  series: SeriesResult[]
  t: ChartTheme
  hasContrib: boolean
}) {
  return (
    <div className="table-wrap">
      <table className="tbl tight">
        <thead>
          <tr>
            <th scope="col">이름</th>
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
    <div className="table-wrap">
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
                    {a.symbol.replace(/\.(KS|KQ)$/, '')} · {a.data_start.slice(0, 4)}년부터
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
    <div className="table-wrap drawdown-wrap">
      <table className="tbl drawdowns" role="table" aria-label="큰 하락 구간">
        <thead role="rowgroup">
          <tr role="row">
            {['낙폭', '고점', '저점', '회복', '하락 기간', '회복 기간'].map((label) => (
              <th key={label} role="columnheader" scope="col">{label}</th>
            ))}
          </tr>
        </thead>
        <tbody role="rowgroup">
          {s.drawdowns.map((d) => (
            <tr key={d.peak} role="row">
              <th scope="row" role="rowheader" className="em">
                {pct(d.depth)}
              </th>
              <td role="cell"><span aria-hidden="true">고점</span>{d.peak}</td>
              <td role="cell"><span aria-hidden="true">저점</span>{d.trough}</td>
              <td role="cell"><span aria-hidden="true">회복</span>{d.recovery ?? <span className="tag-open">진행 중</span>}</td>
              <td role="cell">{days(d.decline_days)}</td>
              <td role="cell">{days(d.recovery_days)}</td>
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
    <div className="table-wrap monthly-wrap">
      <table className="tbl heat monthly" role="table" aria-label="월별 수익률">
        <thead role="rowgroup">
          <tr role="row">
            <th role="columnheader" scope="col">연도</th>
            {Array.from({ length: 12 }, (_, i) => (
              <th role="columnheader" scope="col" key={i}>
                {i + 1}월
              </th>
            ))}
            <th role="columnheader" scope="col">연간</th>
          </tr>
        </thead>
        <tbody role="rowgroup">
          {years.map((y) => (
            <tr role="row" key={y}>
              <th role="rowheader" scope="row">{y}</th>
              {byYear.get(y)!.map((v, i) => (
                <td role="cell" key={i} style={bg(v)}>
                  <span aria-hidden="true">{i + 1}월</span>
                  {v == null ? '' : (v * 100).toFixed(1).replace(/^-0\.0$/, '0.0')}
                </td>
              ))}
              <td role="cell" className="em">
                <span aria-hidden="true">연간</span>{pct(s.annual_returns[y], true)}
              </td>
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
