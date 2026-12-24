import { useEffect, useMemo, useState } from 'react'
import { fetchKrRisk, fetchValue, type KrRisk, type ValueCheck, type ValueReport } from '../api'
import { ownerEarningsOption, qualityOption } from '../charts'
import EChart from '../components/EChart'
import { fmtLocal } from '../components/Dividends'
import { Panel } from '../components/Panel'
import StockPicker, { usePicked } from '../components/StockPicker'
import { moneyShort, pct, type Currency } from '../format'
import { navigate } from '../router'
import type { ChartTheme } from '../theme'

const DEFAULTS = ['KO', 'AAPL', '005930.KS', 'GOOGL']

const STATUS: Record<ValueCheck['status'], { icon: string; label: string }> = {
  pass: { icon: '✓', label: '통과' },
  warn: { icon: '!', label: '주의' },
  fail: { icon: '✕', label: '미달' },
  na: { icon: '–', label: '해당 없음' },
}

const ccyOf = (r: ValueReport): Currency => (r.currency === 'KRW' ? 'KRW' : 'USD')

/** Two-stage owner-earnings DCF, same as the backend. */
export function dcf(base: number, growth: number, discount: number, terminal: number, years = 10): number | null {
  if (!(base > 0) || discount <= terminal) return null
  let pv = 0
  let oe = base
  for (let t = 1; t <= years; t++) {
    oe *= 1 + growth
    pv += oe / (1 + discount) ** t
  }
  return pv + (oe * (1 + terminal)) / (discount - terminal) / (1 + discount) ** years
}

function checkValue(c: ValueCheck): string {
  const v = c.value
  if (v == null) return '–'
  switch (c.key) {
    case 'debt':
      return v === 0 ? '무차입' : `순이익 ${v.toFixed(1)}년 치`
    case 'owner_earnings':
    case 'capex':
      return `순이익의 ${pct(v, false)}`
    case 'retained':
      return `1원당 ${v.toFixed(2)}원`
    case 'shares':
    case 'earnings':
      return `연 ${pct(v, true)}`
    default:
      return pct(v, false)
  }
}

function verdict(r: ValueReport): { quality: string; price: string; tone: string } {
  const q = r.score_max ? (r.score ?? 0) / r.score_max : 0
  const quality = q >= 0.8 ? '훌륭한 사업' : q >= 0.6 ? '괜찮은 사업' : '평범하거나 까다로운 사업'
  const m = r.valuation?.margin_of_safety
  const price = m == null ? '가격 판단 보류' : m >= 0.25 ? '안전마진이 충분한 가격' : m >= 0 ? '내재가치 근처 가격' : '내재가치보다 비싼 가격'
  const tone = q >= 0.8 && (m ?? -1) >= 0.25 ? 'good' : q >= 0.6 && (m ?? -1) >= 0 ? 'ok' : 'meh'
  return { quality, price, tone }
}

