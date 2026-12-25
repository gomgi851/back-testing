import type { Discount, ScreenCompany, SplitCase, KrRankPoint, KrYear, ValueYear, BacktestResult, DividendProfile, Fundamentals, SeriesResult } from './api'
import type { EChartsOption } from './components/EChart'
import { money, moneyShort, pct, pct2, type Currency } from './format'
import type { ChartTheme } from './theme'

const BENCH_SLOT: Record<string, number> = { '^KS11': 3, '^GSPC': 6, '^SP500TR': 4, '^KQ11': 5, '^IXIC': 7 }

/** Color follows the entity: portfolio N -> slot N, each benchmark -> its own fixed slot. */
export function seriesColor(s: SeriesResult, t: ChartTheme): string {
  if (s.kind === 'portfolio') return t.series[Number(s.key.slice(1)) - 1]
  return t.series[BENCH_SLOT[s.key] ?? 7]
}

function base(t: ChartTheme) {
  return {
    backgroundColor: 'transparent',
    textStyle: { color: t.text, fontFamily: t.mono },
    animationDuration: 250,
  }
}

function xAxis(t: ChartTheme, data: string[], boundaryGap = false) {
  return {
    type: 'category',
    data,
    boundaryGap,
    axisLine: { show: false },
    axisTick: { show: false },
    axisLabel: { color: t.textMuted, fontSize: 12, fontFamily: t.mono, hideOverlap: true },
    splitLine: { show: false },
  }
}

/** Daily dates labelled by year, or by month when the window is short. */
function timeAxis(t: ChartTheme, dates: string[], start = 0) {
  const months = dates.length - start < 800
  const unit = (d: string) => d.slice(0, months ? 7 : 4)
  const base = xAxis(t, dates)
  return {
    ...base,
    axisLabel: {
      ...base.axisLabel,
      interval: (i: number, d: string) => i > 0 && unit(d) !== unit(dates[i - 1]),
      formatter: (d: string) => (months ? `${d.slice(2, 4)}.${d.slice(5, 7)}` : d.slice(0, 4)),
    },
  }
}

function yAxis(t: ChartTheme, formatter: (v: number) => string, extra: object = {}) {
  return {
    type: 'value',
    position: 'right',
    axisLine: { show: false },
    axisTick: { show: false },
    axisLabel: { color: t.textMuted, fontSize: 12, fontFamily: t.mono, formatter },
    splitLine: { lineStyle: { color: t.grid } },
    ...extra,
  }
}

function legend(t: ChartTheme) {
  return {
    top: 0,
    left: 0,
    icon: 'rect',
    itemWidth: 12,
    itemHeight: 3,
    itemGap: 16,
    textStyle: { color: t.textMuted, fontSize: 13, fontFamily: t.mono },
  }
}

function tooltip(t: ChartTheme, axisPointer: object) {
  return {
    trigger: 'axis',
    axisPointer,
    backgroundColor: '#242e2c',
    borderWidth: 0,
    padding: [10, 12],
    textStyle: { color: t.text, fontSize: 12, fontFamily: t.mono },
    extraCssText: 'border-radius:10px; box-shadow:0 8px 24px rgba(0,0,0,.5);',
  }
}

const crosshair = (t: ChartTheme) => ({
  type: 'cross',
  lineStyle: { color: t.neutral, type: [4, 3], width: 1 },
  crossStyle: { color: t.neutral, type: [4, 3], width: 1 },
  label: { backgroundColor: t.axis, color: t.text, fontFamily: t.mono, fontSize: 11 },
})

type TipParam = { seriesName: string; value: number | null; color: string; axisValueLabel?: string; axisValue?: string }

function tipRows(params: TipParam[], fmt: (v: number) => string, title: string) {
  const rows = params
    .filter((p) => p.value != null)
    .map((p) => ({ ...p, v: typeof p.value === 'number' ? p.value : (p.value as unknown as { value: number }).value }))
    .sort((a, b) => b.v - a.v)
    .map(
      (p) =>
        `<div style="display:flex;justify-content:space-between;gap:18px;align-items:center;line-height:1.7">` +
        `<span style="color:#b3bdbb"><span style="display:inline-block;width:8px;height:2px;background:${p.color};margin-right:7px;vertical-align:middle"></span>${escapeHtml(p.seriesName)}</span>` +
        `<b style="font-weight:600">${fmt(p.v)}</b></div>`,
    )
    .join('')
  return `<div style="color:#869290;margin-bottom:4px">${title}</div>${rows}`
}

function escapeHtml(s: string) {
  return s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!)
}

