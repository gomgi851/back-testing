import { useEffect, useId, useMemo, useState } from 'react'
import { runBacktest, type BacktestResult } from '../api'
import { growthOption, seriesColor } from '../charts'
import { moneyKo, pct } from '../format'
import { sendToBacktest } from '../router'
import type { ChartTheme } from '../theme'
import EChart from './EChart'
import { Panel, Seg } from './Panel'

const VIDEO = 'https://www.youtube.com/watch?v=E9LKMTaQ8Vo'
const W = 132
const H = 46

type Box = { id: string; x: number; y: number; name: string; sub?: string; kind?: 'people' | 'unlisted' }
type Link = [from: string, to: string, label?: string, blocked?: boolean]

/** A small fixed ownership picture in the look of OwnershipChart. The owner is above, or beside with an arrow. */
export function Structure({ boxes, links, label }: { boxes: Box[]; links: Link[]; label: string }) {
  const arrow = useId()
  const at = Object.fromEntries(boxes.map((b) => [b.id, b]))
  const width = Math.max(...boxes.map((b) => b.x)) + W
  const height = Math.max(...boxes.map((b) => b.y)) + H
  return (
    <svg className="own-svg fix-map" viewBox={`-2 -2 ${width + 4} ${height + 4}`} style={{ width: '100%', maxWidth: `calc(${width + 4}px * var(--map-scale, 1.2))` }} role="img" aria-label={label}>
      <defs>
        <marker id={arrow} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0 0 8 4 0 8z" fill="var(--mark)" />
        </marker>
      </defs>
      {links.map(([from, to, text, blocked]) => {
        const a = at[from]
        const b = at[to]
        const ax = a.x + W / 2
        const bx = b.x + W / 2
        const beside = a.y === b.y
        const down = b.y > a.y
        const right = b.x > a.x
        const [y1, y2] = down ? [a.y + H, b.y] : [a.y, b.y + H]
        const mid = (y1 + y2) / 2
        // up to another column: leave from the side, so the line stays clear of the ones coming down
        const around = !down && !beside && ax !== bx
        const d = beside ? `M${right ? a.x + W : a.x} ${a.y + H / 2}H${right ? b.x : b.x + W}` : around ? `M${right ? a.x + W : a.x} ${a.y + H / 2}H${bx}V${y2}` : `M${ax} ${y1}V${mid}H${bx}V${y2}`
        // an owner of several companies: the figure stands at each company, otherwise at the owner
        const atChild = links.filter((l) => l[0] === from).length > 1
        const [tx, ty] = beside ? [(ax + bx) / 2, a.y + H / 2 - 9] : around ? [bx + 7, y2 + 20] : atChild ? [bx + 7, y2 - 8] : [ax + 7, down ? y1 + 16 : y1 - 8]
        return (
          <g key={from + to} className={blocked ? 'fix-blocked' : ''}>
            <path className="own-line" d={d} markerEnd={`url(#${arrow})`} />
            {text && (
              <text className="fix-pct" x={tx} y={ty} textAnchor={beside ? 'middle' : 'start'}>
                {text}
              </text>
            )}
          </g>
        )
      })}
      {boxes.map((b) => (
        <g key={b.id} className={`own-node ${b.kind ?? ''}`} transform={`translate(${b.x},${b.y})`}>
          <rect width={W} height={H} rx={8} />
          <text className="own-name" x={12} y={b.sub ? 19 : 28}>
            {b.name}
          </text>
          {b.sub && (
            <text className="own-sub" x={12} y={36}>
              {b.sub}
            </text>
          )}
        </g>
      ))}
    </svg>
  )
}

type Part = { v: number; text: string; tone?: 'me' | 'warn' }
/** Rows of stacked bars, all on the same 0–100 scale. */
function Bars({ rows }: { rows: { label: string; parts: Part[] }[] }) {
  return (
    <dl className="fix-bars">
      {rows.map((r) => (
        <div key={r.label}>
          <dt>{r.label}</dt>
          <dd>
            {r.parts.map((p) => (
              <span key={p.text} className={p.tone ?? ''} style={{ flexBasis: `${p.v}%` }}>
                {p.text}
              </span>
            ))}
          </dd>
        </div>
      ))}
    </dl>
  )
}

/** One company per row: a bar with its figure behind it. */
function Values({ rows, max, unit = '%' }: { rows: [label: string, v: number, me?: boolean][]; max: number; unit?: string }) {
  return (
    <dl className="fix-values">
      {rows.map(([label, v, me]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>
            <i className={me ? 'me' : ''} style={{ width: `${(v / max) * 100}%` }} />
            <b>
              {v.toLocaleString('ko-KR')}
              {unit}
            </b>
          </dd>
        </div>
      ))}
    </dl>
  )
}

const Said = ({ at }: { at: string }) => {
  const [m, s] = at.split(':').map(Number)
  return (
    <a className="fix-said" href={`${VIDEO}&t=${m * 60 + s}s`} target="_blank" rel="noreferrer">
      인터뷰 {at}
    </a>
  )
}
const Sources = ({ list }: { list: [string, string][] }) => (
  <p className="fix-src">
    출처
    {list.map(([name, url]) => (
      <a key={url} href={url} target="_blank" rel="noreferrer">
        {name}
      </a>
    ))}
  </p>
)

