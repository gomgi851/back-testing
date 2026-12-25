import { useEffect, useMemo, useState } from 'react'
import { fetchKrScreen, screenStuck, type KrMarket, type KrScreen, type ScreenCompany } from '../api'
import { screenMapOption } from '../charts'
import EChart from '../components/EChart'
import { heldText } from '../components/OwnShares'
import { Panel, Seg } from '../components/Panel'
import { moneyShort, pct, pct2 } from '../format'
import { navigate, onNavigate, pageOf, sendToBacktest } from '../router'
import { theme } from '../theme'

const PAGE = 50
const STORE = 'backtest.screen.v1'
const MARKET_LABEL: Record<KrMarket, string> = { kospi: '코스피', kosdaq: '코스닥' }

type SortKey = 'pbr' | 'roe' | 'return_yield' | 'payout' | 'own' | 'per' | 'debt_ratio' | 'market_cap'
/** Label and whether the smallest value is the interesting one, so that it comes first. */
const COLS: [SortKey, string, boolean][] = [
  ['pbr', 'PBR', true],
  ['roe', '3년 ROE', false],
  ['return_yield', '환원수익률', false],
  ['payout', '환원율', false],
  ['own', '결정 없는 자사주', false],
  ['per', 'PER', true],
  ['debt_ratio', '부채비율', true],
  ['market_cap', '시가총액', false],
]

type Risk = 'all' | 'clean' | 'flagged'
/** Limits are kept as typed, in the unit shown; an empty one does not filter. */
type Settings = { m: 'all' | KrMarket; pbr: string; roe: string; ry: string; own: string; risk: Risk; sort: SortKey; view: 'list' | 'map' }
const DEFAULTS: Settings = { m: 'all', pbr: '1', roe: '8', ry: '3', own: '', risk: 'all', sort: 'return_yield', view: 'list' }

function clean(s: Partial<Record<keyof Settings, unknown>>): Settings {
  const limit = (k: 'pbr' | 'roe' | 'ry' | 'own') => {
    const v = s[k]
    return typeof v === 'string' && v.length < 8 && (v === '' || Number.isFinite(Number(v))) ? v : DEFAULTS[k]
  }
  const one = <T extends string>(v: unknown, of: readonly T[], d: T) => (of.includes(v as T) ? (v as T) : d)
  return {
    m: one(s.m, ['all', 'kospi', 'kosdaq'] as const, DEFAULTS.m),
    pbr: limit('pbr'),
    roe: limit('roe'),
    ry: limit('ry'),
    own: limit('own'),
    risk: one(s.risk, ['all', 'clean', 'flagged'] as const, DEFAULTS.risk),
    sort: one(s.sort, COLS.map(([k]) => k), DEFAULTS.sort),
    view: one(s.view, ['list', 'map'] as const, DEFAULTS.view),
  }
}

function fromUrl(): Settings | null {
  const q = new URLSearchParams(pageOf(location.pathname) === 'screen' ? location.search : '')
  return [...q.keys()].some((k) => k in DEFAULTS) ? clean(Object.fromEntries(q)) : null
}

function load(): Settings {
  const url = fromUrl()
  if (url) return url
  try {
    return clean(JSON.parse(localStorage.getItem(STORE) || '{}') ?? {})
  } catch {
    return DEFAULTS
  }
}

/** Unknown figures never pass a limit. */
function passes(c: ScreenCompany, s: Settings): boolean {
  const within = (v: number | null, limit: string, per: number, max = false) =>
    limit.trim() === '' || (v != null && (max ? v <= Number(limit) / per : v >= Number(limit) / per))
  return (
    (s.m === 'all' || c.market === s.m) &&
    within(c.pbr, s.pbr, 1, true) &&
    within(c.roe, s.roe, 100) &&
    within(c.return_yield, s.ry, 100) &&
    within(c.own, s.own, 100) &&
    (s.risk === 'all' || (s.risk === 'flagged' ? c.risk.warnings.length > 0 : !c.risk.unread && !c.risk.warnings.length))
  )
}