/** ``years`` limits the view to the last N years (0 = everything). The page draws the legend. */
export function growthOption(r: BacktestResult, t: ChartTheme, log: boolean, years = 0): EChartsOption {
  const ccy = r.meta.base_currency as Currency
  const c = r.timeseries.contributed
  const hasContrib = c[c.length - 1] > c[0]
  const dates = r.timeseries.dates
  const last = dates[dates.length - 1]
  const from = years ? `${Number(last.slice(0, 4)) - years}${last.slice(4)}` : ''
  const start = Math.max(0, dates.findIndex((d) => d >= from))
  const series: object[] = r.series.map((s) => {
    const color = seriesColor(s, t)
    return {
      name: s.name,
      type: 'line',
      data: r.timeseries.values[s.key],
      showSymbol: false,
      symbolSize: 8,
      sampling: 'lttb',
      z: s.kind === 'portfolio' ? 3 : 2,
      lineStyle: { width: s.kind === 'portfolio' ? 2.5 : 1.5 },
      itemStyle: { color },
      areaStyle:
        s.key === 'p1'
          ? {
              color: {
                type: 'linear',
                x: 0,
                y: 0,
                x2: 0,
                y2: 1,
                colorStops: [
                  { offset: 0, color: color + '2e' },
                  { offset: 1, color: color + '00' },
                ],
              },
            }
          : undefined,
      emphasis: { focus: 'series' },
    }
  })
  if (hasContrib) {
    series.push({
      name: '투입 원금',
      type: 'line',
      step: 'end',
      data: c,
      showSymbol: false,
      lineStyle: { width: 1, type: [2, 3] },
      itemStyle: { color: t.neutral },
    })
  }
  return {
    ...base(t),
    grid: { left: 2, right: 56, top: 12, bottom: 28 },
    tooltip: {
      ...tooltip(t, crosshair(t)),
      formatter: (ps: TipParam[]) => tipRows(ps, (v) => money(v, ccy), ps[0]?.axisValueLabel ?? ''),
    },
    xAxis: timeAxis(t, dates, start),
    yAxis: yAxis(t, (v) => moneyShort(v, ccy), { type: log ? 'log' : 'value', scale: true }),
    // not user-zoomable: it would swallow page scrolling. The range buttons set the window.
    dataZoom: [{ type: 'inside', disabled: true, startValue: start, endValue: dates.length - 1 }],
    series,
  }
}

/** One series in front, filled; the others stay behind it as faint lines for reference. */
export function drawdownOption(r: BacktestResult, t: ChartTheme, focus: string): EChartsOption {
  return {
    ...base(t),
    grid: { left: 8, right: 56, top: 36, bottom: 28 },
    legend: legend(t),
    tooltip: {
      ...tooltip(t, crosshair(t)),
      formatter: (ps: TipParam[]) => tipRows(ps, (v) => pct(v), ps[0]?.axisValueLabel ?? ''),
    },
    xAxis: timeAxis(t, r.timeseries.dates),
    yAxis: yAxis(t, (v) => `${Math.round(v * 100)}%`, { max: 0 }),
    series: r.series.map((s) => ({
      name: s.name,
      type: 'line',
      data: r.timeseries.drawdowns[s.key],
      showSymbol: false,
      sampling: 'lttb',
      z: s.key === focus ? 3 : 2,
      lineStyle: { width: s.key === focus ? 1.8 : 1, opacity: s.key === focus ? 1 : 0.35 },
      itemStyle: { color: seriesColor(s, t) },
      areaStyle: s.key === focus ? { color: seriesColor(s, t) + '2e', origin: 'end' } : undefined,
      emphasis: { disabled: true },
    })),
  }
}

/** Annualised return of holding ``years`` years, by purchase month. */
export function rollingOption(r: BacktestResult, t: ChartTheme, years: string, focus: string): EChartsOption {
  const starts = r.series[0].rolling[years].starts
  return {
    ...base(t),
    grid: { left: 8, right: 48, top: 36, bottom: 28 },
    legend: legend(t),
    tooltip: {
      ...tooltip(t, crosshair(t)),
      formatter: (ps: TipParam[]) => tipRows(ps, (v) => pct(v, true), `${(ps[0]?.axisValue ?? '').replace('-', '.')} 매수, ${years}년 보유`),
    },
    xAxis: {
      ...xAxis(t, starts),
      axisLabel: {
        ...xAxis(t, starts).axisLabel,
        interval: (i: number, d: string) => (starts.length < 30 ? i % 3 === 0 : d.endsWith('-01')),
        formatter: (d: string) => (starts.length < 30 ? d.slice(2).replace('-', '.') : d.slice(0, 4)),
      },
    },
    yAxis: yAxis(t, (v) => `${Math.round(v * 100)}%`),
    series: r.series.map((s, i) => ({
      name: s.name,
      type: 'line',
      data: s.rolling[years].cagr,
      showSymbol: false,
      z: s.key === focus ? 3 : 2,
      lineStyle: { width: s.key === focus ? 2.2 : 1.4, opacity: s.key === focus ? 1 : 0.7 },
      itemStyle: { color: seriesColor(s, t) },
      emphasis: { disabled: true },
      // break-even
      ...(i === 0
        ? { markLine: { symbol: 'none', silent: true, label: { show: false }, lineStyle: { color: t.neutral, type: 'solid', width: 1 }, data: [{ yAxis: 0 }] } }
        : {}),
    })),
  }
}