/** Plain figures in columns; the first column names the row, the last one is what counts. */
function Figures({ head, rows }: { head: string[]; rows: string[][] }) {
  return (
    <table className="fix-table">
      <thead>
        <tr>
          {head.map((h) => (
            <th key={h} scope="col">
              {h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map(([name, ...cells]) => (
          <tr key={name}>
            <th scope="row">{name}</th>
            {cells.map((c, i) => (
              <td key={i}>{c}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Causes() {
  return (
    <Panel
      title="김용범이 꼽은 저평가의 두 원인"
      aside={
        <a className="fix-said" href={VIDEO} target="_blank" rel="noreferrer">
          삼프로TV 인터뷰 (2022.12)
        </a>
      }
      note="2022년 12월 11일 공개된 삼프로TV 인터뷰를 자동 자막으로 읽고 요약했어요. 발언을 그대로 옮긴 것이 아니니 정확한 표현은 시각 링크로 확인하세요. 지분 30%와 배당 100억 원은 이해를 돕는 예시예요. 세금 60은 최고세율 50%에 최대주주 할증을 더한 60%를 가정한 예시예요."
    >
      <div className="fix-cols">
        <article>
          <h4>회사 돈을 자기 돈으로 여긴다</h4>
          <Bars
            rows={[
              { label: '100억 원을 배당하면', parts: [{ v: 30, text: '대주주 30억', tone: 'me' }, { v: 70, text: '일반주주 70억' }] },
              { label: '회사에 쌓아 두면', parts: [{ v: 100, text: '회사에 남는 100억, 쓸 곳은 경영진이 정함' }] },
            ]}
          />
          <p>
            경영권이 있어도 재산에 대한 권리는 지분만큼이에요. 그런데 회사가 번 돈을 모두 자기 것으로 착각하면, 배당은 내 돈을 남에게 나눠 주는 일처럼 느껴집니다. 투자할 곳의
            수익률이 정말 높아서 배당을 미루는 경우와는 구분해야 해요.
          </p>
          <p>대주주가 따로 챙기면 주변 사람도 따라 챙기고 성실한 직원은 힘이 빠져, 결국 대주주에게도 손해라고 했어요.</p>
          <Said at="41:45" /> <Said at="52:16" />
        </article>
        <article>
          <h4>승계를 앞두면 주가 상승이 반갑지 않다</h4>
          <Bars
            rows={[
              { label: '주식 100을 물려받고 세금 60을 나눠 내면', parts: [{ v: 40, text: '남는 몫 40', tone: 'me' }, { v: 60, text: '낼 세금 60', tone: 'warn' }] },
              { label: '그사이 주가가 40% 떨어지면', parts: [{ v: 60, text: '낼 세금 60, 남는 몫 0', tone: 'warn' }] },
            ]}
          />
          <p>
            지분을 전부 물려받으면 자기 돈 40에 빚 60으로 주식을 산 것과 같은 처지가 된다는 비유예요. 그래서 상식적인 대주주도 승계 전에는 주주환원과 주가 상승을 꺼리게 되고, 일반주주와
            이해가 정면으로 부딪칩니다.
          </p>
          <Said at="10:47" />
        </article>
      </div>
    </Panel>
  )
}

const MERITZ = { symbol: '138040.KS', name: '메리츠금융지주', tag: 'KOSPI' }
// announced after the close on 11-21 and limit-up from the open on 11-22, when few could buy
const COMPARE_FROM = '2022-11-23'

function MeritzChart({ t }: { t: ChartTheme }) {
  const [r, setR] = useState<BacktestResult | null>(null)
  const [error, setError] = useState(false)
  useEffect(() => {
    const ctl = new AbortController()
    runBacktest(
      {
        portfolios: [{ name: MERITZ.name, allocations: [{ symbol: MERITZ.symbol, weight: 100 }] }],
        benchmarks: ['^KS11'],
        start: COMPARE_FROM,
        end: null,
        initial_amount: 10_000_000,
        contribution_amount: 0,
        contribution_frequency: 'none',
        rebalance: 'none',
        dividends: 'reinvest',
        base_currency: 'KRW',
      },
      ctl.signal,
    )
      .then(setR)
      .catch((e) => (e as Error).name !== 'AbortError' && setError(true))
    return () => ctl.abort()
  }, [])
  const option = useMemo(() => (r ? growthOption(r, t, false) : null), [r, t])
  return (
    <div className="sub-chart">
      <div className="sub-chart-head">
        <h4>상한가 다음 날 1,000만 원을 샀다면</h4>
        <button type="button" className="ghost-btn sm" onClick={() => sendToBacktest({ name: MERITZ.name, assets: [MERITZ], start: COMPARE_FROM })}>
          백테스트
        </button>
      </div>
      {error && <p className="run-error">주가를 불러오지 못했어요.</p>}
      {!r && !error && <p className="muted chart-wait">주가를 불러오는 중…</p>}
      {r && option && (
        <>
          <p className="fix-legend">
            {r.series.map((s) => (
              <span key={s.key}>
                <i style={{ background: seriesColor(s, t) }} />
                {s.name} {s.name === MERITZ.name ? '(배당 재투자)' : '(배당 제외)'} <b>{moneyKo(s.metrics.final_value, 'KRW')}</b> {pct(s.metrics.final_value / 10_000_000 - 1, true)}
              </span>
            ))}
          </p>
          <EChart option={option} height={280} ariaLabel="2022년 11월 23일 이후 메리츠금융지주와 코스피에 넣은 1,000만 원의 가치" />
        </>
      )}
    </div>
  )
}

function Meritz({ t }: { t: ChartTheme }) {
  return (
    <Panel
      id="fix-meritz"
      title="메리츠가 한 일: 상장사 셋을 하나로"
      note="지분율은 2022년 11월 발표와 2023년 4월 편입을 마친 때 기준이에요. 그 밖의 주주에는 자사주도 들어 있어요. 인터뷰에서는 조정호 회장 지분을 79%에서 47%로 말했지만, 여기서는 보도된 75.8%와 46.9%를 썼어요. 사업회사 몫은 지분율을 단순히 곱한 값이라 이것만으로 이익이나 손해를 가릴 수는 없어요. 교환한 주식은 1주 미만을 돈으로 주기 전 계산이에요. 발표는 2022년 11월 21일 장이 끝난 뒤 나왔고 22일은 개장하자마자 상한가라 사기 어려웠어서, 차트는 23일 종가에 산 값이에요. 교환 주식의 값은 21일 종가로 셈한 것이라 실제로 교환한 날의 손익과 달라요. 세금은 빼지 않았어요. 환원율은 회사의 2025년 이행현황 자료 기준이고, 2024년은 영문 자료에 53.1%로 적혀 있어요. 2025년 자사주는 매입을 맡긴 계약 금액이고, 2026년 1월 말까지 1조 2,200억 원어치를 샀어요. 주가에는 실적과 업황도 함께 들어 있어 구조 개편만의 효과가 아니에요."
    >
      <div className="fix-cols">
        <figure>
          <figcaption>2022년 11월, 상장사 3개</figcaption>
          <Structure
            label="개편 전: 조정호 회장이 메리츠금융지주 75.8%를, 지주가 메리츠화재 59.5%와 메리츠증권 53.4%를 보유. 세 회사 모두 상장"
            boxes={[
              { id: 'cho', x: 0, y: 0, name: '조정호 회장', kind: 'people' },
              { id: 'o1', x: 222, y: 0, name: '지주의 다른 주주', kind: 'unlisted' },
              { id: 'hold', x: 111, y: 100, name: '메리츠금융지주', sub: '상장' },
              { id: 'fire', x: 0, y: 200, name: '메리츠화재', sub: '상장' },
              { id: 'sec', x: 222, y: 200, name: '메리츠증권', sub: '상장' },
              { id: 'o2', x: 0, y: 290, name: '화재의 다른 주주', kind: 'unlisted' },
              { id: 'o3', x: 222, y: 290, name: '증권의 다른 주주', kind: 'unlisted' },
            ]}
            links={[
              ['cho', 'hold', '75.8%'],
              ['o1', 'hold', '24.2%'],
              ['hold', 'fire', '59.5%'],
              ['hold', 'sec', '53.4%'],
              ['o2', 'fire', '40.5%'],
              ['o3', 'sec', '46.6%'],
            ]}
          />
        </figure>
        <figure>
          <figcaption>2023년 4월, 상장사 1개</figcaption>
          <Structure
            label="개편 후: 조정호 회장 46.9%, 화재와 증권 주주를 포함한 그 밖의 주주 53.1%가 지주를 보유하고, 지주가 비상장이 된 화재와 증권을 100% 보유"
            boxes={[
              { id: 'cho', x: 0, y: 0, name: '조정호 회장', kind: 'people' },
              { id: 'o1', x: 222, y: 0, name: '지주의 다른 주주', sub: '화재·증권 주주 합류', kind: 'unlisted' },
              { id: 'hold', x: 111, y: 100, name: '메리츠금융지주', sub: '상장' },
              { id: 'fire', x: 0, y: 200, name: '메리츠화재', sub: '비상장', kind: 'unlisted' },
              { id: 'sec', x: 222, y: 200, name: '메리츠증권', sub: '비상장', kind: 'unlisted' },
            ]}
            links={[
              ['cho', 'hold', '46.9%'],
              ['o1', 'hold', '53.1%'],
              ['hold', 'fire', '100%'],
              ['hold', 'sec', '100%'],
            ]}
          />
        </figure>
      </div>

      <div className="fix-cols fix-gap">
        <article id="fix-give" tabIndex={-1}>
          <h4>기존 주주는 무엇을 받았나</h4>
          <Figures
            head={['1주를 내면', '받는 지주 주식', '내준 값', '받은 값']}
            rows={[
              ['화재', '1.2657주', '35,700원', '33,858원'],
              ['증권', '0.1607주', '4,520원', '4,300원'],
            ]}
          />
          <p>
            발표일 종가로 치면 두 회사 모두 받는 주식의 값이 5%쯤 낮았어요. 비율은 법이 정한 방식으로 계산했고, 김용범 부회장은 증권업의 낮은 평가를 혼자 벗어나기보다 합친 뒤 재평가를 노리는
            편이 낫다고 설명했어요. 비율이 공정한지와 합친 뒤 주가가 오를지는 따로 따져야 합니다.
          </p>
          <Said at="24:35" />
        </article>
        <article>
          <h4>조정호 회장의 몫</h4>
          <Figures
            head={['', '합치기 전', '합친 뒤']}
            rows={[
              ['지주', '75.8%', '46.9%'],
              ['화재', '45.1%', '46.9%'],
              ['증권', '40.5%', '46.9%'],
            ]}
          />
          <p>
            지주 지분은 크게 줄었지만, 지주를 거쳐 가진 화재와 증권의 몫은 오히려 조금 늘었어요. 그 뒤 자사주를 사서 없애면서 지주 지분은 2026년 3월 57.84%로 올라왔습니다.
          </p>
        </article>
        <article id="fix-flow" tabIndex={-1}>
          <h4>왜 합쳤나</h4>
          <ol className="fix-path">
            <li>화재 이익</li>
            <li>이듬해 3월 배당</li>
            <li>증권 유상증자</li>
            <li>투자</li>
          </ol>
          <p>
            화재의 여윳돈을 증권의 투자 기회로 옮기는 데 10개월에서 1년이 걸렸어요. 계열사끼리 거래할 때마다 어느 쪽 주주에게 불리하지 않은지도 따져야 했고요. 지주가 100%를 가지면 이
            과정이 짧아지고, 서로 다른 상장사 주주끼리 부딪칠 일도 줄어듭니다.
          </p>
          <Said at="15:38" />
        </article>
        <article id="fix-payout" tabIndex={-1}>
          <h4>순이익 중 주주환원에 배정한 비율</h4>
          <Bars
            rows={[
              { label: '2023년 51.2%: 자사주 6,400억, 배당 4,483억', parts: [{ v: 30.1, text: '자사주', tone: 'me' }, { v: 21.1, text: '배당' }] },
              { label: '2024년 53.2%: 자사주 1조, 배당 2,407억', parts: [{ v: 42.9, text: '자사주', tone: 'me' }, { v: 10.3, text: '배당' }] },
              { label: '2025년 61.7%: 자사주 매입 계약 1조 4,500억', parts: [{ v: 61.7, text: '자사주', tone: 'me' }] },
            ]}
          />
          <p>
            순이익의 50%를 돌려주되, 주가가 쌀수록 배당보다 자사주 매입·소각을 늘린다는 원칙이에요. 2025년 환원율은 61.7%였지만, 주가 변동과 배당을 합친
            총주주수익률은 8.8%였습니다. 많이 돌려주는 것과 주가가 오르는 것은 다른 일이에요.
          </p>
          <Said at="47:26" />
          <details className="fix-more">
            <summary>왜 원칙으로 못 박았나</summary>
            <Figures
              head={['쓰는 곳', '견줘 보는 수익률']}
              rows={[
                ['다시 투자', '사업에서 버는 수익률'],
                ['자사주 매입·소각', '예상 이익 ÷ 시가총액. 2025년 말 13.9%, 회사 기준은 10%'],
                ['현금배당', '주주가 다른 곳에서 벌 수익률'],
              ]}
            />
            <p>
              메리츠가 돈 쓸 곳을 고를 때 견주는 기준이에요. 2017년까지는 셋 중 가장 유리한 곳에 쓰면 된다고 봤어요. 그런데 2018~2020년 ROE가 좋은데도 주주 수익률이 부진하자, 주주환원을 따로 지킬 원칙으로 바꿨습니다.
            </p>
            <Said at="44:12" />
          </details>
        </article>
      </div>

      <h4 className="fix-gap">승계 포기에서 합치기까지</h4>
      <ol className="fix-steps">
        <li>
          <b>2018년</b>
          승계를 분석하다 대주주와 일반주주의 이해가 부딪친다는 걸 확인
          <Said at="9:58" />
        </li>
        <li>
          <b>2019년</b>
          조정호 회장이 승계하지 않기로 결정
          <Said at="11:35" />
        </li>
        <li>
          <b>2021년</b>
          화재와 증권 순이익 합계가 기준으로 삼은 1조 원을 넘어, 금융회사가 갖춰야 할 자본과 반대주주의 주식을 사 줄 돈을 감당할 수 있게 됨
          <Said at="18:55" />
        </li>
        <li>
          <b>2022년 11월</b>
          주식교환과 순이익 50% 환원 원칙을 함께 발표
          <Said at="47:26" />
        </li>
      </ol>
      <details className="fix-more">
        <summary>승계했다면 남았을 지주 지분</summary>
        <Bars
          rows={[
            { label: '합치기 전 75.8%를 물려주면', parts: [{ v: 30.3, text: '30.3%', tone: 'me' }, { v: 45.5, text: '팔 몫 45.5%', tone: 'warn' }] },
            { label: '합친 뒤 46.9%를 물려주면', parts: [{ v: 18.8, text: '18.8%', tone: 'me' }, { v: 28.1, text: '팔 몫 28.1%', tone: 'warn' }] },
          ]}
        />
        <p>60% 세금만큼 주식을 판다고 가정한 값이에요. 합치면 물려줄 지배력이 크게 줄어서, 승계를 포기해야 가능한 선택이었습니다.</p>
        <Said at="8:16" />
      </details>

      <MeritzChart t={t} />

      <div className="fix-counter">
        <h4>함께 봐야 할 점</h4>
        <ul>
          <li>
            인터뷰에서는 발표 전 보안이 잘 지켜졌다고 했지만, 금융당국은 2025년 7월 이 발표를 미리 알고 주식을 산 혐의로 메리츠화재 전 사장 등을 고발했어요. 2026년 1월에는 김용범 부회장
            사무실 압수수색이 보도됐습니다. 혐의가 확정된 것은 아니에요.
          </li>
          <li>
            2026년 9월 말까지 3년 연평균 주주수익률은 33.0%로, 국내 금융지주 48.2%보다 낮았어요. 상승은 첫 2년에 몰렸습니다.
          </li>
          <li>
            화재의 돈이 증권의 부동산 개발사업 대출(PF)로 쏠릴 수 있다는 우려도 나왔어요. 투자 심의는 함께 하되 결정은 각자 하고, 금융당국의 건전성 점검도 회사별로 받는다는 것이 답이었습니다. <Said at="26:59" />
          </li>
        </ul>
      </div>
      <Sources
        list={[
          ['발표 다음 날 주가', 'https://www.newsis.com/view/NISX20221122_0002095990'],
          ['교환비율·지분', 'https://www.hankookilbo.com/news/article/A2022112119280005602'],
          ['회장 지분 신고', 'https://kind.krx.co.kr/external/2026/03/30/001973/20260323010973/99602.htm'],
          ['회사 환원 자료', 'https://www.meritzgroup.com/commfiles/hld/attach/2026/20260212/202602121818100240025U.pdf#page=10'],
          ['주주수익률 비교', 'https://www.ngetnews.com/news/articleView.html?idxno=555801'],
          ['검찰 수사', 'https://www.insight.co.kr/news/537199'],
        ]}
      />
    </Panel>
  )
}

const CONDITIONS: { title: string; said: string; at: string; now: string; src: [string, string][] }[] = [
  {
    title: '적대적 M&A가 실제로 가능해야 한다',
    said: '경영권은 타고난 권리가 아니라 주주에게 계속 신임받아야 하는 자리예요. 법으로는 허용되지만 현실에서는 막혀 있으니, 경영을 못 하는 대주주를 일반주주가 견제할 실질적인 장치가 필요하다고 했어요.',
    at: '62:48',
    now: '정부는 12월 22일 적대적 M&A를 지나치게 막는 제도를 모두 점검하고, 인수 제안을 받은 회사가 이를 공시하고 의견을 밝히게 하겠다고 했어요. 경영권을 살 때 일반주주에게도 팔 기회를 주도록, 기존 지분을 합해 50%+1주까지 공개매수하게 하는 법안(의무공개매수)은 10월 1일 본회의 상정이 보류됐고, 위원회는 이 방식으로는 일반주주 보호가 부족할 수 있다고 했어요.',
    src: [
      ['제도 점검·공시', 'https://mt.co.kr/stock/2026/12/22/2026122209453453162'],
      ['의무공개매수', 'https://supple.kr/news/cmxcbf3f8iexgdgw0vtompsd7'],
      ['위원회 의견', 'https://view.asiae.co.kr/article/2026120720540558655'],
    ],
  },
  {
    title: '상속·증여세에 사회적 타협이 필요하다',
    said: '지금 세율은 양심적인 대주주마저 일반주주와 부딪치게 만든다고 봤어요. 대주주 개인을 탓하기보다 주가가 오르면 손해인 구조를 고치자는 뜻입니다.',
    at: '64:22',
    now: '주가를 눌러 세금을 줄이기 어렵게 하는 법이 12월 2일 국회를 통과해 2028년부터 적용돼요. 세율을 둘러싼 타협은 아직 과제로 남아 있어요.',
    src: [
      ['법안 통과', 'https://news.bizwatch.co.kr/article/market/2026/12/03/0001'],
      ['남은 과제', 'https://www.peoplewatch.co.kr/article/view/ppw202612030006'],
    ],
  },
  {
    title: '기업을 물려줄지, 돈을 물려줄지 먼저 정한다',
    said: '승계가 자녀와 회사 모두에 도움이 되는지 관성에서 벗어나 고민해 달라고 했어요. 이 결정만 내리면 나머지는 기술적인 문제라는 겁니다.',
    at: '64:40',
    now: '법으로 강제할 수 없는 대주주의 선택이에요. 메리츠는 2019년에 승계하지 않기로 정한 뒤 구조 개편을 준비했습니다.',
    src: [],
  },
]

function Conditions() {
  return (
    <Panel title="김용범이 제안한 해법 세 가지" note="지금 상황은 2026년 12월 27일에 보도로 확인했어요.">
      <p className="fix-lead">
        4년 뒤인 2026년 11월, 김용범 부회장은 대통령에게 직접 정책을 제안하는 자본시장 대전환 위원회의 위원장을 맡았어요. <a className="fix-said" href="https://www.hankookilbo.com/news/article/A2026112617310005676" target="_blank" rel="noreferrer">위원장 내정</a>
      </p>
      <div className="fix-conds">
        <div className="fix-cond head" aria-hidden>
          <span />
          <span>2022년 인터뷰</span>
          <span>2026년 지금</span>
        </div>
        {CONDITIONS.map((c) => (
          <article key={c.title} className="fix-cond">
            <h4>{c.title}</h4>
            <div>
              <span className="fix-when">2022년 인터뷰</span>
              <p>{c.said}</p>
              <Said at={c.at} />
            </div>
            <div>
              <span className="fix-when">2026년 지금</span>
              <p>{c.now}</p>
              {c.src.length > 0 && <Sources list={c.src} />}
            </div>
          </article>
        ))}
      </div>
      <p className="fix-close">
        바꾸는 방법으로는 큰 담론보다 본보기를 믿는다고 했어요. 대주주의 1주와 일반주주의 1주를 똑같이 대한 회사가 실제로 이득을 보면 다른 회사도 따라온다는 생각입니다. <Said at="65:10" />
      </p>
    </Panel>
  )
}

export type CaseKey = 'doosan' | 'dongwon' | 'zinc'
const CASES: [CaseKey, string][] = [
  ['doosan', '두산'],
  ['dongwon', '동원'],
  ['zinc', '고려아연'],
]

function Doosan() {
  return (
    <>
      <div className="fix-cols">
        <figure>
          <figcaption>2024년 7월, 개편 전</figcaption>
          <Structure
            label="개편 전: 두산이 두산에너빌리티 30.4%를, 두산에너빌리티가 두산밥캣 46.1%를 보유. 두산로보틱스는 두산의 자회사"
            boxes={[
              { id: 'd', x: 111, y: 0, name: '㈜두산', sub: '밥캣 간접 약 14%' },
              { id: 'e', x: 0, y: 100, name: '두산에너빌리티', sub: '상장' },
              { id: 'r', x: 222, y: 100, name: '두산로보틱스', sub: '영업손실 192억' },
              { id: 'b', x: 0, y: 200, name: '두산밥캣', sub: '영업이익 1.4조' },
            ]}
            links={[
              ['d', 'e', '30.4%'],
              ['d', 'r'],
              ['e', 'b', '46.1%'],
            ]}
          />
        </figure>
        <figure>
          <figcaption>처음 계획</figcaption>
          <Structure
            label="처음 계획: 두산이 합병한 두산로보틱스 42%를, 두산로보틱스가 상장폐지된 두산밥캣 100%를 보유"
            boxes={[
              { id: 'd', x: 111, y: 0, name: '㈜두산', sub: '밥캣 간접 42%' },
              { id: 'e', x: 0, y: 100, name: '두산에너빌리티', sub: '밥캣 지분 넘김' },
              { id: 'r', x: 222, y: 100, name: '두산로보틱스', sub: '상장' },
              { id: 'b', x: 222, y: 200, name: '두산밥캣', sub: '상장폐지', kind: 'unlisted' },
            ]}
            links={[
              ['d', 'e'],
              ['d', 'r', '42%'],
              ['r', 'b', '100%'],
            ]}
          />
        </figure>
        <article>
          <h4>천준범 부회장이 계산한 ㈜두산의 밥캣 지분</h4>
          <Values
            max={50}
            rows={[
              ['개편 전', 13.8],
              ['로보틱스를 상장 공모가로 쳤다면', 18.7],
              ['처음 계획, 로보틱스 시장가격 기준', 42, true],
            ]}
          />
        </article>
        <article>
          <h4>메리츠와 다른 점</h4>
          <Figures
            head={['', '대주주 간접 지분', '받는 주식']}
            rows={[
              ['메리츠화재', '45.1→46.9%', '메리츠금융지주'],
              ['메리츠증권', '40.5→46.9%', '메리츠금융지주'],
              ['두산밥캣', '약 14→42%', '두산로보틱스'],
            ]}
          />
        </article>
      </div>
      <div className="fix-text">
        <p>
          메리츠처럼 상장 자회사를 거둬들이는 개편이었지만, 2023년에 1조 3,899억 원을 번 두산밥캣 1주를 적자였던 두산로보틱스 0.63주로 바꿔 주는 안이었어요. 합병할 때는 대주주 지분이 오르는지만
          볼 것이 아니라, 그 대가로 일반주주가 어떤 주식을 얼마로 쳐서 받는지 봐야 합니다.
        </p>
        <p>
          <b>결과</b> 주주 반발과 금융감독원의 정정 요구가 이어지자 2024년 8월 29일 주식교환을 철회했고, 12월 10일에는 남은 분할합병도 접었어요.
        </p>
        <Sources
          list={[
            ['교환비율·철회', 'https://news.bizwatch.co.kr/article/industry/2024/08/30/0007'],
            ['천준범 한국기업거버넌스포럼 부회장', 'https://economist.co.kr/article/view/ecn202407230045'],
            ['최종 무산', 'https://www.dailian.co.kr/news/view/1439515/'],
          ]}
        />
      </div>
    </>
  )
}

function Dongwon() {
  return (
    <>
      <div className="fix-cols">
        <figure>
          <figcaption>합병 전</figcaption>
          <Structure
            label="합병 전: 김남정 부회장이 비상장 지주사 동원엔터프라이즈 68.3%를, 동원엔터프라이즈가 상장사 동원산업 62.7%를 보유"
            boxes={[
              { id: 'k', x: 0, y: 0, name: '김남정 부회장', kind: 'people' },
              { id: 'h', x: 0, y: 100, name: '엔터프라이즈', sub: '비상장 지주사', kind: 'unlisted' },
              { id: 'o', x: 222, y: 100, name: '그 밖의 주주', kind: 'unlisted' },
              { id: 's', x: 111, y: 200, name: '동원산업', sub: '상장' },
            ]}
            links={[
              ['k', 'h', '68.3%'],
              ['h', 's', '62.7%'],
              ['o', 's', '37.3%'],
            ]}
          />
        </figure>
        <figure>
          <figcaption>2022년 11월, 합병 후</figcaption>
          <Structure
            label="합병 후: 김남정 부회장이 지주사를 겸하는 동원산업을 직접 43.2% 보유"
            boxes={[
              { id: 'k', x: 0, y: 0, name: '김남정 부회장', kind: 'people' },
              { id: 'o', x: 222, y: 0, name: '그 밖의 주주', kind: 'unlisted' },
              { id: 's', x: 111, y: 100, name: '동원산업', sub: '상장, 지주사 겸함' },
            ]}
            links={[
              ['k', 's', '43.2%'],
              ['o', 's', '56.8%'],
            ]}
          />
        </figure>
        <article>
          <h4>동원산업 1주를 얼마로 쳤나</h4>
          <Values
            max={382140}
            unit="원"
            rows={[
              ['처음, 시장 가격 기준', 248961],
              ['변경, 자산가치 기준', 382140, true],
            ]}
          />
        </article>
        <article>
          <h4>김남정 부회장의 동원산업 지분, 발행주식 기준</h4>
          <Values
            max={100}
            rows={[
              ['합병 전, 지주사를 거친 간접 지분', 42.82],
              ['처음 계획대로였다면', 48.43],
              ['합병 직후 실제', 43.15, true],
            ]}
          />
        </article>
      </div>
      <div className="fix-text">
        <p>
          상장사 주가가 자산가치보다 쌀 때 시장 가격으로 합병하면, 비상장 지주사를 가진 대주주가 더 많은 주식을 받아요. 주주들이 대주주에게 유리한 비율이라고 비판하자 동원산업은 1주 가치를 53.5% 올려 잡고 합병비율을 1대
          3.84에서 1대 2.70으로 낮췄습니다.
        </p>
        <p>
          <b>결과</b> 합병비율을 바꾼 뒤 김남정 부회장의 지분은 처음 계획보다 5.28%p 낮은 43.15%가 됐어요. 합병하면서 회사가 가진 자사주가 7.25%에서 27.93%로 늘어, 합병 전후 지분율만으로 실제 몫을
          견주기는 어려워요. 그 뒤 자사주를 없애면서 2024년 5월 지분율은 59.88%가 됐습니다.
        </p>
        <Sources
          list={[
            ['비율 변경', 'https://economist.co.kr/article/view/ecn202205190034'],
            ['엔터프라이즈 지분', 'https://economist.co.kr/article/view/ecn202204260076'],
            ['합병 전후 지분', 'https://kind.krx.co.kr/external/2026/03/18/001675/20260318007758/11011.htm'],
            ['자사주 비율', 'https://kind.krx.co.kr/external/2022/11/02/000360/20221102000918/10810.htm'],
            ['합병 완료', 'https://www.dailian.co.kr/news/view/1169128/'],
          ]}
        />
      </div>
    </>
  )
}

function Zinc() {
  return (
    <>
      <div className="fix-cols">
        <figure>
          <figcaption>2025년 1월 임시주총: 손자회사로 만든 고리</figcaption>
          <Structure
            label="영풍이 고려아연 25.4%를, 고려아연이 호주 자회사 SMH 100%를, SMH가 SMC를, SMC가 영풍 10.3%를 보유하는 고리. 이를 근거로 영풍의 의결권을 제한"
            boxes={[
              { id: 'y', x: 0, y: 0, name: '영풍', sub: '최대주주' },
              { id: 'k', x: 268, y: 0, name: '고려아연', sub: '최윤범 회장 측 경영' },
              { id: 'h', x: 268, y: 120, name: 'SMH', sub: '호주 자회사', kind: 'unlisted' },
              { id: 'c', x: 0, y: 120, name: 'SMC', sub: '호주 손자회사', kind: 'unlisted' },
            ]}
            links={[
              ['y', 'k', '25.4% 의결권 막힘', true],
              ['k', 'h', '100%'],
              ['h', 'c'],
              ['c', 'y', '10.3%'],
            ]}
          />
          <p className="fix-gap-s">법원은 SMC가 상법에서 말하는 자회사가 아니라며 부당하다고 봤어요.</p>
        </figure>
        <figure>
          <figcaption>2025년 3월 정기주총: 자회사로 다시 만든 고리</figcaption>
          <Structure
            label="SMC가 가진 영풍 지분을 SMH가 넘겨받아 영풍, 고려아연, SMH로 이어지는 고리. 이를 근거로 영풍의 의결권을 다시 제한"
            boxes={[
              { id: 'y', x: 0, y: 0, name: '영풍', sub: '최대주주' },
              { id: 'k', x: 268, y: 0, name: '고려아연', sub: '최윤범 회장 측 경영' },
              { id: 'h', x: 268, y: 120, name: 'SMH', sub: '호주 자회사', kind: 'unlisted' },
            ]}
            links={[
              ['y', 'k', '의결권 다시 막힘', true],
              ['k', 'h', '100%'],
              ['h', 'y', 'SMC 몫 넘겨받음'],
            ]}
          />
          <p className="fix-gap-s">가처분에서는 회사 측이, 본안 1심에서는 영풍 측이 이겼어요.</p>
        </figure>
        <article>
          <h4>2025년 3월 주총: 가진 지분과 쓸 수 있는 표</h4>
          <Values
            max={50}
            rows={[
              ['영풍·MBK 지분', 40.97],
              ['영풍·MBK가 쓸 수 있던 표', 15.55, true],
              ['최윤범 회장 측 지분', 34.35],
            ]}
          />
        </article>
        <article>
          <h4>의결권을 막은 근거</h4>
          <p>
            상법은 회사나 그 자회사가 상대 회사 지분을 10% 넘게 가지면, 상대 회사가 가진 이쪽 주식의 의결권을 막아요. 서로 지분을 들고 지배력을 부풀리지 못하게 하려는 조항인데, 여기서는 경영권을
            지키는 데 쓰였습니다.
          </p>
        </article>
      </div>
      <div className="fix-text">
        <p>
          적대적 M&A가 현실에서 왜 어려운지 보여 줘요. 2024년 가을 영풍·MBK가 지분을 모으자 회사는 1주 89만 원에 자사주를 사들였고, 그 일주일 뒤 1주 67만 원에 새 주식을 찍겠다고 발표했다가 금융감독원의 정정 요구와
          비판 속에 철회했습니다.
        </p>
        <p>
          <b>결과</b> 3월 주총을 두고 2026년 4월 대법원 가처분과 11월 12일 본안 1심의 판단이 엇갈렸어요. 1심은 경영권을 지키려고 주주의 의결권을 막을 수 없다며 결의를 취소하라고 했고, 회사는
          항소하겠다고 밝혔습니다.
        </p>
        <Sources
          list={[
            ['1심 판결·표 계산', 'https://www.lawtv.kr/news/articleView.html?idxno=61401'],
            ['고리의 지분', 'https://v.daum.net/v/Hy1HzhOcGd?f=p'],
            ['유상증자 철회', 'https://weekly.khan.co.kr/article/202411131409001'],
            ['1월·3월 판단', 'https://www.smarttoday.co.kr/ko-kr/articles/113702'],
          ]}
        />
      </div>
    </>
  )
}

type Jump = (anchor: string, company?: CaseKey) => void
const CHECKS: { what: string; how: string; seen?: [text: string, anchor: string, company?: CaseKey] }[] = [
  { what: '받는 주식의 값', how: '교환비율 × 상대 회사 주가를 내 주식의 주가와 견줘요.', seen: ['메리츠화재 35,700원 → 33,858원', 'fix-give'] },
  { what: '대주주의 몫', how: '구조도의 지분율을 곱해 개편 전후를 견줘요.', seen: ['두산밥캣 약 14% → 42% 계획', 'fix-cases', 'doosan'] },
  { what: '상대 회사의 실적', how: '내 회사와 합칠 회사의 영업이익을 나란히 봐요.', seen: ['두산밥캣 1.4조 흑자, 로보틱스 192억 적자', 'fix-cases', 'doosan'] },
  { what: '자사주', how: '합병 뒤 얼마나 늘고, 없앨 계획이 있는지 봐요.', seen: ['동원산업 7.25% → 27.93%', 'fix-cases', 'dongwon'] },
  { what: '반대할 권리', how: '반대하는 주주가 회사에 주식을 사 달라고 할 수 있는지, 가격과 기한을 봐요.' },
]
function Checks({ jump }: { jump: Jump }) {
  return (
    <Panel title="합병·주식교환 공시에서 볼 것">
      <div className="fix-conds">
        {CHECKS.map((c) => (
          <article key={c.what} className="fix-cond slim">
            <h4>{c.what}</h4>
            <p>{c.how}</p>
            {c.seen && (
              <button type="button" className="fix-jump" onClick={() => jump(c.seen![1], c.seen![2])}>
                {c.seen[0]}
              </button>
            )}
          </article>
        ))}
      </div>
    </Panel>
  )
}

type CaseProps = { company: CaseKey; onCompany: (k: CaseKey) => void }
function OtherCases({ company: key, onCompany }: CaseProps) {
  return (
    <Panel id="fix-cases" title="다른 회사에서는" aside={<Seg value={key} options={CASES} onChange={onCompany} label="사례" />}>
      {key === 'doosan' ? <Doosan /> : key === 'dongwon' ? <Dongwon /> : <Zinc />}
    </Panel>
  )
}

/** What Kim Yong-beom of Meritz named as causes and remedies, with the restructurings that show them. */
export default function Fixes({ t, jump, ...cases }: { t: ChartTheme; jump: Jump } & CaseProps) {
  return (
    <>
      <Causes />
      <Meritz t={t} />
      <Conditions />
      <Checks jump={jump} />
      <OtherCases {...cases} />
    </>
  )
}
