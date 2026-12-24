import { useState, type CSSProperties, type Dispatch, type ReactNode, type SetStateAction } from 'react'
import {
  BENCHMARK_OPTIONS,
  MAX_ASSETS,
  MAX_PORTFOLIOS,
  PRESETS,
  deleteSaved,
  equalWeights,
  listSaved,
  loadSaved,
  newId,
  parseNum,
  saveNamed,
  weightSum,
  yearsAgo,
  type Config,
  type PortfolioCfg,
  type SavedEntry,
} from '../config'
import { moneyKo, REBALANCE_LABEL } from '../format'
import SymbolSearch, { symbolTag } from './SymbolSearch'

type Props = {
  cfg: Config
  setCfg: Dispatch<SetStateAction<Config>>
  colors: string[]
  loading: boolean
  error: string | null
  onRun: () => void
  onPreset: (key: string) => void
  onLoad: (cfg: Config) => void
}

const PERIODS = [
  { label: '5년', years: 5 },
  { label: '10년', years: 10 },
  { label: '15년', years: 15 },
  { label: '20년', years: 20 },
  { label: '최대', years: 0 },
]

export default function Builder({ cfg, setCfg, colors, loading, error, onRun, onPreset, onLoad }: Props) {
  const [saved, setSaved] = useState<SavedEntry[]>(listSaved)
  const [justSaved, setJustSaved] = useState(false)
  const save = () => {
    setSaved(saveNamed(cfg))
    setJustSaved(true)
    setTimeout(() => setJustSaved(false), 1500)
  }
  const [activeIdx, setActiveIdx] = useState(0)
  const idx = Math.min(activeIdx, cfg.portfolios.length - 1)
  const pf = cfg.portfolios[idx]
  const color = colors[idx]

  const set = (patch: Partial<Config>) => setCfg((c) => ({ ...c, ...patch }))
  const setPf = (fn: (p: PortfolioCfg) => PortfolioCfg) =>
    setCfg((c) => ({ ...c, portfolios: c.portfolios.map((p, i) => (i === idx ? fn(p) : p)) }))

  const sum = weightSum(pf)
  const sumOk = Math.abs(sum - 100) < 0.01
  const activePeriod = PERIODS.find((p) => (p.years ? cfg.start === yearsAgo(p.years) : cfg.start === ''))

  const freq = { none: '', monthly: '매월', quarterly: '분기마다', annual: '매년' }[cfg.contributionFrequency]
  const summary = {
    period: `${cfg.start ? cfg.start.slice(0, 7).replace('-', '.') : '처음'}부터${cfg.end ? ` ${cfg.end.slice(0, 7).replace('-', '.')}까지` : ''}`,
    money: `${moneyKo(parseNum(cfg.initial) || 0, cfg.baseCurrency)}${freq ? `, ${freq} ${moneyKo(parseNum(cfg.contribution) || 0, cfg.baseCurrency)}` : ''}`,
    rules: `${REBALANCE_LABEL[cfg.rebalance]}, 배당 ${cfg.dividends === 'reinvest' ? '재투자' : '현금'}`,
    benchmarks: BENCHMARK_OPTIONS.filter((x) => cfg.benchmarks.includes(x.symbol)).map((x) => x.name).join(', ') || '없음',
  }

  return (
    <aside className="builder" aria-label="포트폴리오 설정">
      <div className="builder-scroll">
        {saved.length > 0 && (
          <div className="saved-row">
            <ul className="chips-list saved-list" aria-label="저장한 포트폴리오">
              {saved.map((e) => (
                <li key={e.id} className="stock-chip">
                  <button
                    type="button"
                    className="saved-load"
                    aria-label={`${e.name} 불러와서 실행`}
                    title={`${e.saved_at} 저장 · ${e.count}종목 — 불러와서 실행`}
                    onClick={() => {
                      const c = loadSaved(e.id)
                      if (c) onLoad(c)
                    }}
                  >
                    {e.name}
                  </button>
                  <button type="button" aria-label={`${e.name} 저장 삭제`} onClick={() => setSaved(deleteSaved(e.id))}>
                    ×
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* ---- portfolio tabs: only when comparing several ---- */}
        {cfg.portfolios.length > 1 && (
          <div className="pf-tabs" role="tablist" aria-label="포트폴리오">
            {cfg.portfolios.map((p, i) => {
              const ok = Math.abs(weightSum(p) - 100) < 0.01
              return (
                <button
                  key={p.id}
                  role="tab"
                  aria-selected={i === idx}
                  className={`pf-tab ${i === idx ? 'on' : ''}`}
                  style={{ '--pf': colors[i] } as CSSProperties}
                  onClick={() => setActiveIdx(i)}
                >
                  <span className="pf-dot" aria-hidden />
                  <span className="pf-tab-name">{p.name || `포트폴리오 ${i + 1}`}</span>
                  {!ok && <span className="pf-warn" title="비중 합계가 100%가 아닙니다" aria-label="비중 확인 필요" />}
                </button>
              )
            })}
          </div>
        )}

        {/* ---- active portfolio ---- */}
        <section className="pf-panel" style={{ '--pf': color } as CSSProperties}>
          <div className="pf-title-row">
            {cfg.portfolios.length > 1 && <span className="pf-dot" aria-hidden />}
            <input
              className="pf-title"
              value={pf.name}
              maxLength={40}
              aria-label="포트폴리오 이름"
              onChange={(e) => setPf((p) => ({ ...p, name: e.target.value }))}
            />
            {cfg.portfolios.length > 1 && (
              <button
                type="button"
                className="text-btn danger"
                onClick={() => {
                  setCfg((c) => ({ ...c, portfolios: c.portfolios.filter((_, i) => i !== idx) }))
                  setActiveIdx(Math.max(0, idx - 1))
                }}
              >
                삭제
              </button>
            )}
            <button type="button" className="ghost-btn" onClick={save} disabled={!pf.assets.length}>
              {justSaved ? '저장됨' : '저장'}
            </button>
            <select
              className="preset-select"
              value=""
              aria-label="예시 포트폴리오 불러오기"
              onChange={(e) => e.target.value && onPreset(e.target.value)}
            >
              <option value="">예시</option>
              {PRESETS.map((p) => (
                <option key={p.key} value={p.key}>
                  {p.title}
                </option>
              ))}
            </select>
          </div>

          <SymbolSearch
            exclude={pf.assets.map((x) => x.symbol)}
            disabled={pf.assets.length >= MAX_ASSETS}
            onPick={(s) =>
              setPf((p) => {
                if (p.assets.some((x) => x.symbol === s.symbol)) return p
                const remaining = Math.max(0, +(100 - weightSum(p)).toFixed(2))
                return {
                  ...p,
                  assets: [
                    ...p.assets,
                    {
                      id: newId(),
                      symbol: s.symbol,
                      name: s.alias || s.name,
                      tag: symbolTag(s),
                      weight: remaining > 0 ? String(remaining) : '',
                    },
                  ],
                }
              })
            }
          />

          {pf.assets.length === 0 ? (
            <p className="pf-empty">
              종목을 검색해서 담으세요
            </p>
          ) : (
            <ul className="assets">
              {pf.assets.map((x) => {
                const w = parseNum(x.weight || '0') || 0
                const setW = (v: string) =>
                  setPf((p) => ({
                    ...p,
                    assets: p.assets.map((y) => (y.id === x.id ? { ...y, weight: v } : y)),
                  }))
                return (
                  <li key={x.id} className="asset">
                    <div className="asset-info">
                      <span className="asset-name" title={x.name}>
                        {x.name}
                      </span>
                      <span className="asset-sub">
                        {x.symbol.replace(/\.(KS|KQ)$/, '')}
                        {x.tag && ` · ${x.tag}`}
                      </span>
                    </div>
                    <label className="weight">
                      <input
                        inputMode="decimal"
                        value={x.weight}
                        placeholder="0"
                        aria-label={`${x.name} 비중`}
                        onFocus={(e) => e.target.select()}
                        onKeyDown={(e) => {
                          if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return
                          e.preventDefault()
                          const step = (e.shiftKey ? 10 : 1) * (e.key === 'ArrowUp' ? 1 : -1)
                          setW(String(Math.min(100, Math.max(0, +(w + step).toFixed(2)))))
                        }}
                        onChange={(e) => setW(e.target.value.replace(/[^0-9.]/g, ''))}
                      />
                      <span>%</span>
                    </label>
                    <button
                      type="button"
                      className="x-btn"
                      aria-label={`${x.name} 삭제`}
                      onClick={() => setPf((p) => ({ ...p, assets: p.assets.filter((y) => y.id !== x.id) }))}
                    >
                      <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden>
                        <path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
                      </svg>
                    </button>
                  </li>
                )
              })}
            </ul>
          )}

          {pf.assets.length > 0 && (
            <div className={`sum-row ${sumOk ? 'ok' : 'bad'}`}>
              <span className="sum-text">
                {sumOk ? '합계 100%' : sum > 100 ? `${+(sum - 100).toFixed(2)}% 초과` : `${+(100 - sum).toFixed(2)}% 남음`}
              </span>
              {pf.assets.length > 1 && (
                <button type="button" className="text-btn" onClick={() => setPf(equalWeights)}>
                  균등 배분
                </button>
              )}
            </div>
          )}

          {cfg.portfolios.length < MAX_PORTFOLIOS && (
            <button
              type="button"
              className="add-compare"
              onClick={() => {
                setCfg((c) => ({
                  ...c,
                  portfolios: [...c.portfolios, { id: newId(), name: `비교 ${c.portfolios.length}`, assets: [] }],
                }))
                setActiveIdx(cfg.portfolios.length)
              }}
            >
              + 비교할 포트폴리오 추가 <span>(선택, 최대 {MAX_PORTFOLIOS}개)</span>
            </button>
          )}
        </section>

        {/* ---- settings ---- */}
        <Setting title="기간" value={summary.period}>
          <div className="chips" role="group" aria-label="기간 빠른 선택">
            {PERIODS.map((p) => (
              <button
                key={p.label}
                type="button"
                className={`chip ${activePeriod === p ? 'on' : ''}`}
                onClick={() => set({ start: p.years ? yearsAgo(p.years) : '', end: '' })}
              >
                {p.label}
              </button>
            ))}
          </div>
          <div className="date-row">
            <input type="date" aria-label="시작일" value={cfg.start} onChange={(e) => set({ start: e.target.value })} />
            <span aria-hidden>~</span>
            <input type="date" aria-label="종료일" value={cfg.end} onChange={(e) => set({ end: e.target.value })} />
          </div>
        </Setting>

        <Setting title="투자금" value={summary.money}>
          <MoneyInput
            label="초기 투자금"
            value={cfg.initial}
            ccy={cfg.baseCurrency}
            onChange={(v) => set({ initial: v })}
          />
          <Segmented
            label="정기 적립"
            value={cfg.contributionFrequency}
            onChange={(v) => set({ contributionFrequency: v })}
            options={[
              ['none', '없음'],
              ['monthly', '매월'],
              ['quarterly', '분기'],
              ['annual', '매년'],
            ]}
          />
          {cfg.contributionFrequency !== 'none' && (
            <MoneyInput
              label="회당 적립금"
              value={cfg.contribution}
              ccy={cfg.baseCurrency}
              onChange={(v) => set({ contribution: v })}
            />
          )}
        </Setting>

        <Setting title="운용" value={summary.rules}>
          <Segmented
            label="리밸런싱"
            value={cfg.rebalance}
            onChange={(v) => set({ rebalance: v })}
            options={[
              ['none', '안 함'],
              ['monthly', '월'],
              ['quarterly', '분기'],
              ['semiannual', '반기'],
              ['annual', '연'],
            ]}
          />
          <Segmented
            label="배당금"
            value={cfg.dividends}
            onChange={(v) => set({ dividends: v })}
            options={[
              ['reinvest', '재투자'],
              ['cash', '현금 보유'],
            ]}
          />
          <Segmented
            label="기준 통화"
            value={cfg.baseCurrency}
            onChange={(v) => set({ baseCurrency: v })}
            options={[
              ['KRW', '원화 ₩'],
              ['USD', '달러 $'],
            ]}
          />
        </Setting>

        <Setting title="비교 지수" value={summary.benchmarks}>
          <div className="chips wrap">
            {BENCHMARK_OPTIONS.map((b) => {
              const on = cfg.benchmarks.includes(b.symbol)
              return (
                <button
                  key={b.symbol}
                  type="button"
                  aria-pressed={on}
                  className={`chip ${on ? 'on' : ''}`}
                  title={b.hint}
                  onClick={() =>
                    set({
                      benchmarks: on
                        ? cfg.benchmarks.filter((s) => s !== b.symbol)
                        : BENCHMARK_OPTIONS.map((o) => o.symbol).filter(
                            (s) => s === b.symbol || cfg.benchmarks.includes(s),
                          ),
                    })
                  }
                >
                  {on && (
                    <svg viewBox="0 0 16 16" width="12" height="12" aria-hidden>
                      <path d="M3 8.5l3 3 7-7" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
                    </svg>
                  )}
                  {b.name}
                </button>
              )
            })}
          </div>
        </Setting>
      </div>

      <div className="builder-foot">
        {error && (
          <p className="run-error" role="alert">
            {error}
          </p>
        )}
        <button type="button" className="run-btn" onClick={onRun} disabled={loading}>
          {loading ? (
            <>
              <span className="spinner" aria-hidden /> 계산 중…
            </>
          ) : (
            '백테스트 실행'
          )}
        </button>
      </div>
    </aside>
  )
}

/** One line per setting showing its current value; opening one closes the others. */
function Setting({ title, value, children }: { title: string; value: string; children: ReactNode }) {
  return (
    <details className="setting" name="backtest-setting">
      <summary>
        <span>{title}</span>
        <span>{value}</span>
      </summary>
      <div className="setting-body">{children}</div>
    </details>
  )
}

function Segmented<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: T
  options: [T, string][]
  onChange: (v: T) => void
}) {
  return (
    <div className="field">
      <span className="field-label">{label}</span>
      <div className="segmented" role="radiogroup" aria-label={label}>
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
    </div>
  )
}

function MoneyInput({
  label,
  value,
  ccy,
  onChange,
}: {
  label: string
  value: string
  ccy: 'KRW' | 'USD'
  onChange: (v: string) => void
}) {
  const n = parseNum(value)
  return (
    <label className="field">
      <span className="field-label">
        {label}
        {n > 0 && <span className="field-aside">{moneyKo(n, ccy)}</span>}
      </span>
      <div className="money">
        {ccy === 'USD' && <span className="money-unit">$</span>}
        <input
          inputMode="numeric"
          value={group(value)}
          onChange={(e) => onChange(e.target.value.replace(/[^0-9.]/g, ''))}
        />
        {ccy === 'KRW' && <span className="money-unit">원</span>}
      </div>
    </label>
  )
}

function group(s: string): string {
  if (!s) return ''
  const [int, frac] = s.split('.')
  const g = int.replace(/^0+(?=\d)/, '').replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  return frac !== undefined ? `${g}.${frac}` : g
}
