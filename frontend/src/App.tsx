import { useEffect, useRef, useState, type MouseEvent } from 'react'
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
import CancelPage from './pages/CancelPage'
import DividendsPage from './pages/DividendsPage'
import GroupsPage from './pages/GroupsPage'
import RankingPage from './pages/RankingPage'
import ScreenPage from './pages/ScreenPage'
import StockPage from './pages/StockPage'
import ValuePage from './pages/ValuePage'
import ValueupPage from './pages/ValueupPage'
import { MENU, info, navigate, onBacktestLoad, useRoute, type Page } from './router'
import { theme } from './theme'

const initial = loadInitialConfig()

const menuOf = (page: Page) => MENU.find((m) => m.pages.includes(page))!
const title = (page: Page) => (menuOf(page).pages.length > 1 ? `${menuOf(page).label} ${info(page).label}` : info(page).label)

export default function App() {
  const page = useRoute()
  // pages stay mounted after their first visit so results survive tab switches
  const [visited, setVisited] = useState<Set<Page>>(() => new Set([page]))
  useEffect(() => setVisited((v) => (v.has(page) ? v : new Set(v).add(page))), [page])
  useEffect(() => {
    document.title = `${title(page)} · BACKTEST`
  }, [page])
  const lastHash = useRef(location.hash) // the backtest's #c=… settings, restored when coming back
  const [cfg, setCfg] = useState<Config>(initial.cfg)
  const [result, setResult] = useState<BacktestResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [shared, setShared] = useState(false)
  const abortRef = useRef<AbortController | null>(null)
  const mainRef = useRef<HTMLElement>(null)

  const ran = useRef(false)
  const run = async (c: Config = cfg, scroll = true) => {
    ran.current = true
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
      if (!scroll) return
      if (window.matchMedia('(max-width: 1023px)').matches) {
        requestAnimationFrame(() => mainRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
      } else {
        window.scrollTo({ top: 0, behavior: 'smooth' })
      }
    } catch (e) {
      if ((e as Error).name !== 'AbortError') setError((e as Error).message || '백테스트에 실패했어요.')
    } finally {
      if (abortRef.current === ctl) setLoading(false)
    }
  }

  useEffect(() => {
    if (page === 'backtest' && !ran.current && !initial.fresh) run(initial.cfg, false)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page])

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

  // each menu entry opens the tab used last
  const lastTab = useRef<Record<string, Page>>({})
  lastTab.current[menuOf(page).label] = page
  const link = (to: Page) => ({
    href: info(to).path,
    onClick: (e: MouseEvent) => {
      if (e.metaKey || e.ctrlKey || e.shiftKey) return
      e.preventDefault()
      if (page === 'backtest' && location.hash) lastHash.current = location.hash
      navigate(info(to).path, to === 'backtest' ? lastHash.current : '')
    },
  })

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
          BACKTEST
        </a>
        <nav className="nav" aria-label="메뉴">
          {MENU.map((m) => {
            const on = m.pages.includes(page)
            return (
              <a key={m.label} {...link(lastTab.current[m.label] ?? m.pages[0])} className={on ? 'on' : ''} aria-current={on ? 'page' : undefined}>
                {m.label}
              </a>
            )
          })}
        </nav>
        {loading && (
          <span className="status busy" role="status">
            계산 중…
          </span>
        )}
      </header>

      {menuOf(page).pages.length > 1 && (
        <nav className="subnav" aria-label={menuOf(page).label}>
          {menuOf(page).pages.map((p) => (
            <a key={p} {...link(p)} className={page === p ? 'on' : ''} aria-current={page === p ? 'page' : undefined}>
              {info(p).label}
            </a>
          ))}
        </nav>
      )}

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
          <Footer extra="세금·수수료 미반영" />
        </main>
      </div>

      {visited.has('stock') && (
        <main className="page-main" hidden={page !== 'stock'}>
          <StockPage active={page === 'stock'} t={theme} />
          <Footer />
        </main>
      )}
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
      {visited.has('cancel') && (
        <main className="page-main" hidden={page !== 'cancel'}>
          <CancelPage active={page === 'cancel'} />
          <Footer />
        </main>
      )}
      {visited.has('valueup') && (
        <main className="page-main" hidden={page !== 'valueup'}>
          <ValueupPage active={page === 'valueup'} />
          <Footer />
        </main>
      )}
      {visited.has('screen') && (
        <main className="page-main" hidden={page !== 'screen'}>
          <ScreenPage active={page === 'screen'} />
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

function Footer({ extra }: { extra?: string }) {
  return (
    <footer className="footer">
      <span>{extra ? `${extra} · ` : ''}투자 판단의 근거로 사용하지 마세요</span>
      <span>Yahoo Finance · KRX KIND · Naver · WiseReport · NASDAQ Trader</span>
    </footer>
  )
}

function Welcome({ onPreset }: { onPreset: (k: string) => void }) {
  return (
    <div className="welcome">
      <h1>
        과거에 이 포트폴리오에 투자했다면,
        <br />
        지금 얼마가 됐을까?
      </h1>

      <section className="preset-list" aria-label="예시 포트폴리오">
        {PRESETS.map((p) => (
          <button key={p.key} type="button" className="preset-row" onClick={() => onPreset(p.key)}>
            <span className="preset-title">{p.title}</span>
            <span className="preset-desc">{p.desc}</span>
          </button>
        ))}
      </section>
    </div>
  )
}

function Skeleton() {
  return (
    <div className="skeleton" aria-busy="true" aria-label="계산 중">
      <div className="sk sk-title" />
      <div className="sk sk-kpi" />
      <div className="sk sk-board" />
      <p className="muted center">주가를 불러오는 중…</p>
    </div>
  )
}
