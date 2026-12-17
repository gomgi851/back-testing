import { Fragment, useEffect, useMemo, useState } from 'react'
import {
  fetchKrCompany,
  fetchKrHistory,
  fetchKrRanking,
  type KrCompany,
  type KrDividendRow,
  type KrMarket,
  type KrRankPoint,
  type KrRanking,
  type KrTreasuryEvent,
} from '../api'
import { krYearlyOption, rankHistoryOption } from '../charts'
import EChart from '../components/EChart'
import { Panel } from '../components/Panel'
import { moneyKo, moneyShort, pct } from '../format'
import { navigate, sendToBacktest } from '../router'
import type { ChartTheme } from '../theme'

const THIS_YEAR = new Date().getFullYear()
const FIRST_YEAR = 2010
const PAGE = 50
const STORE = 'backtest.ranking.v1'

type MarketSel = 'all' | KrMarket
type SortKey = 'score' | 'total' | 'buyback' | 'dividend' | 'avg_tsy' | 'buyback_share' | 'market_cap'

const SORTS: [SortKey, string][] = [
  ['score', '주주환원스코어'],
  ['avg_tsy', '평균 환원수익률'],
  ['total', '총 환원액'],
  ['buyback', '자사주 매입액'],
  ['dividend', '배당 총액'],
  ['buyback_share', '자사주 비중'],
  ['market_cap', '시가총액'],
]

type Settings = { market: MarketSel; start: number; end: number; sort: SortKey }

function loadSettings(): Settings {
  const d: Settings = { market: 'all', start: THIS_YEAR - 5, end: THIS_YEAR, sort: 'score' }
  try {
    const q = new URLSearchParams(location.pathname.startsWith('/ranking') ? location.search : '')
    const fromUrl = q.has('from') || q.has('m') || q.has('sort')
      ? { market: q.get('m') ?? d.market, start: Number(q.get('from')) || d.start, end: Number(q.get('to')) || d.end, sort: q.get('sort') ?? d.sort }
      : null
    const s = fromUrl ?? JSON.parse(localStorage.getItem(STORE) || 'null')
    if (s && typeof s === 'object') {
      const ok = (y: unknown) => typeof y === 'number' && y >= FIRST_YEAR && y <= THIS_YEAR
      return {
        market: ['all', 'kospi', 'kosdaq'].includes(s.market) ? s.market : d.market,
        start: ok(s.start) ? s.start : d.start,
        end: ok(s.end) ? s.end : d.end,
        sort: SORTS.some(([k]) => k === s.sort) ? s.sort : d.sort,
      }
    }
  } catch {
    /* ignore */
  }
  return d
}

const MARKET_LABEL: Record<KrMarket, string> = { kospi: '코스피', kosdaq: '코스닥' }

