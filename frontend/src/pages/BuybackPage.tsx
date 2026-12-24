import { useState } from 'react'
import { ShareholderReturnPanel } from '../components/Dividends'
import StockPicker, { usePicked } from '../components/StockPicker'
import type { ChartTheme } from '../theme'

const DEFAULTS = ['005930.KS', '000660.KS', 'AAPL', 'MSFT']

export default function BuybackPage({ active, t }: { active: boolean; t: ChartTheme }) {
  const { symbols, add, remove, max } = usePicked('backtest.lookup.buyback', DEFAULTS, active)
  const [names, setNames] = useState<Record<string, string>>({})

  return (
    <div className="page">
      <header className="page-head">
        <h1>주주환원·자사주</h1>
      </header>
      <StockPicker
        symbols={symbols}
        names={names}
        max={max}
        onAdd={(s, n) => {
          setNames((x) => ({ ...x, [s]: n }))
          add(s)
        }}
        onRemove={remove}
        backtestName="주주환원 조회 종목"
      />
      {symbols.length ? (
        active && <ShareholderReturnPanel symbols={symbols} names={names} t={t} onNames={(n) => setNames((x) => ({ ...n, ...x }))} />
      ) : (
        <div className="panel empty-panel">종목을 추가하세요</div>
      )}
    </div>
  )
}