function bar(v: number) {
  return { value: v, itemStyle: { borderRadius: v >= 0 ? [2, 2, 0, 0] : [0, 0, 2, 2] } }
}

const shadowPointer = { type: 'shadow', shadowStyle: { color: 'rgba(255,255,255,0.05)' } }

export function annualOption(r: BacktestResult, t: ChartTheme): EChartsOption {
  const years = Array.from(new Set(r.series.flatMap((s) => Object.keys(s.annual_returns)))).sort()
  return {
    ...base(t),
    grid: { left: 8, right: 48, top: 36, bottom: 28 },
    legend: legend(t),
    tooltip: {
      ...tooltip(t, shadowPointer),
      formatter: (ps: TipParam[]) => tipRows(ps, (v) => pct(v, true), `${ps[0]?.axisValue}`),
    },
    xAxis: xAxis(t, years, true),
    yAxis: yAxis(t, (v) => `${Math.round(v * 100)}%`),
    series: r.series.map((s) => ({
      name: s.name,
      type: 'bar',
      barGap: '10%',
      barCategoryGap: '30%',
      data: years.map((y) => (s.annual_returns[y] == null ? null : bar(s.annual_returns[y]))),
      itemStyle: { color: seriesColor(s, t) },
      emphasis: { focus: 'series' },
    })),
  }
}

export function dividendOption(r: BacktestResult, t: ChartTheme): EChartsOption {
  const ccy = r.meta.base_currency as Currency
  const ports = r.series.filter((s) => s.kind === 'portfolio')
  const years = Array.from(new Set(ports.flatMap((s) => Object.keys(s.dividends_by_year)))).sort()
  return {
    ...base(t),
    grid: { left: 8, right: 56, top: 36, bottom: 28 },
    legend: { ...legend(t), itemHeight: 8, itemWidth: 12 },
    tooltip: {
      ...tooltip(t, shadowPointer),
      formatter: (ps: TipParam[]) => tipRows(ps, (v) => money(v, ccy), `${ps[0]?.axisValue} 배당금`),
    },
    xAxis: xAxis(t, years, true),
    yAxis: yAxis(t, (v) => moneyShort(v, ccy)),
    series: ports.map((s) => ({
      name: s.name,
      type: 'bar',
      barGap: '10%',
      barCategoryGap: '32%',
      data: years.map((y) => bar(s.dividends_by_year[y] ?? 0)),
      itemStyle: { color: seriesColor(s, t) },
    })),
  }
}

/** Per-share dividend by year for one stock (split-adjusted, local currency). Single series: no legend. */
export function dpsOption(p: DividendProfile, ccy: Currency, color: string, t: ChartTheme): EChartsOption {
  const years = Object.keys(p.annual_dps).sort()
  const fmt = (v: number) => (ccy === 'KRW' ? `${Math.round(v).toLocaleString('ko-KR')}원` : `$${v.toFixed(2)}`)
  return {
    ...base(t),
    grid: { left: 8, right: 56, top: 16, bottom: 28 },
    tooltip: {
      ...tooltip(t, shadowPointer),
      formatter: (ps: TipParam[]) => {
        const y = String(ps[0]?.axisValue)
        const yld = p.annual_yield[y]
        return (
          `<div style="color:${t.textMuted};margin-bottom:4px">${y}년</div>` +
          `<div>주당 배당금 <b>${fmt(p.annual_dps[y] ?? 0)}</b></div>` +
          (yld != null ? `<div style="color:#b3bdbb">연말 주가 대비 <b style="color:${t.text}">${pct2(yld)}</b></div>` : '')
        )
      },
    },
    xAxis: xAxis(t, years, true),
    yAxis: yAxis(t, (v) => (ccy === 'KRW' ? moneyShort(v, ccy) : `$${v}`)),
    series: [
      {
        name: '주당 배당금',
        type: 'bar',
        barCategoryGap: '30%',
        data: years.map((y) => bar(p.annual_dps[y])),
        itemStyle: { color },
      },
    ],
  }
}