export default function ValuePage({ active, t }: { active: boolean; t: ChartTheme }) {
  const { symbols, add, remove, max, added } = usePicked('backtest.lookup.value', DEFAULTS, active)
  const [names, setNames] = useState<Record<string, string>>({})
  const [data, setData] = useState<Record<string, ValueReport>>({})
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [sel, setSel] = useState('')
  useEffect(() => {
    if (added) setSel(added)
  }, [added])

  const key = symbols.join(',')
  useEffect(() => {
    if (!active || !key) return
    const missing = key.split(',').filter((s) => !data[s])
    if (!missing.length) return
    const ctl = new AbortController()
    setLoading(true)
    setError(null)
    fetchValue(missing, ctl.signal)
      .then((items) => setData((d) => ({ ...d, ...items })))
      .catch((e) => (e as Error).name !== 'AbortError' && setError((e as Error).message || '불러오지 못했어요.'))
      .finally(() => setLoading(false))
    return () => ctl.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, active])

  // ownership-related warning signs exist for Korean stocks only
  const [risks, setRisks] = useState<Record<string, KrRisk | null>>({})
  const krKey = symbols.filter((s) => /\.(KS|KQ)$/.test(s)).join(',')
  useEffect(() => {
    if (!active || !krKey) return
    const missing = krKey.split(',').filter((s) => !(s in risks))
    if (!missing.length) return
    const ctl = new AbortController()
    fetchKrRisk(missing, ctl.signal)
      .then((items) => setRisks((r) => ({ ...r, ...Object.fromEntries(missing.map((s) => [s, items[s] ?? null])) })))
      .catch(() => {}) // extra information: the checklist works without it
    return () => ctl.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [krKey, active])

  const name = (s: string) => data[s]?.name ?? names[s] ?? s.replace(/\.(KS|KQ)$/, '')
  const rows = symbols.map((s) => data[s]).filter(Boolean) as ValueReport[]
  const cur = rows.find((r) => r.symbol === sel && r.available) ?? rows.find((r) => r.available)

  return (
    <div className="page">
      <header className="page-head">
        <h1>가치투자 체크리스트</h1>
        <p>
          훌륭한 기업을 적당한 가격에. 버핏이 기업을 볼 때 따지는 것들을 재무제표 숫자로 점검해요. 먼저 사업이 좋은지 보고, 그다음
          지금 가격이 내재가치보다 충분히 싼지(안전마진) 봅니다.
        </p>
      </header>

      <StockPicker
        symbols={symbols}
        names={Object.fromEntries(symbols.map((s) => [s, name(s)]))}
        max={max}
        onAdd={(s, n) => {
          setNames((x) => ({ ...x, [s]: n }))
          add(s)
          setSel(s)
        }}
        onRemove={remove}
        backtestName="가치투자 후보"
      />

      {error && <p className="run-error">{error}</p>}
      {!symbols.length ? (
        <div className="panel empty-panel">위 검색창에서 종목을 추가하세요.</div>
      ) : (
        <Panel
          title="한눈에 비교"
          note="재무제표는 Yahoo Finance 연간 자료(최근 4~5개 회계연도)예요. 내재가치는 오너 어닝을 10년 성장 + 영구 성장으로 할인한 값(할인율 10%)이고, 아래 상세에서 가정을 바꿔 볼 수 있어요. 은행·보험은 부채 항목을 빼고 봅니다."
        >
          <div className="table-wrap">
            <table className="tbl value-tbl clickable">
              <thead>
                <tr>
                  <th scope="col">종목</th>
                  <th scope="col">버핏 점수</th>
                  <th scope="col">ROE 평균</th>
                  <th scope="col">영업이익률</th>
                  <th scope="col">오너 어닝 수익률</th>
                  <th scope="col">PER</th>
                  <th scope="col">PBR</th>
                  <th scope="col">안전마진</th>
                  <th scope="col">10년 연평균</th>
                </tr>
              </thead>
              <tbody>
                {symbols.map((s) => {
                  const r = data[s]
                  if (!r || !r.available)
                    return (
                      <tr key={s}>
                        <th scope="row" className="name-cell">
                          <span>
                            {name(s)}
                            <small>{s.replace(/\.(KS|KQ)$/, '')}</small>
                          </span>
                        </th>
                        <td colSpan={8} className="muted center">
                          {!r ? (loading ? '재무제표 불러오는 중…' : '–') : r.reason}
                        </td>
                      </tr>
                    )
                  const by = Object.fromEntries((r.checks ?? []).map((c) => [c.key, c]))
                  const v = r.valuation
                  const mos = v?.margin_of_safety
                  return (
                    <tr
                      key={s}
                      className={cur?.symbol === s ? 'focus' : ''}
                      onClick={() => setSel(s)}
                      onKeyDown={(e) => e.key === 'Enter' && setSel(s)}
                      tabIndex={0}
                    >
                      <th scope="row" className="name-cell">
                        <span>
                          {r.name}
                          <small>{s.replace(/\.(KS|KQ)$/, '')}</small>
                        </span>
                      </th>
                      <td>
                        <ScoreBar r={r} />
                      </td>
                      <td>{pct(by.roe?.value ?? null, false)}</td>
                      <td>{pct(by.operating_margin?.value ?? null, false)}</td>
                      <td>{pct(v?.owner_earnings_yield ?? null, false)}</td>
                      <td>{v?.pe ? `${v.pe.toFixed(1)}배` : '–'}</td>
                      <td>{v?.pb ? `${v.pb.toFixed(1)}배` : '–'}</td>
                      <td className={mos == null ? '' : mos >= 0 ? 'up em' : 'down'}>{mos == null ? '–' : pct(mos, true)}</td>
                      <td>{pct(r.cagr_10y ?? null, true)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </Panel>
      )}

      {cur && <ValueDetail key={cur.symbol} r={cur} t={t} risk={risks[cur.symbol] ?? null} />}
    </div>
  )
}

function ScoreBar({ r }: { r: ValueReport }) {
  const q = r.score_max ? (r.score ?? 0) / r.score_max : 0
  return (
    <span className="score-bar" title={`${r.score} / ${r.score_max} (주의는 0.5점)`}>
      <span className="score-track" aria-hidden>
        <i style={{ width: `${Math.round(q * 100)}%` }} className={q >= 0.8 ? 'good' : q >= 0.6 ? 'ok' : 'meh'} />
      </span>
      <b>
        {r.score}
        <small>/{r.score_max}</small>
      </b>
    </span>
  )
}

/** Ownership and listing-structure signs, kept out of the Buffett score. */
function RiskSignals({ risk }: { risk: KrRisk }) {
  const warns = risk.signals.filter((s) => s.status === 'warn').length
  return (
    <div className="sub-chart">
      <div className="sub-chart-head">
        <h4>한국 주식 구조 점검</h4>
        <span className="muted">{warns ? `주의 ${warns}개` : '눈에 띄는 위험 신호 없음'} · 버핏 점수에는 넣지 않아요</span>
        {risk.group && (
          <button type="button" className="ghost-btn sm" onClick={() => navigate('/groups', `?g=${risk.group}`)}>
            {risk.group_name} 그룹 구조 보기 →
          </button>
        )}
      </div>
      <div className="checklist">
        {risk.signals.map((s) => (
          <div key={s.key} className={`check-card ${s.status === 'warn' ? 'warn' : 'pass'}`}>
            <div className="check-head">
              <span className="check-icon" aria-hidden>
                {s.status === 'warn' ? '!' : '✓'}
              </span>
              <span className="check-title">{s.title}</span>
              <span className="check-status">{s.status === 'warn' ? '주의' : '양호'}</span>
            </div>
            <strong className="check-value sm">{s.value}</strong>
            <p>{s.why}</p>
          </div>
        ))}
      </div>
    </div>
  )
}

function ValueDetail({ r, t, risk }: { r: ValueReport; t: ChartTheme; risk: KrRisk | null }) {
  const ccy = ccyOf(r)
  const v = r.valuation
  const rows = r.annual ?? []
  const quality = useMemo(() => qualityOption(rows, t), [rows, t])
  const earnings = useMemo(() => ownerEarningsOption(rows, ccy, t), [rows, ccy, t])
  const vd = verdict(r)

  return (
    <Panel
      title={`${r.name} — 버핏의 눈으로`}
      aside={
        <span className="panel-aside">
          {r.first_year}~{r.last_year} 회계연도{r.industry ? ` · ${r.industry}` : ''}
        </span>
      }
    >
      <div className={`verdict ${vd.tone}`}>
        <ScoreBar r={r} />
        <p>
          <strong>{vd.quality}</strong>, 지금은 <strong>{vd.price}</strong>이에요.
          {r.cagr_10y != null && (
            <>
              {' '}
              10년 전에 사서 배당을 재투자하며 들고 있었다면 연평균 <strong>{pct(r.cagr_10y, true)}</strong>
              {r.cagr_20y != null && <> (20년 {pct(r.cagr_20y, true)})</>}였어요.
            </>
          )}
        </p>
      </div>

      <div className="checklist">
        {(r.checks ?? []).map((c) => (
          <div key={c.key} className={`check-card ${c.status}`}>
            <div className="check-head">
              <span className="check-icon" aria-hidden>
                {STATUS[c.status].icon}
              </span>
              <span className="check-title">{c.title}</span>
              <span className="check-status">{STATUS[c.status].label}</span>
            </div>
            <strong className="check-value">{checkValue(c)}</strong>
            <CheckExtra c={c} ccy={ccy} />
            <p>{c.why}</p>
          </div>
        ))}
      </div>

      {risk && risk.signals.length > 0 && <RiskSignals risk={risk} />}

      <div className="sub-chart-grid">
        <div className="sub-chart">
          <div className="sub-chart-head">
            <h4>수익성</h4>
            <span className="muted">높고 꾸준할수록 해자가 있다는 신호</span>
          </div>
          <EChart option={quality} height={230} ariaLabel={`${r.name} ROE와 이익률`} />
        </div>
        <div className="sub-chart">
          <div className="sub-chart-head">
            <h4>순이익 vs 오너 어닝</h4>
            <span className="muted">오너 어닝 = 순이익 + 감가상각 − 설비투자</span>
          </div>
          <EChart option={earnings} height={230} ariaLabel={`${r.name} 순이익과 오너 어닝`} />
        </div>
      </div>

      {v && !v.note ? <IntrinsicValue r={r} /> : <p className="muted">{v?.note ?? '가치평가에 필요한 자료가 부족해요.'}</p>}
    </Panel>
  )
}

function CheckExtra({ c, ccy }: { c: ValueCheck; ccy: Currency }) {
  const d = c.detail
  if (c.key === 'roe' && d.min != null) return <small>최저 {pct(d.min as number, false)} · {d.years}년</small>
  if (c.key === 'operating_margin' && d.sd != null) return <small>흔들림(표준편차) {pct(d.sd as number, false)}p</small>
  if (c.key === 'debt' && d.debt != null)
    return (
      <small>
        총부채 {moneyShort(d.debt as number, ccy)}
        {d.debt_to_equity != null && ` · 자본 대비 ${pct(d.debt_to_equity as number, false)}`}
      </small>
    )
  if (c.key === 'earnings') return <small>{d.all_positive ? `${d.years}년 모두 흑자` : '적자 연도 있음'}</small>
  if (c.key === 'owner_earnings' && d.latest != null) return <small>최근 {moneyShort(d.latest as number, ccy)}</small>
  if (c.key === 'retained' && d.retained != null)
    return (
      <small>
        남긴 이익 {moneyShort(d.retained as number, ccy)} → 시총 {moneyShort((d.market_value_added as number) ?? 0, ccy)}
      </small>
    )
  if (c.key === 'shares' && d.first != null)
    return (
      <small>
        {((d.first as number) / 1e6).toLocaleString('ko-KR', { maximumFractionDigits: 0 })}백만 →{' '}
        {((d.last as number) / 1e6).toLocaleString('ko-KR', { maximumFractionDigits: 0 })}백만 주
      </small>
    )
  return null
}

function IntrinsicValue({ r }: { r: ValueReport }) {
  const v = r.valuation!
  const ccy = ccyOf(r)
  const [growth, setGrowth] = useState(v.suggested_growth)
  const [discount, setDiscount] = useState(v.discount)
  const [terminal, setTerminal] = useState(v.terminal)
  const base = v.owner_earnings_base ?? 0
  const shares = v.shares ?? 0
  const perShare = (g: number, d: number) => {
    const pv = dcf(base, g, d, terminal)
    return pv != null && shares ? (pv + v.net_cash) / shares : null
  }
  const iv = perShare(growth, discount)
  const price = r.price ?? 0
  const mos = iv && iv > 0 ? 1 - price / iv : null
  const buyBelow = iv ? iv * 0.75 : null
  const gs = [growth - 0.04, growth - 0.02, growth, growth + 0.02].map((g) => Math.max(0, +g.toFixed(4)))
  const ds = [0.08, 0.1, 0.12]

  const slider = (label: string, value: number, set: (n: number) => void, min: number, max: number, hint: string) => (
    <label className="dcf-input">
      <span>
        {label} <b>{pct(value, false)}</b>
      </span>
      <input type="range" min={min} max={max} step={0.005} value={value} onChange={(e) => set(Number(e.target.value))} />
      <small>{hint}</small>
    </label>
  )

  return (
    <div className="sub-chart">
      <div className="sub-chart-head">
        <h4>내재가치와 안전마진</h4>
        <span className="muted">가정을 움직여 보세요 · 보수적일수록 안전합니다</span>
      </div>
      <div className="dcf">
        <div className="dcf-inputs">
          {slider(
            '향후 10년 성장률',
            growth,
            setGrowth,
            0,
            0.2,
            `과거: 오너 어닝 ${pct(v.growth_history.owner_earnings, true)}, 순이익 ${pct(v.growth_history.net_income, true)}/년`,
          )}
          {slider('할인율 (기대 수익률)', discount, setDiscount, 0.06, 0.15, '버핏은 장기 국채 금리보다 넉넉히 높게 잡아요')}
          {slider('10년 뒤 영구 성장률', terminal, setTerminal, 0, 0.04, '경제 성장률 수준 이하로')}
          <p className="muted small">
            기준 오너 어닝(최근 3년 평균) {moneyShort(base, ccy)} · 순현금 {moneyShort(v.net_cash, ccy)} · 주식 수{' '}
            {(shares / 1e6).toLocaleString('ko-KR', { maximumFractionDigits: 0 })}백만 주
          </p>
        </div>
        <div className="dcf-result">
          <div>
            <span>주당 내재가치</span>
            <strong>{iv != null ? fmtLocal(iv, ccy) : '–'}</strong>
          </div>
          <div>
            <span>현재가</span>
            <strong>{fmtLocal(price, ccy)}</strong>
          </div>
          <div>
            <span>안전마진</span>
            <strong className={mos == null ? '' : mos >= 0 ? 'up' : 'down'}>{mos == null ? '–' : pct(mos, true)}</strong>
          </div>
          <div>
            <span>이 가격 아래면 매수 고려</span>
            <strong>{buyBelow != null ? fmtLocal(buyBelow, ccy) : '–'}</strong>
            <small>내재가치에서 25% 깎은 값</small>
          </div>
        </div>
      </div>
      <div className="table-wrap">
        <table className="tbl sens-tbl">
          <caption>성장률 × 할인율에 따른 주당 내재가치 (현재가 {fmtLocal(price, ccy)})</caption>
          <thead>
            <tr>
              <th scope="col">성장률 \ 할인율</th>
              {ds.map((d) => (
                <th key={d} scope="col">
                  {pct(d, false)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {gs.map((g) => (
              <tr key={g}>
                <th scope="row">{pct(g, false)}</th>
                {ds.map((d) => {
                  const x = perShare(g, d)
                  return (
                    <td key={d} className={x == null ? '' : x >= price ? 'up' : 'down'}>
                      {x != null ? fmtLocal(x, ccy) : '–'}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted small">
        내재가치는 계산이 아니라 추정이에요. 그래서 가치투자자는 숫자를 정밀하게 맞히기보다 대략 맞히는 데 만족하고, 가정이
        틀려도 버틸 만큼 넉넉한 안전마진이 있을 때만 삽니다. 투자 판단의 근거로 쓰지 마세요.
      </p>
    </div>
  )
}
