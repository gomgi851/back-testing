import type { BacktestResult, SeriesResult } from '../api'
import { money, moneyShort, pct } from '../format'
import { Panel } from './Panel'

export default function GainPanel({ r, s }: { r: BacktestResult; s: SeriesResult }) {
  const ccy = r.meta.base_currency
  const rows = (s.holdings ?? []).flatMap(({ symbol, name, gain }) =>
    gain ? [{ symbol, name, ...gain, total: gain.price + gain.dividend + gain.fx }] : [],
  )
  // A running server may still return the previous response format.
  if (!rows.length || rows.length !== s.holdings?.length) return null

  rows.sort((a, b) => b.total - a.total)
  const max = Math.max(...rows.map((x) => Math.abs(x.total)))
  const showFx = rows.some((x) => r.assets.some((a) => a.symbol === x.symbol && a.currency !== ccy))
  const showDividend = rows.some((x) => x.dividend !== 0)
  const sum = (key: 'price' | 'dividend' | 'fx' | 'total') => rows.reduce((n, x) => n + x[key], 0)
  const zero = (v: number) => Math.abs(v) < (ccy === 'KRW' ? 0.5 : 0.005)

  function amount(v: number, highlight = false, bar = false) {
    if (zero(v)) return <td>–</td>
    const tone = v > 0 ? 'up' : 'down'
    const sign = v > 0 ? '+' : '-'
    const abs = Math.abs(v)
    return (
      <td className={highlight ? tone : undefined} title={sign + money(abs, ccy)}>
        {bar && (
          <span className="share-bar" aria-hidden="true">
            <i style={{ width: (abs / max) * 100 + '%', background: 'var(--' + tone + ')' }} />
          </span>
        )}
        {sign + (ccy === 'USD' && abs < 1 ? money(abs, ccy) : moneyShort(abs, ccy))}
      </td>
    )
  }

  function row(name: string, { total, price, dividend, fx }: Omit<typeof rows[number], 'symbol' | 'name'>, symbol?: string) {
    return (
      <tr key={symbol}>
        <th scope="row" className="name-cell" title={symbol ? name + " (" + symbol + ")" : undefined}><span>{name}</span></th>
        {amount(total, true, !!symbol)}
        <td>{zero(total) ? '–' : pct(total / s.metrics.total_contributed, true)}</td>
        {amount(price)}
        {showDividend && amount(dividend)}
        {showFx && amount(fx)}
      </tr>
    )
  }

  return (
    <Panel
      title="수익이 난 곳"
      note="최종 평가액에서 납입 원금을 뺀 손익을 매일 거래 전 보유 수량에 따라 나눴어요. 원금 대비는 각 손익을 총 납입 원금으로 나눈 값이에요. 주가와 환율이 함께 변한 효과는 절반씩 나눠요. 배당은 받은 날의 환율로 계산하고, 재투자한 주식의 이후 가격과 환율 변동은 각각 주가와 환율에 반영해요."
    >
      <div className="table-wrap">
        <table className="tbl tight attribution">
          <thead>
            <tr>
              <th scope="col">종목</th><th scope="col">합계</th><th scope="col">원금 대비</th><th scope="col">주가</th>
              {showDividend && <th scope="col">배당</th>}
              {showFx && <th scope="col">환율</th>}
            </tr>
          </thead>
          <tbody>{rows.map((x) => row(x.name, x, x.symbol))}</tbody>
          {rows.length > 1 && (
            <tfoot>{row('합계', { total: sum('total'), price: sum('price'), dividend: sum('dividend'), fx: sum('fx') })}</tfoot>
          )}
        </table>
      </div>
    </Panel>
  )
}