/** Company-level cash returned to shareholders per fiscal year, with net income for scale. */
export function payoutOption(f: Fundamentals, t: ChartTheme): EChartsOption {
  const ccy = (f.currency === 'KRW' ? 'KRW' : 'USD') as Currency
  const rows: { label: string; dividends_paid: number | null; buybacks: number | null; net_income: number | null }[] = [...(f.annual ?? [])]
    .sort((a, b) => a.year - b.year)
    .map((r) => ({ ...r, label: String(r.year) }))
  if (f.running && f.annual?.length) {
    const month = (d: string) => Number(d.slice(5))
    const year = Math.max(...f.annual.map((r) => r.year)) + 1
    rows.push({ ...f.running, label: `${year} (${month(f.running.from)}~${month(f.running.to)}월)` })
  }
  const years = rows.map((r) => r.label)
  const stack = (vals: (number | null)[], top: boolean) =>
    vals.map((v) => (v == null ? null : { value: v, itemStyle: { borderRadius: top ? [3, 3, 0, 0] : 0 } }))
  return {
    ...base(t),
    grid: { left: 8, right: 64, top: 36, bottom: 28 },
    legend: { ...legend(t), itemHeight: 8, itemWidth: 12 },
    tooltip: {
      ...tooltip(t, shadowPointer),
      formatter: (ps: TipParam[]) => {
        const label = String(ps[0]?.axisValue)
        return tipRows(ps, (v) => moneyShort(v, ccy), label.includes('월') ? label : `${label} 회계연도`)
      },
    },
    xAxis: xAxis(t, years, true),
    yAxis: yAxis(t, (v) => moneyShort(v, ccy)),
    series: [
      {
        name: '현금배당',
        type: 'bar',
        stack: 'ret',
        barWidth: '42%',
        data: stack(rows.map((r) => r.dividends_paid), false),
        itemStyle: { color: t.series[0], borderColor: t.surface, borderWidth: 1 },
      },
      {
        name: '자사주 매입',
        type: 'bar',
        stack: 'ret',
        data: stack(rows.map((r) => r.buybacks), true),
        itemStyle: { color: t.series[2], borderColor: t.surface, borderWidth: 1 },
      },
      {
        name: '순이익',
        type: 'line',
        data: rows.map((r) => r.net_income),
        symbol: 'circle',
        symbolSize: 8,
        lineStyle: { width: 2, type: [5, 4] },
        itemStyle: { color: t.neutral, borderColor: t.surface, borderWidth: 2 },
      },
    ],
  }
}

/** Shares outstanding per year (split-adjusted). Single series: no legend. */
export function sharesOption(f: Fundamentals, color: string, t: ChartTheme): EChartsOption {
  const entries = Object.entries(f.shares_by_year ?? {}).sort()
  const fmt = (v: number) =>
    v >= 1e8 ? `${(v / 1e8).toFixed(v >= 1e10 ? 0 : 1)}억 주` : `${Math.round(v / 1e4).toLocaleString('ko-KR')}만 주`
  return {
    ...base(t),
    grid: { left: 8, right: 72, top: 16, bottom: 28 },
    tooltip: {
      ...tooltip(t, crosshair(t)),
      formatter: (ps: TipParam[]) =>
        `<div style="color:${t.textMuted};margin-bottom:4px">${ps[0]?.axisValue}년 (연중 중앙값)</div><b>${fmt(Number(ps[0]?.value))}</b>`,
    },
    xAxis: xAxis(t, entries.map(([y]) => y)),
    yAxis: yAxis(t, fmt, { scale: true }),
    series: [
      {
        name: '발행주식 수',
        type: 'line',
        data: entries.map(([, v]) => v),
        symbol: 'circle',
        symbolSize: 8,
        lineStyle: { width: 2 },
        itemStyle: { color, borderColor: t.surface, borderWidth: 2 },
      },
    ],
  }
}

