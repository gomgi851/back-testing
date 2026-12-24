import { useEffect, useRef, useState } from 'react'
import { runBacktest, type BacktestResult } from './api'
import {
  MAX_ASSETS,
  PRESETS,
  equalWeights,
  fromPreset,
  loadInitialConfig,
  newId,
  saveConfig,
  shareUrl,
  toRequest,
  type Config,
} from './config'
import Builder from './components/Builder'
import Results from './components/Results'
import BuybackPage from './pages/BuybackPage'
import DividendsPage from './pages/DividendsPage'
import GroupsPage from './pages/GroupsPage'
import RankingPage from './pages/RankingPage'
import ValuePage from './pages/ValuePage'
import { PAGES, navigate, onBacktestLoad, useRoute, type Page } from './router'
import { theme } from './theme'

const initial = loadInitialConfig()

export default function App() {
  const page = useRoute()
  // pages stay mounted after their first visit so results survive tab switches
  const [visited, setVisited] = useState<Set<Page>>(() => new Set([page]))
  useEffect(() => setVisited((v) => (v.has(page) ? v : new Set(v).add(page))), [page])
  const lastHash = useRef(location.hash) // the backtest's #c=… settings, restored when coming back
  const [cfg, setCfg] = useState<Config>(initial.cfg)
  const [result, setResult] = useState<BacktestResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [shared, setShared] = useState(false)
  const abortRef = useRef<AbortController | null>(null)
  const mainRef = useRef<HTMLElement>(null)

  const run = async (c: Config = cfg) => {
    const built = toRequest(c)
    if ('error' in built) {
      setError(built.error)
      return
    }
    abortRef.current?.abort()
    const ctl = new AbortController()
    abortRef.current = ctl
    setLoading(true)
    setError(null)
    lastHash.current = saveConfig(c, true) ?? lastHash.current
    try {
      const res = await runBacktest(built.req, ctl.signal)
      setResult(res)
      if (window.matchMedia('(max-width: 1023px)').matches) {
        requestAnimationFrame(() => mainRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
      } else {
        mainRef.current?.scrollTo({ top: 0, behavior: 'smooth' })
      }
    } catch (e) {
      if ((e as Error).name !== 'AbortError') setError((e as Error).message || '백테스트에 실패했어요.')
    } finally {
      if (abortRef.current === ctl) setLoading(false)
    }
  }

  useEffect(() => {
    if (!initial.fresh) run(initial.cfg)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => void saveConfig(cfg, false), [cfg])

  // other pages hand over a stock list ("이 종목들로 백테스트")
  const cfgRef = useRef(cfg)
  cfgRef.current = cfg
  const runRef = useRef(run)
  runRef.current = run
  useEffect(
    () =>
      onBacktestLoad((load) => {
        const pf = equalWeights({
          id: newId(),
          name: load.name,
          assets: load.assets.slice(0, MAX_ASSETS).map((x) => ({ id: newId(), ...x, weight: '' })),
        })
        const c: Config = { ...cfgRef.current, portfolios: [pf], ...(load.start ? { start: load.start, end: '' } : {}) }
        setCfg(c)
        setResult(null)
        runRef.current(c)
      }),
    [],
  )

  const share = async () => {
    try {
      await navigator.clipboard.writeText(shareUrl(cfg))
      setShared(true)
      setTimeout(() => setShared(false), 1800)
    } catch {
      /* clipboard unavailable */
    }
  }

  const applyPreset = (key: string) => {
    const preset = PRESETS.find((p) => p.key === key)
    if (!preset) return
    const c = fromPreset(preset, cfg)
    setCfg(c)
    run(c)
  }

  return (
    <div className="app">
      <header className="topbar">
        <a className="brand" href="/" aria-label="처음으로">
          <span className="brand-mark" aria-hidden>
            ▌
          </span>
          BACKTEST<span className="brand-dim">/KR·US</span>
        </a>
        <nav className="nav" aria-label="메뉴">
          {PAGES.map((p) => (
            <a
              key={p.page}
              href={p.path}
              className={page === p.page ? 'on' : ''}
              aria-current={page === p.page ? 'page' : undefined}
              onClick={(e) => {
                if (e.metaKey || e.ctrlKey || e.shiftKey) return
                e.preventDefault()
                if (page === 'backtest' && location.hash) lastHash.current = location.hash
                navigate(p.path, p.page === 'backtest' ? lastHash.current : '')
              }}
            >
              {p.label}
            </a>
          ))}
        </nav>
        <MarketClock />
        <span className={`status ${loading ? 'busy' : ''}`}>
          <span className="status-dot" aria-hidden />
          {loading ? '계산 중' : '준비됨'}
        </span>
      </header>

      <div className="shell" hidden={page !== 'backtest'}>
        <Builder
          cfg={cfg}
          setCfg={setCfg}
          colors={theme.series}
          loading={loading}
          error={error}
          onRun={() => run()}
          onPreset={applyPreset}
          onLoad={(c) => {
            setCfg(c)
            run(c)
          }}
        />

        <main className="main" ref={mainRef}>
          {result ? (
            <div className={loading ? 'is-stale' : ''}>
              <Results result={result} theme={theme} onShare={share} shared={shared} />
            </div>
          ) : loading ? (
            <Skeleton />
          ) : (
            <Welcome onPreset={applyPreset} />
          )}
          <footer className="footer mono">
            DATA: Yahoo Finance · KRX KIND · Naver · NASDAQ Trader — 세금·수수료 미반영, 소수점 매매 가정. 투자 판단의 근거로
            사용하지 마세요.
          </footer>
        </main>
      </div>

      {visited.has('value') && (
        <main className="page-main" hidden={page !== 'value'}>
          <ValuePage active={page === 'value'} t={theme} />
          <Footer />
        </main>
      )}
      {visited.has('groups') && (
        <main className="page-main" hidden={page !== 'groups'}>
          <GroupsPage active={page === 'groups'} t={theme} />
          <Footer />
        </main>
      )}
      {visited.has('dividends') && (
        <main className="page-main" hidden={page !== 'dividends'}>
          <DividendsPage active={page === 'dividends'} t={theme} />
          <Footer />
        </main>
      )}
      {visited.has('buyback') && (
        <main className="page-main" hidden={page !== 'buyback'}>
          <BuybackPage active={page === 'buyback'} t={theme} />
          <Footer />
        </main>
      )}
      {visited.has('ranking') && (
        <main className="page-main" hidden={page !== 'ranking'}>
          <RankingPage active={page === 'ranking'} t={theme} />
          <Footer />
        </main>
      )}
    </div>
  )
}

function Footer() {
  return (
    <footer className="footer mono">
      DATA: Yahoo Finance · KRX KIND · Naver · WiseReport · NASDAQ Trader — 투자 판단의 근거로 사용하지 마세요.
    </footer>
  )
}

function MarketClock() {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 30_000)
    return () => clearInterval(id)
  }, [])
  const fmt = (tz: string) => now.toLocaleTimeString('en-GB', { timeZone: tz, hour: '2-digit', minute: '2-digit' })
  return (
    <div className="clocks mono" aria-label="시장 시각">
      <span>
        <b>서울</b> {fmt('Asia/Seoul')}
      </span>
      <span>
        <b>뉴욕</b> {fmt('America/New_York')}
      </span>
    </div>
  )
}

