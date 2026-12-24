import { useEffect, useMemo, useState } from 'react'
import { fetchDiscounts, type Discount } from '../api'
import { discountOption } from '../charts'
import { moneyShort, pct } from '../format'
import type { ChartTheme } from '../theme'
import EChart from './EChart'
import { Panel } from './Panel'

/** Weeks of data a line needs to say anything. */
const LINE = 13
/** Life insurers hold part of their stakes for policyholders. */
const INSURERS = new Set(['032830', '000810', '088350'])

const gapText = (v: number | null) => (v == null ? '–' : v < 0 ? `할증 ${pct(-v)}` : pct(v))
function change(c: Discount) {
  if (c.year_ago == null) return '–'
  const d = (c.now - c.year_ago) * 100
  return Math.abs(d) < 1 ? '비슷' : `${Math.abs(d).toFixed(1)}%p ${d > 0 ? '확대' : '축소'}`
}

/** Range over the period as a line, its mean as a tick, a year ago hollow and now filled. */
function Range({ c }: { c: Discount }) {
  if (c.low == null || c.high == null || c.mean == null || c.year_ago == null) return <>–</>
  const x = (v: number) => 14 + 160 * Math.min(1, Math.max(0, v))
  return (
    <svg className="gap-strip" viewBox="0 0 180 24" width="180" height="24" role="img" aria-label={`최저 ${gapText(c.low)}, 최고 ${gapText(c.high)}, 평균 ${gapText(c.mean)}`}>
      <line x1="14" x2="174" y1="12" y2="12" className="axis" />
      <line x1={x(c.low)} x2={x(c.high)} y1="12" y2="12" className="span" />
      <line x1={x(c.mean)} x2={x(c.mean)} y1="6" y2="18" className="mean" />
      {c.low < 0 && <path d="M6 7 L1 12 L6 17" className="beyond" />}
      <circle cx={x(c.year_ago)} cy="12" r="4" className="then" />
      <circle cx={x(c.now)} cy="12" r="4.5" className="now" />
    </svg>
  )
}

export default function Discounts({ group, root, active, t }: { group: string; root: string; active: boolean; t: ChartTheme }) {
  const [rows, setRows] = useState<Discount[] | null>(null)
  const [missing, setMissing] = useState<string[]>([])
  const [error, setError] = useState(false)
  const [tries, setTries] = useState(0)
  const [picked, setPicked] = useState<string | null>(null)
  useEffect(() => {
    if (!active || rows) return
    const ctl = new AbortController()
    let timer: number | undefined
    fetchDiscounts(group, ctl.signal)
      .then((r) => {
        setRows(r.companies)
        setMissing(r.missing)
        setError(false)
      })
      .catch((e) => {
        if ((e as Error).name === 'AbortError') return
        setError(true)
        timer = window.setTimeout(() => setTries((n) => n + 1), 15_000)
      })
    return () => {
      ctl.abort()
      window.clearTimeout(timer)
    }
  }, [group, active, rows, tries])

  const lines = useMemo(() => (rows ?? []).filter((c) => c.dates.length >= LINE), [rows])
  const focus = picked ?? lines.find((c) => c.code === root)?.code ?? lines[0]?.code ?? null
  const option = useMemo(() => (lines.length ? discountOption(lines, focus, t) : null), [lines, focus, t])
  if (rows && !rows.length && !missing.length) return null
  return (
    <Panel
      title="보유 지분 대비 할인율"
      aside={<span className="panel-aside">주 1회, 최근 3년</span>}
      note="할인율은 1 − 시가총액 ÷ 가진 상장사 지분의 가치예요. 지금 가진 지분이 과거에도 같았다고 보고 주가만 바꿔 계산한 근사값이라, 그사이 지분을 사고팔았거나 증자를 했다면 실제와 달라요. 두산로보틱스 매각은 반영했고, SK, LS, HS효성은 지분을 크게 늘린 뒤부터 그려요. 회사가 소각한 자기주식은 소각 전까지 시가총액에 넣었어요. 자체 사업, 비상장 자회사, 빚, 우선주는 넣지 않았어요. 회사가 인적분할했거나 비중 10% 이상인 자회사가 새로 상장했으면 그날부터 그려요. 할인율은 자회사 주가가 떨어져도 줄어들어서 시총과 지분 가치가 1년 동안 얼마나 변했는지 함께 적었어요. 띠의 선은 기간 중 최저와 최고, 눈금은 평균, 빈 점은 1년 전, 찬 점은 지금이고, 왼쪽 꺾쇠는 할증이었던 때가 있다는 뜻이에요."
    >
      {error ? (
        <p className="run-error">주가 자료를 불러오지 못했어요. 잠시 뒤 다시 받아요.</p>
      ) : !rows ? (
        <p className="muted center chart-wait">불러오는 중…</p>
      ) : (
        <>
          {option && <EChart option={option} height={260} ariaLabel={`보유 지분 대비 할인율: ${lines.map((c) => `${c.name} ${gapText(c.now)}`).join(', ')}`} onPick={setPicked} />}
          {rows.length > 0 && (
            <div className="table-wrap">
              <table className="tbl clickable gap-tbl">
                <thead>
                  <tr>
                    <th scope="col">회사</th>
                    <th scope="col">지금</th>
                    <th scope="col">1년 전</th>
                    <th scope="col">1년 변화</th>
                    <th scope="col">시총 1년</th>
                    <th scope="col">지분 가치 1년</th>
                    <th scope="col">평균</th>
                    <th scope="col" className="gap-range">
                      <span>0%</span>
                      <span>100%</span>
                    </th>
                    <th scope="col">가장 큰 지분</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((c) => (
                      <tr key={c.code} className={c.code === focus ? 'focus' : ''} onClick={() => setPicked(c.code)}>
                        <th scope="row" className="name-cell">
                          <span>
                            <button type="button" className="row-btn" aria-pressed={c.code === focus}>
                              {c.name}
                            </button>
                            <small>
                              {[c.since && `${c.start.slice(0, 7).replace('-', '.')}부터`, INSURERS.has(c.code) && '보험 계약자 몫 포함'].filter(Boolean).join(', ') || c.code}
                            </small>
                          </span>
                        </th>
                        <td className="em" title={`시총 ${moneyShort(c.cap, 'KRW')}, 지분 가치 ${moneyShort(c.stakes, 'KRW')}`}>
                          {gapText(c.now)}
                        </td>
                        <td>{gapText(c.year_ago)}</td>
                        <td>{change(c)}</td>
                        <td>{pct(c.cap_change)}</td>
                        <td>{pct(c.stakes_change)}</td>
                        <td>{gapText(c.mean)}</td>
                        <td className="gap-range">
                          <Range c={c} />
                        </td>
                        <td>
                          {c.top.name} {(c.top.share * 100).toFixed(0)}%
                        </td>
                      </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {missing.length > 0 && <p className="muted">주가를 받지 못한 회사: {missing.join(', ')}</p>}
        </>
      )}
    </Panel>
  )
}
