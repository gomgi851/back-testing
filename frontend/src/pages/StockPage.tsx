import { useEffect, useMemo, useRef, useState } from 'react'
import {
  fetchKrCancelOne,
  fetchKrTreasuryOne,
  type OwnShares,
  fetchKrValueupOne,
  type KrValueupOne,
  fetchKrCompany,
  fetchKrRisk,
  fetchKrScreen,
  fetchValue,
  screenStuck,
  type KrCancelOne,
  type KrFilings,
  type KrRisk,
  type KrScreen,
  type KrYear,
  type ScreenCompany,
  type ValueReport,
} from '../api'
import { krYearlyOption, ownerEarningsOption, qualityOption } from '../charts'
import EChart from '../components/EChart'
import { heldText } from '../components/OwnShares'
import { Panel } from '../components/Panel'
import { tagOf } from '../components/StockPicker'
import SymbolSearch from '../components/SymbolSearch'
import { moneyShort, pct, pct2 } from '../format'
import { navigate, onNavigate, sendToBacktest } from '../router'
import type { ChartTheme } from '../theme'
import { Decisions } from './CancelPage'
import { PlanText, kindUrl, targetText, times as pbrText } from './ValueupPage'
import './stock.css'

const STORE = 'backtest.stock.v1'
const DEFAULT = '005930.KS'
const YEARS = 6
const SYMBOL = /^[0-9A-Z.^=-]{1,15}$/

function fromUrl(): string | null {
  const s = new URLSearchParams(location.search).get('s')?.toUpperCase()
  if (!s || !SYMBOL.test(s)) return null
  return /^\d[0-9A-Z]{5}$/.test(s) ? `${s}.KS` : s // a bare Korean code; corrected below if it is on KOSDAQ
}
function saved(): string {
  try {
    const s = localStorage.getItem(STORE)
    return s && SYMBOL.test(s) ? s : DEFAULT
  } catch {
    return DEFAULT
  }
}

type Part<T> = { data: T | null; error: string | null }

/** One part of the page. Parts load on their own, so a failing source leaves the others alone.
 *  ``again`` says how long to wait before asking once more; a failure then keeps what is shown. */