function Welcome({ onPreset }: { onPreset: (k: string) => void }) {
  return (
    <div className="welcome">
      <h1>
        과거에 이 포트폴리오에 투자했다면,
        <br />
        <span className="accent">지금 얼마가 됐을까?</span>
      </h1>
      <p className="welcome-sub">
        왼쪽에서 한국·미국 주식과 ETF를 자유롭게 섞어 담고 비중을 정하세요. 액면분할·병합, 배당 재투자, 일별 환율까지 반영한 총수익을 계산합니다.
      </p>

      <section className="preset-list" aria-label="예시 포트폴리오">
        <div className="section-label mono">예시 포트폴리오 — 클릭하면 바로 실행</div>
        {PRESETS.map((p, i) => (
          <button key={p.key} type="button" className="preset-row" onClick={() => onPreset(p.key)}>
            <span className="preset-no mono">{String(i + 1).padStart(2, '0')}</span>
            <span className="preset-title">{p.title}</span>
            <span className="preset-desc">{p.desc}</span>
            <span className="preset-run mono">실행 ▸</span>
          </button>
        ))}
      </section>

      <dl className="spec mono">
        <div>
          <dt>분할·병합</dt>
          <dd>액면분할·병합·무상증자 자동 조정</dd>
        </div>
        <div>
          <dt>배당</dt>
          <dd>배당락일 기준 재투자 / 현금</dd>
        </div>
        <div>
          <dt>환율</dt>
          <dd>USD/KRW 일별 환산</dd>
        </div>
        <div>
          <dt>벤치마크</dt>
          <dd>KOSPI · S&P 500 · S&P 500 TR</dd>
        </div>
      </dl>
    </div>
  )
}

function Skeleton() {
  return (
    <div className="skeleton" aria-busy="true" aria-label="계산 중">
      <div className="sk sk-title" />
      <div className="sk sk-kpi" />
      <div className="sk sk-board" />
      <p className="muted mono center">FETCHING PRICE HISTORY… 처음 조회하는 종목은 몇 초 걸릴 수 있어요</p>
    </div>
  )
}