/** Dividend yield by year (annual dividends ÷ year-end price). Single series: no legend. */
export function yieldHistoryOption(p: DividendProfile, color: string, t: ChartTheme): EChartsOption {
  const years = Object.keys(p.annual_yield).sort()
  return {
    ...base(t),
    grid: { left: 8, right: 56, top: 16, bottom: 28 },
    tooltip: {
      ...tooltip(t, crosshair(t)),
      formatter: (ps: TipParam[]) =>
        `<div style="color:${t.textMuted};margin-bottom:4px">${ps[0]?.axisValue}년</div>연말 주가 대비 <b>${pct2(Number(ps[0]?.value))}</b>`,
    },
    xAxis: xAxis(t, years),
    yAxis: yAxis(t, (v) => `${(v * 100).toFixed(1)}%`, { scale: true }),
    series: [
      {
        name: '배당수익률',
        type: 'line',
        data: years.map((y) => p.annual_yield[y]),
        symbol: 'circle',
        symbolSize: 8,
        lineStyle: { width: 2 },
        itemStyle: { color, borderColor: t.surface, borderWidth: 2 },
        markLine:
          p.avg_yield_5y != null
            ? {
                symbol: 'none',
                silent: true,
                lineStyle: { color: t.neutral, type: [4, 4], width: 1 },
                label: { show: false },
                precision: 6, // the default rounds to 2 decimals, which drew 2.84% at 3%
                data: [{ yAxis: p.avg_yield_5y }],
              }
            : undefined,
      },
    ],
  }
}

/** A Korean company's yearly cash returned: dividends + buybacks stacked (KRW). */
export function krYearlyOption(rows: KrYear[], metricEnd: number, t: ChartTheme): EChartsOption {
  const years = rows.map((r) => (r.year > metricEnd ? `${r.year}*` : String(r.year)))
  const stack = (vals: number[], top: boolean) =>
    vals.map((v) => ({ value: v || null, itemStyle: { borderRadius: top ? [3, 3, 0, 0] : 0 } }))
  return {
    ...base(t),
    grid: { left: 8, right: 64, top: 36, bottom: 28 },
    legend: { ...legend(t), itemHeight: 8, itemWidth: 12 },
    tooltip: {
      ...tooltip(t, shadowPointer),
      formatter: (ps: TipParam[]) => tipRows(ps, (v) => moneyShort(v, 'KRW'), `${String(ps[0]?.axisValue).replace('*', '')}년`),
    },
    xAxis: xAxis(t, years, true),
    yAxis: yAxis(t, (v) => moneyShort(v, 'KRW')),
    series: [
      {
        name: '배당',
        type: 'bar',
        stack: 'ret',
        barWidth: '46%',
        data: stack(rows.map((r) => r.dividend), false),
        itemStyle: { color: t.series[0], borderColor: t.surface, borderWidth: 1 },
      },
      {
        name: '자사주 매입',
        type: 'bar',
        stack: 'ret',
        data: stack(rows.map((r) => r.buyback), true),
        itemStyle: { color: t.series[2], borderColor: t.surface, borderWidth: 1 },
      },
    ],
  }
}

/** Expected dividend income by calendar month (ex-date month), one stacked bar per stock. */
export function dividendCalendarOption(
  series: { name: string; values: number[] }[],
  t: ChartTheme,
): EChartsOption {
  const months = Array.from({ length: 12 }, (_, i) => `${i + 1}월`)
  const last = series.length - 1
  return {
    ...base(t),
    grid: { left: 8, right: 64, top: series.length > 1 ? 36 : 16, bottom: 28 },
    legend: series.length > 1 ? { ...legend(t), itemHeight: 8, itemWidth: 12 } : undefined,
    tooltip: {
      ...tooltip(t, shadowPointer),
      formatter: (ps: TipParam[]) => {
        const rows = ps.filter((p) => Number(p.value) > 0)
        const sum = rows.reduce((a, p) => a + Number(p.value), 0)
        return tipRows(rows, (v) => moneyShort(v, 'KRW'), `${ps[0]?.axisValue} · 합계 ${moneyShort(sum, 'KRW')}`)
      },
    },
    xAxis: xAxis(t, months, true),
    yAxis: yAxis(t, (v) => moneyShort(v, 'KRW')),
    series: series.map((s, i) => ({
      name: s.name,
      type: 'bar',
      stack: 'cal',
      barWidth: '52%',
      data: s.values.map((v) => ({ value: v || null, itemStyle: { borderRadius: i === last ? [3, 3, 0, 0] : 0 } })),
      itemStyle: { color: i < 8 ? t.series[i] : t.neutral, borderColor: t.surface, borderWidth: 1 },
    })),
  }
}