const times = (v: number | null, digits: number) => (v == null ? '–' : `${v.toFixed(digits)}배`)

export default function ScreenPage({ active }: { active: boolean }) {
  const [cfg, setCfg] = useState<Settings>(load)
  const [data, setData] = useState<KrScreen | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [limit, setLimit] = useState(PAGE)

  useEffect(() => {
    try {
      localStorage.setItem(STORE, JSON.stringify(cfg))
    } catch {
      /* storage unavailable */
    }
  }, [cfg])

  // the address carries the conditions: a link or the back button sets them, any other visit keeps them
  useEffect(() => {
    if (!active) return
    const read = () => {
      if (pageOf(location.pathname) !== 'screen') return
      const url = fromUrl()
      if (url) setCfg((c) => (JSON.stringify(c) === JSON.stringify(url) ? c : url))
      else setCfg((c) => ({ ...c })) // writes the address again
    }
    read()
    return onNavigate(read)
  }, [active])
  useEffect(() => {
    if (active && pageOf(location.pathname) === 'screen') history.replaceState(null, '', `/screen?${new URLSearchParams(cfg)}`)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cfg])

  // while the server is still collecting it reports progress, or answers with what it has
  useEffect(() => {
    if (!active) return
    const ctl = new AbortController()
    let timer: number | undefined
    const tick = () =>
      fetchKrScreen(ctl.signal)
        .then((r) => {
          setData(r)
          setError(null)
          if (r.status === 'loading') timer = window.setTimeout(tick, screenStuck(r) ? 15_000 : 2000)
          else if (r.refreshing) timer = window.setTimeout(tick, 15_000)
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

  const set = (p: Partial<Settings>) => {
    setCfg((c) => ({ ...c, ...p }))
    setLimit(PAGE)
  }

  const ready = data?.status === 'ready' ? data : null
  const rows = useMemo(() => {
    if (!ready) return []
    const q = query.trim().toLowerCase()
    // a search looks for one company, whatever the conditions say
    const list = ready.companies.filter((c) => (q ? c.name.toLowerCase().includes(q) || c.code.toLowerCase().includes(q) : passes(c, cfg)))
    const up = COLS.find(([k]) => k === cfg.sort)![2]
    return list.sort((a, b) => {
      const x = a[cfg.sort]
      const y = b[cfg.sort]
      if (x == null || y == null) return Number(x == null) - Number(y == null)
      return up ? x - y : y - x
    })
  }, [ready, query, cfg])

  const map = useMemo(() => {
    if (!ready || cfg.view !== 'map') return null
    const limit = (v: string, unit: number) => (v.trim() === '' || query.trim() ? null : Number(v) * unit)
    const market = ready.companies.filter((c) => cfg.m === 'all' || c.market === cfg.m)
    return screenMapOption(market, rows, { pbr: limit(cfg.pbr, 1), roe: limit(cfg.roe, 0.01) }, theme)
  }, [ready, rows, cfg, query])
  const unplaced = map ? rows.filter((c) => c.pbr == null || c.roe == null).length : 0

  const limits: ['pbr' | 'roe' | 'ry' | 'own', string, string, string][] = [
    ['pbr', 'PBR', '배 이하', '0.1'],
    ['roe', '3년 ROE', '% 이상', '1'],
    ['ry', '환원수익률', '% 이상', '0.5'],
    ['own', '결정 없는 자사주', '% 이상', '1'],
  ]

  return (
    <div className="page">
      <header className="page-head screen-head">
        <h1>종목 찾기</h1>
        <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="회사 검색" aria-label="회사 검색" />
      </header>

      <div className="rank-controls screen-controls">
        <div className="field">
          <span className="field-label">시장</span>
          <div className="segmented small" role="radiogroup" aria-label="시장">
            {(['all', 'kospi', 'kosdaq'] as const).map((v) => (
              <button key={v} type="button" role="radio" aria-checked={cfg.m === v} className={cfg.m === v ? 'on' : ''} onClick={() => set({ m: v })}>
                {v === 'all' ? '전체' : MARKET_LABEL[v]}
              </button>
            ))}
          </div>
        </div>
        {limits.map(([k, label, unit, step]) => (
          <label key={k} className="field">
            <span className="field-label">{label}</span>
            <span className="screen-limit">
              <input type="number" step={step} value={cfg[k]} placeholder="–" onChange={(e) => set({ [k]: e.target.value })} />
              {unit}
            </span>
          </label>
        ))}
        <label className="field">
          <span className="field-label">구조</span>
          <select value={cfg.risk} onChange={(e) => set({ risk: e.target.value as Risk })} aria-label="구조">
            <option value="all">구조 모두</option>
            <option value="clean">구조 문제 제외</option>
            <option value="flagged">구조 문제만</option>
          </select>
        </label>
      </div>

      {error && <p className="run-error">{error}</p>}
      {!data && !error && <p className="muted center">불러오는 중…</p>}
      {data?.status === 'loading' && (
        <div className="panel sync-panel" role="status">
          <strong>
            {data.step === 'finance' ? '재무 자료를' : '공시 자료를'} {screenStuck(data) ? '받지 못했어요. 잠시 뒤 다시 받아요.' : '모으는 중이에요'}
          </strong>
          <div className="sync-bar" aria-hidden>
            <i style={{ width: `${Math.max(4, data.total ? (data.done / data.total) * 100 : 0)}%` }} />
          </div>
          <span className="muted small">
            {data.done} / {data.total}
          </span>
        </div>
      )}

      {ready && (
        <Panel
          title={`${rows.length.toLocaleString()}곳`}
          aside={
            <span className="rank-tools">
              <span className="panel-aside">
                {unplaced > 0 && `PBR·ROE 없는 ${unplaced}곳 빠짐, `}
                {ready.refreshing ? '갱신 중, ' : ''}전체 {ready.coverage.universe.toLocaleString()}곳
              </span>
              <Seg label="보기" value={cfg.view} onChange={(view) => set({ view })} options={[['list', '목록'], ['map', '분포']]} />
              <button type="button" className="ghost-btn sm" disabled={!rows.length} onClick={() => downloadCsv(rows)}>
                CSV
              </button>
              <button
                type="button"
                className="ghost-btn sm"
                disabled={!rows.length}
                onClick={() =>
                  sendToBacktest({
                    name: `종목 찾기 상위 ${Math.min(10, rows.length)}`,
                    assets: rows.slice(0, 10).map((c) => ({ symbol: c.symbol, name: c.name, tag: MARKET_LABEL[c.market] })),
                  })
                }
              >
                상위 10개 백테스트
              </button>
            </span>
          }
          note={`${ready.priced_at ? `주가는 ${new Date(ready.priced_at * 1000).toLocaleString('ko-KR', { month: 'long', day: 'numeric', hour: 'numeric' })}에 받은 값이에요. ` : ''}코스피 상위 500·코스닥 상위 300 중 시가총액 5,000억 원 이상 기업이 대상이에요. PBR과 PER은 현재 주가를 최근 4개 분기 기준 주당 순자산과 순이익으로 나눈 값이에요. 주당 순이익은 지금 가진 자사주를 빼고 다시 나눈 값이라 증권사 화면보다 PER이 낮을 수 있어요. 보유량을 상한만 알면 연간 재무 자료로 추정한 만큼만 빼요. 3년 ROE는 회사마다 공시가 끝난 최근 3개 사업연도(12월 결산은 ${ready.years[0]}~${ready.years[2]}년) 평균이에요. 환원수익률은 같은 3년 동안 해마다 자사주를 사고 배당한 금액의 평균 ÷ 현재 시가총액(자사주 제외, 우선주 포함. 자사주를 상한만 알면 빼지 않음), 환원율은 3년 환원액 ÷ 3년 순이익이에요. 이 기간에 새로 상장한 회사는 상장한 뒤의 사업연도만으로 계산하고, 상장한 해가 반년이 안 되고 환원도 없으면 그 해를 빼요. 과거에 돌려준 금액이라 앞으로의 수익률이 아니고, 사들인 자사주가 모두 소각된 것도 아니에요. PBR이 낮은 데에는 이익 감소나 자산 부실 같은 이유가 있을 수 있어요. 결정 없는 자사주는 회사가 가진 자기 보통주 가운데 소각 공시를 찾지 못한 물량 ÷ 발행한 보통주예요. 보유량을 상한만 알거나 공시와 맞지 않는 회사는 –로 둬요. 구조는 22개 그룹의 상장사만 모두 점검하고, 나머지는 유동주식 비율, 최대주주의 매각 계약과 주식 담보만 봐요. 주식 담보는 최대주주가 바뀔 수 있을 만큼 많아 공시된 것만 나와요. 확인할 점이 없다는 것이 안전하다는 뜻은 아니에요. 적자이거나 자료가 없으면(배당 자료가 없는 일부 리츠 포함) –로 두고, 조건을 건 항목이 –인 회사는 결과에서 빼요. 분포에서 PBR 0.15~20배, ROE -30~40%를 벗어난 회사는 가장자리에 놓고, 이름은 목록 순서로 앞선 15곳까지 붙여요.`}
        >
          {map && (
            <EChart
              option={map}
              height={600}
              ariaLabel={`PBR과 3년 ROE 분포, 조건에 맞는 ${rows.length}곳 강조`}
              onPick={(symbol) => navigate('/stock', `?s=${symbol}`)}
            />
          )}
          <div className="table-wrap" hidden={!!map && rows.length > 0}>
            <table className="tbl clickable screen-tbl">
              <thead>
                <tr>
                  <th scope="col">회사</th>
                  {COLS.map(([k, label, up]) => (
                    <th key={k} scope="col" aria-sort={cfg.sort !== k ? 'none' : up ? 'ascending' : 'descending'}>
                      <button type="button" className={`sort-btn ${cfg.sort === k ? 'on' : ''}`} onClick={() => set({ sort: k })}>
                        {label}
                        <span aria-hidden>{up ? '▲' : '▼'}</span>
                      </button>
                    </th>
                  ))}
                  <th scope="col" className="screen-risk">
                    구조
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.slice(0, limit).map((c) => (
                  <Row key={c.code} c={c} collecting={ready.refreshing} />
                ))}
                {!rows.length && (
                  <tr>
                    <td colSpan={COLS.length + 2} className="muted center">
                      {query ? '검색 결과가 없어요.' : '조건에 맞는 회사가 없어요.'}{' '}
                      {!query && (
                        <button type="button" className="ghost-btn sm" onClick={() => set(DEFAULTS)}>
                          조건 초기화
                        </button>
                      )}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          {!map && rows.length > limit && (
            <button type="button" className="more-btn" onClick={() => setLimit((l) => l + PAGE * 2)}>
              더 보기 ({(rows.length - limit).toLocaleString()}곳 남음)
            </button>
          )}
        </Panel>
      )}
    </div>
  )
}

function Row({ c, collecting }: { c: ScreenCompany; collecting: boolean }) {
  const open = () => navigate('/stock', `?s=${c.symbol}`)
  return (
    <tr onClick={open}>
      <th scope="row" className="name-cell">
        <span>
          <a href={`/stock?s=${c.symbol}`} onClick={(e) => (e.metaKey || e.ctrlKey || e.shiftKey ? e.stopPropagation() : e.preventDefault())}>
            {c.name}
          </a>
          <small>
            {c.code} · {MARKET_LABEL[c.market]}
          </small>
        </span>
      </th>
      <td className="em">{times(c.pbr, 2)}</td>
      <td>
        {pct(c.roe)}
        <small className="screen-sub">최근 {pct(c.roe_recent)}</small>
      </td>
      <td className="em">
        {pct2(c.return_yield)}
        <small className="screen-sub">{c.return_span === 0 ? '새로 상장' : c.return_years == null ? '자료 없음' : c.buyback_share == null ? '없음' : c.buyback_share === 0 ? '배당만' : `자사주 ${(c.buyback_share * 100).toFixed(0)}%`}</small>
      </td>
      <td>
        <span className={c.payout != null && c.payout > 1 ? 'flag-warn' : ''}>{pct(c.payout)}</span>
        {c.return_years != null && <small className="screen-sub">{c.return_span}년 중 {c.return_years}번</small>}
      </td>
      <td>
        {pct2(c.own)}
        <OwnNote c={c} />
      </td>
      <td>{times(c.per, 1)}</td>
      <td>{c.debt_ratio == null ? '–' : `${Math.round(c.debt_ratio * 100).toLocaleString()}%`}</td>
      <td>{moneyShort(c.market_cap, 'KRW')}</td>
      <td className="screen-risk">
        {c.risk.warnings.length ? (
          c.risk.warnings.map((w) => (
            <span key={w.key} className="flag-warn" title={w.value}>
              {w.title}
            </span>
          )).concat(c.risk.unread ? <span key="unread" className="muted">공시 미확인</span> : [])
        ) : (
          <span className="muted">{{ unread: '공시 미확인', group: '확인할 점 없음', float: '일부만 점검', pending: collecting ? '수집 중' : '자료 없음' }[c.risk.scope !== 'pending' && c.risk.unread ? 'unread' : c.risk.scope]}</span>
        )}
      </td>
    </tr>
  )
}

/** What the figure leaves out: shares held but already to be cancelled, or why there is none. */
function OwnNote({ c }: { c: ScreenCompany }) {
  const held = c.own_ratio != null || c.own_under != null
  const text = c.own_checking ? '확인 중' : c.own_ratio === 0 ? '보유 없음' : !held ? '자료 없음' : c.own !== c.own_ratio || c.own == null ? `보유 ${heldText({ ratio: c.own_ratio, under: c.own_under })}` : null
  return text && <small className="screen-sub">{text}</small>
}

function downloadCsv(rows: ScreenCompany[]) {
  const n = (v: number | null, k = 1, d = 2) => (v == null ? '' : (v * k).toFixed(d))
  const head = ['종목코드', '회사', '시장', 'PBR', '3년 ROE(%)', '최근 ROE(%)', '환원수익률(%)', '환원율(%)', '환원 계산 기간(년)', '자사주 비중(%)', '보유 자사주(%)', '소각 결정 없는 자사주(%)', 'PER', '부채비율(%)', '시가총액(원)', '구조에서 확인할 점']
  const lines = rows.map((c) => [
    `="${c.code}"`, c.name, MARKET_LABEL[c.market], n(c.pbr), n(c.roe, 100), n(c.roe_recent, 100), n(c.return_yield, 100), n(c.payout, 100, 1),
    n(c.return_span || null, 1, 0), n(c.buyback_share, 100, 1), n(c.own_ratio, 100), n(c.own, 100), n(c.per), n(c.debt_ratio, 100, 1), c.market_cap.toFixed(0), c.risk.scope === 'pending' ? '미점검' : [...c.risk.warnings.map((w) => w.title), ...(c.risk.unread ? ['공시 미확인'] : [])].join(' / '),
  ])
  const csv = [head, ...lines].map((r) => r.map((x) => `"${String(x).replaceAll('"', '""')}"`).join(',')).join('\r\n')
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([`\ufeff${csv}`], { type: 'text/csv;charset=utf-8' }))
  a.download = '종목찾기.csv'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}
