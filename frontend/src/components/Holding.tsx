import { useMemo, useState } from 'react'
import type { BacktestResult } from '../api'
import { rollingOption } from '../charts'
import { pct } from '../format'
import type { ChartTheme } from '../theme'
import EChart from './EChart'
import { Panel, Seg, SeriesSelect } from './Panel'

const share = (n: number, total: number) => pct(total ? n / total : null)

function summarize(cagr: number[]) {
  const v = [...cagr].sort((a, b) => a - b)
  const mid = v.length >> 1
  return {
    worst: v[0],
    median: v.length % 2 ? v[mid] : (v[mid - 1] + v[mid]) / 2,
    best: v[v.length - 1],
    loss: v.filter((x) => x < 0).length,
  }
}

/** How the outcome depended on when you bought and how long you held. */
export default function HoldingTab({ r, t }: { r: BacktestResult; t: ChartTheme }) {
  const [key, setKey] = useState(r.series[0].key)
  const s = r.series.find((x) => x.key === key) ?? r.series[0]
  const others = r.series.filter((x) => x.key !== s.key)
  const lengths = Object.keys(s.rolling).sort((a, b) => Number(a) - Number(b))
  const [pick, setPick] = useState('3')
  const years = lengths.includes(pick) ? pick : lengths[lengths.length - 1]
  const chart = useMemo(() => (years ? rollingOption(r, t, years, s.key) : null), [r, t, years, s.key])

  if (!chart) return <p className="muted center pad">보유 기간을 비교하려면 2년 넘는 기간이 필요해요.</p>

  return (
    <>
      <Panel
        title="보유 기간별 결과"
        aside={<SeriesSelect series={r.series} value={s.key} onChange={setKey} />}
        note="매달 말에 사서 정해진 기간만큼 들고 있었을 때의 연평균 수익률을 모두 모은 값이에요. 적립금은 빼고 계산해요. 기간이 서로 겹쳐서, 긴 보유 기간은 실제로 독립된 사례가 몇 개 안 돼요. 코스피와 S&P 500은 배당이 빠진 가격지수라 실제보다 낮게 나와요."
      >
        <div className="table-wrap">
          <table className="tbl tight">
            <thead>
              <tr>
                <th scope="col">보유</th>
                <th scope="col">손실 난 비율</th>
                <th scope="col">최악 (연)</th>
                <th scope="col">중간 (연)</th>
                <th scope="col">최고 (연)</th>
                {others.map((o) => (
                  <th scope="col" key={o.key}>
                    {o.name} 이긴 비율
                  </th>
                ))}
                <th scope="col">사례</th>
              </tr>
            </thead>
            <tbody>
              {lengths.map((y) => {
                const c = s.rolling[y].cagr
                const x = summarize(c)
                return (
                  <tr key={y}>
                    <th scope="row">{y}년</th>
                    <td className="em">{share(x.loss, c.length)}</td>
                    <td className={x.worst < 0 ? 'down' : ''}>{pct(x.worst, true)}</td>
                    <td className={x.median < 0 ? 'down em' : 'em'}>{pct(x.median, true)}</td>
                    <td className={x.best < 0 ? 'down' : ''}>{pct(x.best, true)}</td>
                    {others.map((o) => (
                      <td key={o.key}>{share(c.filter((v, i) => v > o.rolling[y].cagr[i]).length, c.length)}</td>
                    ))}
                    <td className="muted">{c.length}번</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </Panel>
      <Panel
        title="산 시점별 연평균 수익률"
        aside={<Seg label="보유 기간" value={years} onChange={setPick} options={lengths.map((y) => [y, `${y}년`])} />}
      >
        <EChart option={chart} height={300} ariaLabel={`산 시점별 ${years}년 보유 연평균 수익률`} />
      </Panel>
    </>
  )
}

/** Monthly-return correlation between the holdings. */
export function CorrelationPanel({ r, t }: { r: BacktestResult; t: ChartTheme }) {
  const c = r.correlation
  if (!c) return null
  const name = (s: string) => r.assets.find((a) => a.symbol === s)?.name ?? s
  // English fund names are cut to the same few letters; their tickers are not
  const label = (s: string) => (/[가-힣]/.test(name(s)) ? name(s) : s.replace(/\.(KS|KQ)$/, ''))
  const cell = (v: number | null, self: boolean) =>
    v == null || self
      ? undefined
      : { background: `color-mix(in oklab, ${v >= 0 ? t.series[0] : t.series[6]} ${Math.round(Math.abs(v) * 65)}%, transparent)` }
  return (
    <Panel
      title="같이 움직이는 정도"
      note={`월간 수익률의 상관계수예요(기준통화 환산, ${c.months}개월). 1에 가까우면 같이 오르내리고, 0에 가까우면 따로 움직여 분산 효과가 커요. 음수는 반대로 움직였다는 뜻이에요.`}
    >
      <div className="table-wrap">
        <table className="tbl heat corr">
          <thead>
            <tr>
              <th />
              {c.symbols.map((s) => (
                <th scope="col" key={s} title={name(s)}>
                  <span>{label(s)}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {c.matrix.map((row, i) => (
              <tr key={c.symbols[i]}>
                <th scope="row" title={name(c.symbols[i])}>
                  <span>{label(c.symbols[i])}</span>
                </th>
                {row.map((v, j) => (
                  <td key={c.symbols[j]} style={cell(v, i === j)} className={i === j ? 'muted' : ''}>
                    {v == null ? '–' : i === j ? '1' : v.toFixed(2)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  )
}