/** A company's ranking position per window (1 at the top). Single series: no legend. */
export function rankHistoryOption(points: KrRankPoint[], color: string, t: ChartTheme): EChartsOption {
  const labels = points.map((p) => `${String(p.start).slice(2)}~${String(p.end).slice(2)}`)
  const worst = Math.max(...points.map((p) => p.rank ?? 0), 5)
  return {
    ...base(t),
    grid: { left: 8, right: 52, top: 28, bottom: 28 },
    tooltip: {
      ...tooltip(t, crosshair(t)),
      formatter: (ps: TipParam[]) => {
        const p = points[(ps[0] as TipParam & { dataIndex?: number })?.dataIndex ?? 0]
        if (!p) return ''
        const body = p.rank ? `<b>${p.rank}위</b> / ${p.count}곳 · 스코어 ${((p.score ?? 0) * 100).toFixed(1)}` : '순위 밖 (환원 기록 없음)'
        return `${p.start}~${p.end}년 (점수 ${p.metric_end}년까지)<br/>${body}`
      },
    },
    xAxis: xAxis(t, labels, true),
    yAxis: yAxis(t, (v) => `${v}위`, { inverse: true, min: 1, max: Math.ceil(worst * 1.15), minInterval: 1 }),
    series: [
      {
        type: 'line',
        data: points.map((p) => p.rank),
        connectNulls: false,
        symbol: 'circle',
        symbolSize: 9,
        lineStyle: { width: 2, color },
        itemStyle: { color, borderColor: t.surface, borderWidth: 2 },
        label: { show: true, position: 'top', color: t.text, fontSize: 11, formatter: (p: { value: unknown }) => (p.value ? `${p.value}위` : '') },
      },
    ],
  }
}

const PBR_RANGE = [0.15, 20]
const ROE_RANGE = [-0.3, 0.4]
const clamp = (v: number, [lo, hi]: number[]) => Math.min(hi, Math.max(lo, v))

/**
 * Price against profitability: cheap to the left, profitable at the top. ``hits`` stand out, in the order of the
 * list, and the first ones are named. What lies beyond the axes sits on the edge; the tooltip has the real figure.
 */
export function screenMapOption(all: ScreenCompany[], hits: ScreenCompany[], limits: { pbr: number | null; roe: number | null }, t: ChartTheme): EChartsOption {
  const known = (c: ScreenCompany) => c.pbr != null && c.pbr > 0 && c.roe != null
  const chosen = new Set(hits.map((c) => c.code))
  const point = (c: ScreenCompany) => ({ id: c.symbol, value: [clamp(c.pbr!, PBR_RANGE), clamp(c.roe!, ROE_RANGE)], c })
  const shown = hits.filter(known)
  const named = new Set(shown.slice(0, 15).map((c) => c.symbol))
  const line = { color: t.neutral, type: [4, 3], width: 1 }
  const inside = (v: number | null, [lo, hi]: number[]) => v != null && v > lo && v < hi
  const axis = { axisLine: { show: false }, axisTick: { show: false }, splitLine: { lineStyle: { color: t.grid } } }
  const label = { color: t.textMuted, fontSize: 12, fontFamily: t.mono }
  const name = { nameTextStyle: { color: t.textMuted, fontSize: 13, fontFamily: t.mono } }
  return {
    ...base(t),
    grid: { left: 8, right: 56, top: 32, bottom: 48 },
    tooltip: {
      ...tooltip(t, {}),
      trigger: 'item',
      formatter: ({ data: { c } }: { data: { c: ScreenCompany } }) =>
        `<b>${escapeHtml(c.name)}</b>` +
        [['PBR', `${c.pbr!.toFixed(2)}배`], ['3년 ROE', pct(c.roe)], ['환원수익률', pct2(c.return_yield)], ['시가총액', moneyShort(c.market_cap, 'KRW')]]
          .map(([k, v]) => `<div style="display:flex;justify-content:space-between;gap:18px;line-height:1.7"><span style="color:#b3bdbb">${k}</span><b style="font-weight:600">${v}</b></div>`)
          .join(''),
    },
    xAxis: {
      type: 'log',
      min: PBR_RANGE[0],
      max: PBR_RANGE[1],
      name: 'PBR',
      nameLocation: 'middle',
      nameGap: 30,
      ...name,
      ...axis,
      splitLine: { show: false },
      axisLabel: { ...label, customValues: [0.2, 0.5, 1, 2, 5, 10, 20], formatter: (v: number) => `${v}배` },
    },
    yAxis: { type: 'value', position: 'right', min: ROE_RANGE[0], max: ROE_RANGE[1], interval: 0.1, name: '3년 ROE', ...name, ...axis, axisLabel: { ...label, formatter: (v: number) => `${Math.round(v * 100)}%` } },
    series: [
      {
        type: 'scatter',
        data: all.filter((c) => known(c) && !chosen.has(c.code)).map(point),
        symbolSize: 8,
        itemStyle: { color: t.neutral, opacity: 0.4 },
        markLine: {
          silent: true,
          symbol: 'none',
          label: { show: false },
          lineStyle: line,
          data: [
            ...(inside(limits.pbr, PBR_RANGE) ? [{ xAxis: limits.pbr! }] : []),
            ...(inside(limits.roe, ROE_RANGE) ? [{ yAxis: limits.roe! }] : []),
          ],
        },
      },
      {
        type: 'scatter',
        data: shown.map((c) => ({ ...point(c), label: { show: named.has(c.symbol) } })),
        symbolSize: 10,
        z: 3,
        itemStyle: { color: t.series[0], opacity: 1, borderColor: t.surface, borderWidth: 1.5 },
        label: { position: 'right', color: t.text, fontSize: 12, fontFamily: t.mono, formatter: (p: { data: { c: ScreenCompany } }) => p.data.c.name },
        labelLayout: { hideOverlap: true },
      },
    ],
  }
}