export default function RankingPage({ active, t }: { active: boolean; t: ChartTheme }) {
  const [cfg, setCfg] = useState<Settings>(loadSettings)
  const [data, setData] = useState<KrRanking | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [limit, setLimit] = useState(PAGE)
  const [open, setOpen] = useState<string | null>(null)

  useEffect(() => {
    try {
      localStorage.setItem(STORE, JSON.stringify(cfg))
    } catch {
      /* ignore */
    }
    if (active) {
      const q = `?m=${cfg.market}&from=${cfg.start}&to=${cfg.end}&sort=${cfg.sort}`
      if (location.search !== q) history.replaceState(null, '', location.pathname + q)
    }
  }, [cfg, active])
  const [topN, setTopN] = useState(10)

  const markets: KrMarket[] = cfg.market === 'all' ? ['kospi', 'kosdaq'] : [cfg.market]
  const reqKey = `${cfg.start}-${cfg.end}-${markets.join(',')}`

  // Fetch; while the server is still collecting data it reports progress, so poll.
  useEffect(() => {
    if (!active) return
    const ctl = new AbortController()
    let timer: number | undefined
    const tick = () =>
      fetchKrRanking(cfg.start, cfg.end, markets, ctl.signal)
        .then((r) => {
          setData(r)
          setError(null)
          if (r.status === 'loading') timer = window.setTimeout(tick, 2000)
        })
        .catch((e) => {
          if ((e as Error).name !== 'AbortError') setError((e as Error).message || '불러오지 못했어요.')
        })
    tick()
    return () => {
      ctl.abort()
      window.clearTimeout(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reqKey, active])

  useEffect(() => {
    setLimit(PAGE)
    setOpen(null)
  }, [reqKey, cfg.sort, query])

  const ready = data?.status === 'ready' ? data : null
  const rows = useMemo(() => {
    if (!ready) return []
    const q = query.trim().toLowerCase()
    const list = q
      ? ready.companies.filter((c) => c.name.toLowerCase().includes(q) || c.code.includes(q))
      : ready.companies
    return cfg.sort === 'score' ? list : [...list].sort((a, b) => b[cfg.sort] - a[cfg.sort])
  }, [ready, query, cfg.sort])

  const set = (p: Partial<Settings>) =>
    setCfg((c) => {
      const n = { ...c, ...p }
      if (n.start > n.end) {
        if (p.start != null) n.end = n.start
        else n.start = n.end
      }
      return n
    })
  const years = Array.from({ length: THIS_YEAR - FIRST_YEAR + 1 }, (_, i) => THIS_YEAR - i)

  return (
    <div className="page">
      <header className="page-head">
        <h1>국내 주주환원 랭킹</h1>
        <p>
          코스피 상위 500·코스닥 상위 300 중 시가총액 5,000억 원 이상 기업의 자사주 매입과 배당을 모아, 규모·지속성·성장까지
          반영한 주주환원스코어로 순위를 매겨요.
        </p>
      </header>

      <div className="rank-controls">
        <div className="field">
          <span className="field-label">시장</span>
          <div className="segmented small" role="radiogroup" aria-label="시장">
            {(
              [
                ['all', '전체'],
                ['kospi', '코스피'],
                ['kosdaq', '코스닥'],
              ] as [MarketSel, string][]
            ).map(([v, label]) => (
              <button
                key={v}
                type="button"
                role="radio"
                aria-checked={cfg.market === v}
                className={cfg.market === v ? 'on' : ''}
                onClick={() => set({ market: v })}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
        <label className="field">
          <span className="field-label">기간</span>
          <span className="year-range">
            <select value={cfg.start} onChange={(e) => set({ start: Number(e.target.value) })} aria-label="시작 연도">
              {years.map((y) => (
                <option key={y} value={y}>
                  {y}
                </option>
              ))}
            </select>
            ~
            <select value={cfg.end} onChange={(e) => set({ end: Number(e.target.value) })} aria-label="종료 연도">
              {years.map((y) => (
                <option key={y} value={y}>
                  {y}
                </option>
              ))}
            </select>
          </span>
        </label>
        <label className="field">
          <span className="field-label">정렬</span>
          <select value={cfg.sort} onChange={(e) => set({ sort: e.target.value as SortKey })} aria-label="정렬">
            {SORTS.map(([k, label]) => (
              <option key={k} value={k}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="field grow">
          <span className="field-label">검색</span>
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="회사명 또는 종목코드"
            aria-label="회사 검색"
          />
        </label>
      </div>

      {error && <p className="run-error">{error}</p>}

      {data?.status === 'loading' && <SyncProgress d={data} />}

      {ready && (
        <>
          <section className="div-kpis four" aria-label="랭킹 요약">
            {(
              [
                ['대상 기업', `${ready.totals.companies.toLocaleString()}곳`, `유니버스 ${ready.universe}곳 중 환원 기록이 있는 곳`],
                ['자사주 매입 합계', moneyKo(ready.totals.buyback, 'KRW'), `${ready.start}~${ready.end}년 취득 공시 기준`],
                ['배당 합계', moneyKo(ready.totals.dividend, 'KRW'), '사업연도 기준 현금배당 총액'],
                ['총 주주환원', moneyKo(ready.totals.total, 'KRW'), `자사주 ${pct(ready.totals.buyback / (ready.totals.total || 1))}`],
              ] as const
            ).map(([label, value, sub]) => (
              <div key={label} className="div-kpi">
                <span className="div-kpi-label">{label}</span>
                <span className="div-kpi-value">{value}</span>
                <span className="div-kpi-sub">{sub}</span>
              </div>
            ))}
          </section>

          <Panel
            title="주주환원 순위"
            aside={
              <span className="rank-tools">
                <span className="panel-aside">
                  {ready.refreshing ? '최신 데이터로 갱신 중 · ' : ''}
                  {rows.length.toLocaleString()}곳
                </span>
                <button type="button" className="ghost-btn sm" onClick={() => downloadCsv(rows, ready.start, ready.end)} disabled={!rows.length}>
                  CSV
                </button>
                <span className="top-n">
                  <select value={topN} onChange={(e) => setTopN(Number(e.target.value))} aria-label="백테스트할 종목 수">
                    {[5, 10, 15, 20, 25].map((n) => (
                      <option key={n} value={n}>
                        상위 {n}개
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="ghost-btn sm accent"
                    disabled={!rows.length}
                    onClick={() =>
                      sendToBacktest({
                        name: `주주환원 ${SORTS.find(([k]) => k === cfg.sort)?.[1]} 상위 ${Math.min(topN, rows.length)}`,
                        assets: rows.slice(0, topN).map(toAsset),
                        start: `${ready.start}-01-01`,
                      })
                    }
                  >
                    균등 백테스트 →
                  </button>
                </span>
              </span>
            }
            note={`${ready.prev_window ? `순위 옆 화살표는 1년 전 같은 길이 기간(${ready.prev_window.start}~${ready.prev_window.end}년, 점수는 ${ready.prev_window.metric_end}년까지) 순위와 비교한 변동이에요(시가총액은 현재 기준). ` : ''}점수 = 평균 환원수익률^0.4 × 지속성^0.3 × 환원 성장^0.2 × 재무건전성^0.1 × 자사주 승수 × 분기배당 가점. 환원수익률은 해마다 (자사주 매입 + 배당) ÷ 현재 시가총액이며, ${
              ready.end > ready.metric_end ? `올해(${ready.end}년)는 아직 끝나지 않아 점수는 ${ready.metric_end}년까지로 계산하고 금액에만 포함해요. ` : ''
            }자사주 매입은 KRX KIND 취득 공시의 체결 금액(스톡옵션 지급용 포함), 배당은 KIND 배당정보(사업연도 기준) 총액입니다. 자본준비금을 줄여 주는 감액배당처럼 배당정보에 오르지 않는 배당은 빠질 수 있어요.`}
          >
            <div className="table-wrap">
              <table className="tbl rank-tbl clickable">
                <thead>
                  <tr>
                    <th scope="col">순위</th>
                    <th scope="col">회사</th>
                    {(
                      [
                        ['score', '스코어'],
                        ['avg_tsy', '평균 환원수익률'],
                        ['total', '총 환원'],
                        ['buyback', '자사주 매입'],
                        ['dividend', '배당'],
                        ['buyback_share', '자사주 비중'],
                        [null, '매입 공시'],
                        ['market_cap', '시가총액'],
                      ] as [SortKey | null, string][]
                    ).map(([k, label]) =>
                      k ? (
                        <th key={label} scope="col" aria-sort={cfg.sort === k ? 'descending' : 'none'}>
                          <button type="button" className={`sort-btn ${cfg.sort === k ? 'on' : ''}`} onClick={() => set({ sort: k })}>
                            {label}
                            <span aria-hidden>{cfg.sort === k ? '▼' : '↕'}</span>
                          </button>
                        </th>
                      ) : (
                        <th key={label} scope="col">
                          {label}
                        </th>
                      ),
                    )}
                  </tr>
                </thead>
                <tbody>
                  {rows.slice(0, limit).map((c) => (
                    <Fragment key={c.code}>
                      <tr
                        className={open === c.code ? 'focus' : ''}
                        onClick={() => setOpen((o) => (o === c.code ? null : c.code))}
                        onKeyDown={(e) => e.key === 'Enter' && setOpen((o) => (o === c.code ? null : c.code))}
                        tabIndex={0}
                        aria-expanded={open === c.code}
                      >
                        <td className="rank-no">
                          {c.rank}
                          <RankMove c={c} hasPrev={!!ready.prev_window} />
                        </td>
                        <th scope="row" className="name-cell">
                          <span>
                            {c.name}
                            <small>
                              {c.code} · {MARKET_LABEL[c.market]}
                            </small>
                          </span>
                        </th>
                        <td className="em accent-text">{(c.score * 100).toFixed(1)}</td>
                        <td>{pct(c.avg_tsy)}</td>
                        <td className="em">{moneyShort(c.total, 'KRW')}</td>
                        <td>{c.buyback ? moneyShort(c.buyback, 'KRW') : '–'}</td>
                        <td>{c.dividend ? moneyShort(c.dividend, 'KRW') : '–'}</td>
                        <td>
                          <span className="share-bar" title={`자사주 ${pct(c.buyback_share)}`}>
                            <i style={{ width: `${Math.round(c.buyback_share * 100)}%` }} />
                          </span>
                          {pct(c.buyback_share, false)}
                        </td>
                        <td>
                          {c.buyback_count ? (
                            <>
                              {c.buyback_count}회
                              <small className="muted">
                                {' '}
                                직접 {c.direct_count}·신탁 {c.trust_count}
                              </small>
                            </>
                          ) : (
                            '–'
                          )}
                        </td>
                        <td>{moneyShort(c.market_cap, 'KRW')}</td>
                      </tr>
                      {open === c.code && (
                        <tr className="rank-detail-row">
                          <td colSpan={10}>
                            <CompanyDetail c={c} start={ready.start} end={ready.end} metricEnd={ready.metric_end} markets={ready.markets} t={t} />
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  ))}
                  {!rows.length && (
                    <tr>
                      <td colSpan={10} className="muted center">
                        {query ? '검색 결과가 없어요.' : '이 기간에 환원 기록이 있는 기업이 없어요.'}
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
        </>
      )}
    </div>
  )
}

function SyncProgress({ d }: { d: Extract<KrRanking, { status: 'loading' }> }) {
  const p = d.total ? d.done / d.total : 0
  return (
    <div className="panel sync-panel" role="status">
      <strong>공시 데이터를 모으는 중이에요</strong>
      <p className="muted">
        처음 조회하는 기간은 KRX KIND·네이버에서 연도별 자료를 받아와 1분 정도 걸려요. 한 번 받은 자료는 저장해 두고 다시 쓰니
        다음부터는 바로 열립니다.
      </p>
      <div className="sync-bar" aria-hidden>
        <i style={{ width: `${Math.max(4, p * 100)}%` }} />
      </div>
      <span className="muted small">
        {d.done} / {d.total}
        {d.step ? ` · ${stepLabel(d.step)}` : ''}
      </span>
      {d.error && <span className="muted small">일부 실패 후 계속 진행 중: {d.error}</span>}
    </div>
  )
}

function stepLabel(step: string): string {
  const [kind, market, year] = step.split(':')
  const m = market === 'kospi' ? '코스피' : market === 'kosdaq' ? '코스닥' : ''
  if (kind === 'universe') return '시가총액 순위'
  if (kind === 'tr') return `${year}년 ${m} 자사주 공시`
  if (kind === 'div') return `${year}년 ${m} 배당정보`
  if (kind === 'payments') return '배당 지급 횟수'
  return step
}

function CompanyDetail({
  c,
  start,
  end,
  metricEnd,
  markets,
  t,
}: {
  c: KrCompany
  start: number
  end: number
  metricEnd: number
  markets: KrMarket[]
  t: ChartTheme
}) {
  const [hist, setHist] = useState<KrRankPoint[] | null>(null)
  const [histProgress, setHistProgress] = useState<string | null>(null)
  useEffect(() => {
    const ctl = new AbortController()
    let timer: number | undefined
    const tick = () =>
      fetchKrHistory(c.code, start, end, markets, ctl.signal)
        .then((r) => {
          if (r.status === 'ready') {
            setHist(r.history)
            setHistProgress(null)
          } else {
            setHistProgress(`이전 연도 공시를 모으는 중 (${r.done}/${r.total})`)
            timer = window.setTimeout(tick, 2000)
          }
        })
        .catch((e) => (e as Error).name !== 'AbortError' && setHistProgress((e as Error).message))
    tick()
    return () => {
      ctl.abort()
      window.clearTimeout(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [c.code, start, end, markets.join(',')])
  const histOption = useMemo(() => (hist ? rankHistoryOption(hist, t.series[0], t) : null), [hist, t])
  const [ev, setEv] = useState<{ treasury: KrTreasuryEvent[]; dividends: KrDividendRow[] } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    const ctl = new AbortController()
    fetchKrCompany(c.code, start, end, ctl.signal)
      .then(setEv)
      .catch((e) => (e as Error).name !== 'AbortError' && setErr((e as Error).message))
    return () => ctl.abort()
  }, [c.code, start, end])
  const option = useMemo(() => krYearlyOption(c.yearly, metricEnd, t), [c.yearly, metricEnd, t])

  const parts: [string, string, string][] = [
    ['평균 환원수익률', pct(c.avg_tsy), '^0.4'],
    ['지속성', `${(c.persistence * 100).toFixed(0)}점`, `배당 ${c.dividend_years}/${c.metric_years}년 · 자사주 ${c.buyback_years}/${c.metric_years}년`],
    ['환원 성장', `${c.cagr_score.toFixed(2)}`, `연 ${pct(c.cagr, true)}`],
    ['재무건전성', c.health.toFixed(2), '순이익 ÷ 환원액, 최대 1.2'],
    ['자사주 승수', `×${c.buyback_multiplier.toFixed(2)}`, `자사주 비중 ${pct(c.buyback_share)}`],
    ['분기배당 가점', `×${c.quarterly_bonus.toFixed(2)}`, `연 4회 지급 ${c.quarterly_years}년`],
  ]

  return (
    <div className="rank-detail">
      <div className="rank-detail-head">
        <div className="score-parts">
          {parts.map(([label, value, sub]) => (
            <div key={label}>
              <span>{label}</span>
              <strong>{value}</strong>
              <small>{sub}</small>
            </div>
          ))}
        </div>
        <div className="rank-links">
          <button type="button" className="ghost-btn" onClick={() => navigate('/dividends', `?add=${c.symbol}`)}>
            배당 조회 →
          </button>
          <button type="button" className="ghost-btn" onClick={() => navigate('/buyback', `?add=${c.symbol}`)}>
            주주환원·자사주 →
          </button>
          <button
            type="button"
            className="ghost-btn"
            onClick={() => sendToBacktest({ name: c.name, assets: [toAsset(c)], start: `${start}-01-01` })}
          >
            {start}년부터 백테스트 →
          </button>
        </div>
      </div>

      <div className="sub-chart-grid first">
        <div className="sub-chart">
          <div className="sub-chart-head">
            <h4>연도별 주주환원</h4>
            <span className="muted">{end > metricEnd ? `* ${end}년은 진행 중` : '사업연도·공시연도 기준'}</span>
          </div>
          <EChart option={option} height={220} ariaLabel={`${c.name} 연도별 배당과 자사주 매입`} />
        </div>
        <div className="sub-chart">
          <div className="sub-chart-head">
            <h4>순위 추이</h4>
            <span className="muted">같은 길이 기간을 1년씩 앞당겨 매긴 순위</span>
          </div>
          {histOption ? (
            <EChart option={histOption} height={220} ariaLabel={`${c.name} 기간별 주주환원 순위`} />
          ) : (
            <p className="muted chart-wait">{histProgress ?? '불러오는 중…'}</p>
          )}
        </div>
      </div>

      <div>
        <div className="sub-chart">
          <div className="sub-chart-head">
            <h4>배당 (KIND 배당정보)</h4>
          </div>
          {err ? (
            <p className="muted">{err}</p>
          ) : !ev ? (
            <p className="muted">불러오는 중…</p>
          ) : (
            <div className="table-wrap short">
              <table className="tbl ledger">
                <thead>
                  <tr>
                    <th scope="col">사업연도</th>
                    <th scope="col">주당 배당</th>
                    <th scope="col">배당성향</th>
                    <th scope="col">시가배당률</th>
                    <th scope="col">총액</th>
                  </tr>
                </thead>
                <tbody>
                  {ev.dividends.map((r) => (
                    <tr key={r.year}>
                      <td>{r.year}</td>
                      <td>{r.dps.toLocaleString('ko-KR')}원</td>
                      <td>{r.payout != null ? `${r.payout.toFixed(1)}%` : '–'}</td>
                      <td>{r.yield != null ? `${r.yield.toFixed(2)}%` : '–'}</td>
                      <td className="em">{moneyShort(r.total, 'KRW')}</td>
                    </tr>
                  ))}
                  {!ev.dividends.length && (
                    <tr>
                      <td colSpan={5} className="muted center">
                        배당 기록 없음
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>

      {ev && ev.treasury.length > 0 && (
        <div className="sub-chart">
          <div className="sub-chart-head">
            <h4>자사주 취득 공시</h4>
            <span className="muted">
              {ev.treasury.length}건 · 최대 {moneyShort(c.largest_buyback, 'KRW')}
            </span>
          </div>
          <div className="table-wrap short">
            <table className="tbl ledger">
              <thead>
                <tr>
                  <th scope="col">공시일</th>
                  <th scope="col">종목</th>
                  <th scope="col">방식</th>
                  <th scope="col">취득 기간</th>
                  <th scope="col">체결 주식</th>
                  <th scope="col">체결률</th>
                  <th scope="col">금액</th>
                </tr>
              </thead>
              <tbody>
                {ev.treasury.map((e, i) => (
                  <tr key={`${e.date}-${e.name}-${i}`}>
                    <td>{e.date}</td>
                    <td>{e.name}</td>
                    <td>
                      <span className="freq">{e.method}</span>
                    </td>
                    <td>{e.period}</td>
                    <td>{e.executed_shares ? `${e.executed_shares.toLocaleString('ko-KR')}주` : '–'}</td>
                    <td>{e.executed_ratio != null ? `${e.executed_ratio.toFixed(1)}%` : '–'}</td>
                    <td className="em">{moneyShort(e.amount, 'KRW')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}

const toAsset = (c: KrCompany) => ({ symbol: c.symbol, name: c.name, tag: MARKET_LABEL[c.market] })

function downloadCsv(rows: KrCompany[], start: number, end: number) {
  const head = ['순위', '1년 전 순위', '회사', '종목코드', '시장', '주주환원스코어', '평균 환원수익률(%)', '총 환원(원)', '자사주 매입(원)', '배당(원)',
    '자사주 비중(%)', '매입 공시(건)', '직접', '신탁', '시가총액(원)', '지속성', '환원 성장 점수', '재무건전성', '분기배당 가점']
  const num = (v: number, d = 2) => (Number.isFinite(v) ? v.toFixed(d) : '')
  const lines = rows.map((c) =>
    [c.rank, c.prev_rank ?? '', c.name, c.code, MARKET_LABEL[c.market], num(c.score * 100, 1), num(c.avg_tsy * 100), Math.round(c.total),
      Math.round(c.buyback), Math.round(c.dividend), num(c.buyback_share * 100, 1), c.buyback_count, c.direct_count,
      c.trust_count, Math.round(c.market_cap), num(c.persistence), num(c.cagr_score), num(c.health), num(c.quarterly_bonus)]
      .map((v) => (/[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v)))
      .join(','),
  )
  const blob = new Blob(['\ufeff' + [head.join(','), ...lines].join('\r\n')], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `주주환원랭킹_${start}-${end}.csv`
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function RankMove({ c, hasPrev }: { c: KrCompany; hasPrev: boolean }) {
  if (!hasPrev) return null
  if (c.prev_rank == null) return <small className="rank-move new">NEW</small>
  const d = c.prev_rank - c.rank
  if (!d) return <small className="rank-move">–</small>
  return (
    <small className={`rank-move ${d > 0 ? 'up' : 'down'}`} title={`1년 전 ${c.prev_rank}위`}>
      {d > 0 ? '▲' : '▼'}
      {Math.abs(d)}
    </small>
  )
}