function usePart<T>(key: string | null, load: (signal: AbortSignal) => Promise<T>, again?: (v: T) => number | null): Part<T> {
  const [state, setState] = useState<Part<T> & { key: string | null }>({ key: null, data: null, error: null })
  useEffect(() => {
    if (!key) return
    const ctl = new AbortController()
    let timer: number | undefined
    const run = () =>
      load(ctl.signal)
        .then((data) => {
          setState({ key, data, error: null })
          const wait = again?.(data)
          if (wait) timer = window.setTimeout(run, wait)
        })
        .catch((e) => {
          if ((e as Error).name === 'AbortError') return
          const error = (e as Error).message || '불러오지 못했어요.'
          setState((s) => (s.key === key && s.data != null ? s : { key, data: null, error }))
          if (again) timer = window.setTimeout(run, 15_000)
        })
    run()
    return () => {
      ctl.abort()
      window.clearTimeout(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  return state.key === key ? state : { data: null, error: null }
}

const again = (r: KrScreen) => (r.status === 'loading' ? (screenStuck(r) ? 15_000 : 2000) : r.refreshing ? 15_000 : null)
const cancelAgain = (r: KrCancelOne) => (r.status === 'loading' ? 15_000 : r.company?.pending ? (r.refreshing ? 60_000 : 300_000) : null)
const planAgain = (r: KrValueupOne) =>
  r.status === 'loading' ? 15_000 : r.covered && (!r.complete || r.company?.pending || (r.company?.cancel && !r.company.cancel.after)) ? (r.refreshing ? 60_000 : 300_000) : null
const filingsAgain = (r: KrFilings) => (r.status === 'loading' ? (r.error ? 15_000 : 3000) : null)

export default function StockPage({ active, t }: { active: boolean; t: ChartTheme }) {
  const [symbol, setSymbol] = useState(() => (active && fromUrl()) || saved())
  const [picked, setPicked] = useState<Record<string, string>>({})

  const shown = useRef(symbol)
  shown.current = symbol
  // the address decides which company is shown, so that back and forward work
  useEffect(() => {
    if (!active) return
    const read = () => {
      if (!location.pathname.startsWith('/stock')) return
      const s = fromUrl()
      if (s) setSymbol(s)
      else history.replaceState(null, '', `/stock?s=${shown.current}`)
    }
    read()
    return onNavigate(read)
  }, [active])
  useEffect(() => {
    try {
      localStorage.setItem(STORE, symbol)
    } catch {
      /* storage unavailable */
    }
  }, [symbol])

  const code = /^(\w{6})\.(KS|KQ)$/.exec(symbol)?.[1] ?? null
  const end = new Date().getFullYear()
  const screen = usePart(active ? 'screen' : null, fetchKrScreen, again)
  const report = usePart<ValueReport | undefined>(active ? symbol : null, (s) => fetchValue([symbol], s).then((r) => r[symbol]))
  const risk = usePart<KrRisk | undefined>(active && code ? symbol : null, (s) => fetchKrRisk([symbol], s).then((r) => r[symbol]))
  const events = usePart(active && code ? symbol : null, (s) => fetchKrCompany(code!, end - YEARS + 1, end, s), filingsAgain)

  const cancel = usePart(active && code ? symbol : null, (s) => fetchKrCancelOne(code!, s), cancelAgain)

  const held = usePart(active && code ? symbol : null, (s) => fetchKrTreasuryOne(code!, s), (r) => (r.status === 'loading' ? 15_000 : r.refreshing ? 60_000 : null))

  const plan = usePart(active && code ? symbol : null, (s) => fetchKrValueupOne(code!, s), planAgain)

  const ready = screen.data?.status === 'ready' ? screen.data : null
  const row = ready?.companies.find((c) => c.symbol === symbol)
  const r = report.data
  // the ratios and filings are those of the company, so a preferred share points to the common one
  const common = code && !code.endsWith('0') ? ready?.companies.find((c) => c.code === `${code.slice(0, 5)}0`) : undefined
  const listed = code && !row ? ready?.companies.find((c) => c.code === code) : undefined
  useEffect(() => {
    if (!active || !listed || listed.symbol === symbol) return
    setSymbol(listed.symbol)
    history.replaceState(null, '', `/stock?s=${listed.symbol}`)
  }, [active, listed, symbol])
  const name = row?.name ?? (common && `${common.name} 우선주`) ?? picked[symbol] ?? r?.name ?? symbol.replace(/\.(KS|KQ)$/, '')

  return (
    <div className="page">
      <header className="stock-head">
        <div>
          <h1>{name}</h1>
          <p className="muted">
            {[symbol.replace(/\.(KS|KQ)$/, ''), tagOf(symbol), row && `시가총액 ${moneyShort(row.market_cap, 'KRW')}`, r?.industry].filter(Boolean).join(', ')}
          </p>
        </div>
        <div className="stock-actions">
          <SymbolSearch
            exclude={[symbol]}
            onPick={(s) => {
              setPicked((p) => ({ ...p, [s.symbol]: s.alias || s.name }))
              navigate('/stock', `?s=${s.symbol}`)
            }}
          />
          {!code && (
            <button type="button" className="ghost-btn" onClick={() => navigate('/buyback', `?add=${symbol}`)}>
              주주환원
            </button>
          )}
          <button type="button" className="ghost-btn" onClick={() => navigate('/value', `?add=${symbol}`)}>
            다른 종목과 비교
          </button>
          <button type="button" className="ghost-btn" onClick={() => sendToBacktest({ name, assets: [{ symbol, name, tag: tagOf(symbol) }] })}>
            백테스트
          </button>
        </div>
      </header>

      {common ? (
        <div className="panel empty-panel">
          <button type="button" className="ghost-btn" onClick={() => navigate('/stock', `?s=${common.symbol}`)}>
            보통주 {common.name} 분석 보기
          </button>
        </div>
      ) : (
        <>
          <div className={`stock-top ${code ? '' : 'one'}`}>
            <Standing
              row={row}
              all={ready}
              state={!code || ready ? 'done' : screen.error || (screen.data && screenStuck(screen.data)) ? 'failed' : 'loading'}
              report={r ?? null}
              korean={!!code}
            />
            {code && <Structure part={risk} />}
          </div>

          {code && <Returns part={events} cancel={cancel.data} held={held.data?.status === 'ready' ? held.data.company : null} end={end} name={name} t={t} />}
          {code && <Promised data={plan.data} />}
          <Business part={report} name={name} t={t} />
        </>
      )}
    </div>
  )
}

type Metric = 'pbr' | 'per' | 'roe' | 'return_yield'
const times = (v: number) => `${v.toFixed(2)}배`
const METRICS: { key: Metric; label: string; show: (v: number) => string; low: boolean }[] = [
  { key: 'pbr', label: 'PBR', show: times, low: true },
  { key: 'per', label: 'PER', show: (v) => `${v.toFixed(1)}배`, low: true },
  { key: 'roe', label: '3년 ROE', show: (v) => pct(v), low: false },
  { key: 'return_yield', label: '환원수익률', show: (v) => pct2(v), low: false },
]

/** Where the company stands among all others, one line per figure. */
function Standing({
  row,
  all,
  state,
  report,
  korean,
}: {
  row: ScreenCompany | undefined
  all: Extract<KrScreen, { status: 'ready' }> | null
  state: 'loading' | 'failed' | 'done'
  report: ValueReport | null
  korean: boolean
}) {
  if (!row || !all) {
    const by = Object.fromEntries((report?.checks ?? []).map((c) => [c.key, c.value]))
    const v = report?.valuation
    const plain: [string, string][] = [
      ['PBR', v?.pb != null ? times(v.pb) : '–'],
      ['평균 ROE', pct(by.roe ?? null)],
      ['PER', v?.pe != null ? `${v.pe.toFixed(1)}배` : '–'],
    ]
    return (
      <section className="stock-standing" aria-label="가격과 수익성">
        {state === 'loading' ? (
          <p className="muted">불러오는 중…</p>
        ) : (
          <>
            {plain.map(([label, value]) => (
              <div key={label} className="stand plain">
                <span className="stand-label">{label}</span>
                <strong>{value}</strong>
              </div>
            ))}
            {korean && (
              <p className="muted small">
                {state === 'failed'
                  ? '다른 회사와 비교할 자료를 받지 못했어요. 잠시 뒤 다시 받아요.'
                  : '시가총액 5,000억 원 이상 기업과의 비교에는 들어 있지 않아요.'}
              </p>
            )}
          </>
        )}
      </section>
    )
  }
  return (
    <section className="stock-standing" aria-label="다른 상장사와 비교한 위치">
      {METRICS.map((m) => (
        <Strip key={m.key} m={m} value={row[m.key]} none={m.key === 'per' && (row.roe_recent ?? 0) < 0 ? '적자' : '값 없음'} all={all.companies} />
      ))}
    </section>
  )
}

function Strip({ m, value, none, all }: { m: (typeof METRICS)[number]; value: number | null; none: string; all: ScreenCompany[] }) {
  const values = useMemo(() => all.flatMap((c) => c[m.key] ?? []).sort((a, b) => a - b), [all, m.key])
  if (!values.length) return null
  const at = (q: number) => values[Math.round((values.length - 1) * q)]
  // the few extreme companies would squeeze everyone else together, so they sit at the edge
  const lo = at(0.02)
  const hi = at(0.95)
  const x = (v: number) => (hi > lo ? Math.min(100, Math.max(0, ((v - lo) / (hi - lo)) * 100)) : 50)
  const middle = (values[(values.length - 1) >> 1] + values[values.length >> 1]) / 2
  const place = value == null ? 0 : 1 + values.filter((v) => (m.low ? v < value : v > value)).length
  return (
    <div className="stand">
      <span className="stand-label">{m.label}</span>
      <strong>{value == null ? '–' : m.show(value)}</strong>
      <div className="stand-strip">
        <svg viewBox="0 0 100 24" preserveAspectRatio="none" aria-hidden>
          <path d={values.map((v) => `M${x(v).toFixed(2)} 5V19`).join('')} />
        </svg>
        {value != null && <i style={{ left: `${x(value)}%` }} />}
        <span className="stand-mid" style={{ left: `${x(middle)}%` }}>
          중간 {m.show(middle)}
        </span>
      </div>
      <span className="stand-place">
        {value == null ? (
          none
        ) : (
          <>
            {m.low ? '낮은' : '높은'} 순 <b>{place}</b> / {values.length}
          </>
        )}
      </span>
    </div>
  )
}

const RISK_ORDER = { warn: 0, unknown: 1, ok: 2 }

function Structure({ part }: { part: Part<KrRisk | undefined> }) {
  const risk = part.data
  const signals = [...(risk?.signals ?? [])].sort((a, b) => RISK_ORDER[a.status] - RISK_ORDER[b.status])
  const warns = signals.filter((s) => s.status === 'warn').length
  return (
    <section className="stock-structure">
      <div className="sub-chart-head">
        <h2>
          {!risk
            ? '구조'
            : warns
              ? `구조에서 확인할 점 ${warns}개`
              : !signals.length
                ? '구조 자료 없음'
                : signals.some((s) => s.status === 'unknown')
                  ? '구조에서 아직 확인 못 한 공시가 있어요'
                  : risk.group
                  ? '구조에서 확인할 점 없음'
                  : '구조는 일부만 점검'}
        </h2>
        {risk?.group && (
          <button type="button" className="ghost-btn sm" onClick={() => navigate('/groups', `?g=${risk.group}`)}>
            {risk.group_name} 지분 구조
          </button>
        )}
      </div>
      {part.error ? (
        <p className="muted">{part.error}</p>
      ) : !risk ? (
        <p className="muted">{part.data === null ? '불러오는 중…' : '지분 자료가 없어요.'}</p>
      ) : (
        signals.map((s) => (
          <details key={s.key} className={`stock-signal ${s.status}`}>
            <summary>
              <span>{s.title}</span>
              <b>{s.value}</b>
            </summary>
            <p>{s.why}</p>
          </details>
        ))
      )}
    </section>
  )
}

function Returns({
  part,
  cancel,
  held,
  end,
  name,
  t,
}: {
  part: Part<KrFilings>
  cancel: KrCancelOne | null
  held: OwnShares | null
  end: number
  name: string
  t: ChartTheme
}) {
  const own = cancel?.status === 'ready' ? cancel.company : null
  const loaded = part.data
  const ev = loaded?.status === 'ready' ? loaded : null
  const rows = useMemo<KrYear[]>(() => {
    if (!ev) return []
    return Array.from({ length: YEARS }, (_, i) => {
      const year = end - YEARS + 1 + i
      const buyback = ev.treasury.filter((e) => Number(e.date.slice(0, 4)) === year).reduce((a, e) => a + e.amount, 0)
      const dividend = ev.dividends.filter((d) => d.year === year).reduce((a, d) => a + d.total, 0)
      return { year, buyback, dividend, total: buyback + dividend }
    })
  }, [ev, end])
  const option = useMemo(() => krYearlyOption(rows, end - 1, t), [rows, end, t])
  const empty = ev && !ev.treasury.length && !ev.dividends.length
  return (
    <Panel
      title="주주환원"
      note={`배당은 사업연도, 자사주는 공시한 해를 기준으로 묶었어요. 위의 환원수익률은 최근 3개 사업연도에 돌려준 금액의 평균 ÷ 현재 시가총액(자사주 제외, 우선주 포함. 자사주를 상한만 알면 빼지 않음)이에요. *가 붙은 ${end}년은 아직 끝나지 않은 해예요. 사들인 자사주가 모두 소각된 것은 아니고, 소각 결정도 완료를 뜻하지는 않아요. KIND에 배당이 빠진 해는 주당 배당만 네이버 금액으로 적고 차트에서는 뺐어요.`}
    >
      {part.error ? (
        <p className="muted">{part.error}</p>
      ) : !ev ? (
        <p className="muted chart-wait">
          {loaded?.error ? '공시 자료를 받지 못했어요. 잠시 뒤 다시 받아요.' : loaded ? '공시 자료를 모으는 중…' : '불러오는 중…'}
        </p>
      ) : empty ? (
        <p className="muted">KIND에 최근 {YEARS}년의 배당·자사주 자료가 없어요.</p>
      ) : (
        <div className="stock-returns">
          <EChart option={option} height={330} ariaLabel={`${name} 연도별 배당과 자사주 매입`} />
          <div className="table-wrap">
            <table className="tbl ledger">
              <thead>
                <tr>
                  <th scope="col">연도</th>
                  <th scope="col">주당 배당</th>
                  <th scope="col">배당성향</th>
                  <th scope="col">시가배당률</th>
                  <th scope="col">자사주</th>
                </tr>
              </thead>
              <tbody>
                {[...rows].reverse().map(({ year, buyback }) => {
                  const d = ev.dividends.find((x) => x.year === year)
                  const dps = d?.dps ?? ev.dps?.[year]
                  return (
                    <tr key={year}>
                      <td>
                        {year}
                        {year === end && '*'}
                      </td>
                      <td>{dps ? `${dps.toLocaleString('ko-KR')}원` : '–'}</td>
                      <td>{d?.payout == null ? '–' : d.payout < 0 ? '적자' : `${d.payout.toFixed(1)}%`}</td>
                      <td>{d?.yield != null ? `${d.yield.toFixed(2)}%` : '–'}</td>
                      <td>{buyback ? moneyShort(buyback, 'KRW') : '–'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {held && (
        <p className="stock-filings">
          보유 자사주 {heldText(held)}
          {!!held.decided && `, 소각 결정 ${pct2(held.decided)}`}
          {held.checking ? ' (소각 결정분 확인 중)' : held.undecided != null && `, 결정 없음 ${pct2(held.undecided)}`}
        </p>
      )}
      {own && own.events.length > 0 && (
        <details className="stock-filings" key={`${name} cancel`}>
          <summary>
            소각 결정 {own.events.length}건
            {own.preferred_only ? ', 우선주만' : own.ratio != null && `, 발행주식의 ${pct2(own.ratio)}`}
            {own.pending && ' (공시 확인 중)'}
          </summary>
          <div className="table-wrap">
            <Decisions c={own} />
          </div>
        </details>
      )}
      {own && !own.events.length && own.pending && <p className="stock-filings muted">소각 공시 확인 중</p>}
      {own && !own.events.length && !own.pending && own.bought > 0 && (
        <p className="stock-filings flag-warn">
          {cancel?.status === 'ready' && cancel.since}년부터 자사주 {moneyShort(own.bought, 'KRW')} 매입, 보통주 소각 결정 없음
        </p>
      )}
      {ev && ev.treasury.length > 0 && (
        <details className="stock-filings" key={name}>
          <summary>자사주 취득 공시 {ev.treasury.length}건</summary>
          <div className="table-wrap short">
            <table className="tbl ledger">
              <thead>
                <tr>
                  <th scope="col">공시일</th>
                  <th scope="col">취득 기간</th>
                  <th scope="col">방식</th>
                  <th scope="col">취득 주식</th>
                  <th scope="col">취득액</th>
                  <th scope="col">계획 대비</th>
                </tr>
              </thead>
              <tbody>
                {ev.treasury.map((e, i) => (
                  <tr key={i}>
                    <td>{e.date}</td>
                    <td>{e.period}</td>
                    <td>{e.method}</td>
                    <td>{e.executed_shares.toLocaleString('ko-KR')}주</td>
                    <td>{moneyShort(e.amount, 'KRW')}</td>
                    <td>{e.executed_ratio != null ? `${e.executed_ratio.toFixed(0)}%` : '–'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </Panel>
  )
}

/** What the company set out to do in its value-up plan, next to the last reported years. */
function Promised({ data }: { data: KrValueupOne | null }) {
  const c = data?.status === 'ready' ? data.company : null
  if (data?.status !== 'ready' || !data.covered) return null
  const years = c?.years ?? []
  const aims = c?.targets ?? []
  return (
    <Panel
      title="밸류업 약속"
      aside={
        c?.filing && (
          <span className="panel-aside">
            {c.pending && '새 공시 확인 중, '}
            <a href={kindUrl(c.filing.id)} target="_blank" rel="noreferrer">
              {c.filing.day} 공시{c.filing.corrected && ` (${c.filing.corrected} 정정)`} 원문
            </a>
          </span>
        )
      }
      note="기업가치 제고 계획 공시 본문에서 숫자로 적힌 목표를 자동으로 읽었어요. 뜻이 분명하지 않은 문장과 첨부 파일에만 있는 목표는 빠져요. 실적은 연결 지배주주 기준이고, 주주환원율은 (배당 + 자사주 매입) ÷ 순이익이에요. 별도, 누적, 여러 해 평균 같은 기준이 붙은 목표는 실적과 바로 견주면 안 돼요."
    >
      {!c ? (
        <p className="muted">{data.complete ? '공시 없음' : '공시 확인 중'}</p>
      ) : !c.filing ? (
        <p className="muted">공시 확인 중</p>
      ) : (
        <>
          {aims.length ? (
            <div className="table-wrap">
              <table className="tbl ledger">
                <thead>
                  <tr>
                    <th scope="col">지표</th>
                    <th scope="col">목표</th>
                    <th scope="col">시점</th>
                    {years.map((y) => (
                      <th key={y.year} scope="col">{y.year}</th>
                    ))}
                    {aims.some((a) => a.metric === 'pbr') && <th scope="col">현재</th>}
                  </tr>
                </thead>
                <tbody>
                  {aims.map((t, i) => (
                    <tr key={i}>
                      <td>{{ roe: 'ROE', payout: '배당성향', return: '주주환원율', pbr: 'PBR' }[t.metric]}</td>
                      <td className="em">
                        {targetText(t)}
                        {t.basis && <small className="flag-warn"> {t.basis}</small>}
                      </td>
                      <td>{t.year ?? '–'}</td>
                      {years.map((y) => (
                        <td key={y.year}>{t.metric === 'pbr' ? '–' : t.metric !== 'roe' && y.loss ? '적자' : pct(y[t.metric])}</td>
                      ))}
                      {aims.some((a) => a.metric === 'pbr') && <td>{t.metric === 'pbr' ? pbrText(c.pbr) : '–'}</td>}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="muted">본문에서 읽은 숫자 목표 없음</p>
          )}
          {c.cancel && (
            <p className="stock-filings">
              자사주 소각: {c.cancel.quote} <span className="muted">{c.cancel.since} 계획 뒤 소각 결정 {!c.cancel.after ? '확인 중' : c.cancel.after.count ? `${c.cancel.after.count}건, 발행주식의 ${pct2(c.cancel.after.ratio)}` : '없음'}</span>
            </p>
          )}
          <details className="stock-filings" key={c.code}>
            <summary>공시 본문</summary>
            <PlanText c={c} />
          </details>
        </>
      )}
    </Panel>
  )
}

function Business({ part, name, t }: { part: Part<ValueReport | undefined>; name: string; t: ChartTheme }) {
  const r = part.data
  const rows = r?.annual
  const ccy = r?.currency === 'KRW' ? 'KRW' : 'USD'
  const quality = useMemo(() => (rows?.length ? qualityOption(rows, t) : null), [rows, t])
  const earnings = useMemo(() => (rows?.length ? ownerEarningsOption(rows, ccy, t) : null), [rows, ccy, t])
  return (
    <Panel title="사업" note="오너 어닝은 순이익 + 감가상각 − 설비투자예요. 재무제표는 Yahoo Finance 연간 자료예요.">
      {part.error ? (
        <p className="muted">{part.error}</p>
      ) : !quality || !earnings ? (
        <p className="muted chart-wait">{part.data === null ? '불러오는 중…' : (r?.reason ?? '재무제표가 없어요.')}</p>
      ) : (
        <div className="sub-chart-grid first">
          <div className="sub-chart">
            <div className="sub-chart-head">
              <h4>수익성</h4>
            </div>
            <EChart option={quality} height={240} ariaLabel={`${name} ROE와 이익률`} />
          </div>
          <div className="sub-chart">
            <div className="sub-chart-head">
              <h4>순이익과 오너 어닝</h4>
            </div>
            <EChart option={earnings} height={240} ariaLabel={`${name} 순이익과 오너 어닝`} />
          </div>
        </div>
      )}
    </Panel>
  )
}