/** Leaves out series without any value (banks report no gross margin), so the legend only names what is drawn. */
const drawn = <T extends { data: unknown[] }>(series: T[], value: (d: T['data'][number]) => unknown = (d) => d) =>
  series.filter((s) => s.data.some((d) => value(d) != null))

/** Profitability by fiscal year: ROE, gross and operating margin (%). */
export function qualityOption(rows: ValueYear[], t: ChartTheme): EChartsOption {
  const years = rows.map((r) => String(r.year))
  const line = (name: string, vals: (number | null)[], i: number) => ({
    name,
    type: 'line' as const,
    data: vals,
    symbol: 'circle',
    symbolSize: 8,
    connectNulls: true,
    lineStyle: { width: 2, color: t.series[i] },
    itemStyle: { color: t.series[i], borderColor: t.surface, borderWidth: 2 },
  })
  return {
    ...base(t),
    grid: { left: 8, right: 56, top: 36, bottom: 28 },
    legend: { ...legend(t), itemHeight: 8, itemWidth: 12 },
    tooltip: {
      ...tooltip(t, crosshair(t)),
      formatter: (ps: TipParam[]) => tipRows(ps, (v) => pct(v), `${ps[0]?.axisValue} 회계연도`),
    },
    xAxis: xAxis(t, years, true),
    yAxis: yAxis(t, (v) => `${Math.round(v * 100)}%`),
    series: drawn([
      line('ROE', rows.map((r) => r.roe), 0),
      line('매출총이익률', rows.map((r) => r.gross_margin), 1),
      line('영업이익률', rows.map((r) => r.operating_margin), 2),
    ]),
  }
}

/** Net income vs owner earnings (net income + D&A - capex) by fiscal year. */
export function ownerEarningsOption(rows: ValueYear[], ccy: Currency, t: ChartTheme): EChartsOption {
  const years = rows.map((r) => String(r.year))
  const bar = (name: string, vals: (number | null)[], i: number) => ({
    name,
    type: 'bar' as const,
    barGap: '12%',
    barMaxWidth: 28,
    data: vals.map((v) => ({ value: v, itemStyle: { borderRadius: (v ?? 0) >= 0 ? [3, 3, 0, 0] : [0, 0, 3, 3] } })),
    itemStyle: { color: t.series[i] },
  })
  return {
    ...base(t),
    grid: { left: 8, right: 64, top: 36, bottom: 28 },
    legend: { ...legend(t), itemHeight: 8, itemWidth: 12 },
    tooltip: {
      ...tooltip(t, shadowPointer),
      formatter: (ps: TipParam[]) => tipRows(ps, (v) => moneyShort(v, ccy), `${ps[0]?.axisValue} 회계연도`),
    },
    xAxis: xAxis(t, years, true),
    yAxis: yAxis(t, (v) => moneyShort(v, ccy)),
    series: drawn(
      [bar('순이익', rows.map((r) => r.net_income), 0), bar('오너 어닝', rows.map((r) => r.owner_earnings), 3)],
      (d) => (d as { value: number | null }).value,
    ),
  }
}

/** Shareholders' value after a corporate split vs KOSPI, 100 = last close before the announcement. */
export function splitOption(c: SplitCase, t: ChartTheme): EChartsOption {
  const line = (name: string, data: number[], color: string, mark = false) => ({
    name,
    type: 'line' as const,
    data,
    showSymbol: false,
    lineStyle: { width: 2, color },
    itemStyle: { color },
    ...(mark && c.listed
      ? {
          markLine: {
            symbol: 'none',
            silent: true,
            lineStyle: { color: t.textMuted, type: [4, 3], width: 1 },
            label: { formatter: '신설회사 상장', color: t.textMuted, fontSize: 11, fontFamily: t.mono, position: 'end', rotate: 0 },
            data: [{ xAxis: c.chart.dates.find((d) => d >= c.listed!) }],
          },
        }
      : {}),
  })
  return {
    ...base(t),
    grid: { left: 8, right: 44, top: 36, bottom: 28 },
    legend: legend(t),
    tooltip: {
      ...tooltip(t, crosshair(t)),
      formatter: (ps: TipParam[]) => tipRows(ps, (v) => v.toFixed(1), String(ps[0]?.axisValue ?? '')),
    },
    xAxis: timeAxis(t, c.chart.dates),
    yAxis: yAxis(t, (v) => String(Math.round(v)), { scale: true }),
    series: [
      line(c.kind === 'spinoff' ? '받은 주식까지 합친 가치' : `${c.parent_name} 주가`, c.chart.holder, t.series[0], true),
      line('코스피', c.chart.kospi, t.series[3]),
    ],
  }
}

/** Discounts to the listed stakes over the same three years for all; the picked company stands out. */
export function discountOption(rows: Discount[], focus: string | null, t: ChartTheme): EChartsOption {
  const dates = [...new Set(rows.flatMap((r) => r.dates))].sort()
  const first = dates[dates.length - 1].replace(/^\d+/, (y) => String(Number(y) - 3))
  // every group on the same three years: a short history leaves the left side empty
  while (dates[0] > first) {
    const d = new Date(`${dates[0]}T00:00:00Z`)
    d.setUTCDate(d.getUTCDate() - 7)
    dates.unshift(d.toISOString().slice(0, 10))
  }
  const all = rows.flatMap((r) => r.discount)
  const half = (d: string) => `${d.slice(0, 4)}${d.slice(5, 7) < '07' ? '.01' : '.07'}`
  const x = timeAxis(t, dates)
  return {
    ...base(t),
    grid: { left: 8, right: 176, top: 12, bottom: 28 },
    tooltip: {
      ...tooltip(t, { type: 'line', lineStyle: { color: t.neutral, type: [4, 3], width: 1 } }),
      formatter: (ps: TipParam[]) => {
        const day = String(ps[0]?.axisValue ?? '')
        const began = rows.filter((r) => r.since && r.since !== 'listed' && r.start === day).map((r) => (r.since === 'split' ? `${r.name} 인적분할 뒤` : r.since === 'stakes' ? `${r.name} 지분 대량 취득 뒤` : `${r.since} 상장`))
        return tipRows(ps, (v) => (v < 0 ? `할증 ${pct(-v)}` : pct(v)), [day, ...began].map(escapeHtml).join(', '))
      },
    },
    xAxis: { ...x, axisLabel: { ...x.axisLabel, interval: (i: number, d: string) => i > 0 && half(d) !== half(dates[i - 1]), formatter: half } },
    yAxis: {
      ...yAxis(t, (v) => `${Math.round(v * 100)}%`, {
        min: Math.max(-0.4, Math.floor(Math.min(0, ...all) * 5) / 5),
        max: Math.min(1, Math.ceil(Math.max(...all) * 5) / 5),
        interval: 0.2,
      }),
      position: 'left',
    },
    series: rows.map((r) => {
      const at = new Map(r.dates.map((d, i) => [d, r.discount[i]]))
      const on = r.code === focus
      const color = on ? t.series[0] : t.neutral
      return {
        name: r.name,
        type: 'line',
        // one point at the start where the history is cut short
        data: dates.map((d) => ({ value: at.get(d) ?? null, id: r.code, symbolSize: r.since && d === r.start ? 6 : 0 })),
        symbol: 'circle',
        showSymbol: true,
        showAllSymbol: true,
        connectNulls: true,
        clip: true,
        triggerLineEvent: true,
        z: on ? 3 : 2,
        lineStyle: { width: on ? 2.5 : 1.5, color, opacity: on ? 1 : 0.7 },
        itemStyle: { color },
        emphasis: { disabled: true },
        endLabel: {
          show: true,
          distance: 10,
          color: on ? t.text : t.textMuted,
          fontFamily: t.mono,
          fontSize: 12,
          formatter: `${r.name} ${r.now < 0 ? `할증 ${pct(-r.now)}` : pct(r.now)}`,
        },
        labelLayout: { moveOverlap: 'shiftY' },
      }
    }),
  }
}
