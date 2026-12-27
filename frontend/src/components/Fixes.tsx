import { useEffect, useMemo, useState, type ReactNode } from 'react'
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
function Structure({ boxes, links, label }: { boxes: Box[]; links: Link[]; label: string }) {
  const at = Object.fromEntries(boxes.map((b) => [b.id, b]))
  const width = Math.max(...boxes.map((b) => b.x)) + W
  const height = Math.max(...boxes.map((b) => b.y)) + H
  return (
    <svg className="own-svg fix-map" viewBox={`-2 -2 ${width + 4} ${height + 4}`} style={{ width: '100%', maxWidth: width + 4 }} role="img" aria-label={label}>
      <defs>
        <marker id="fix-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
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
        const d = beside ? `M${right ? a.x + W : a.x} ${a.y + H / 2}H${right ? b.x : b.x + W}` : `M${ax} ${y1}V${mid}H${bx}V${y2}`
        // an owner of several companies: the figure stands at each company, otherwise at the owner
        const atChild = links.filter((l) => l[0] === from).length > 1
        const [tx, ty] = beside ? [(ax + bx) / 2, a.y + H / 2 - 9] : atChild ? [bx + 7, y2 - 8] : [ax + 7, down ? y1 + 16 : y1 - 8]
        return (
          <g key={from + to} className={blocked ? 'fix-blocked' : ''}>
            <path className="own-line" d={d} markerEnd="url(#fix-arrow)" />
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
            <i className={me ? 'me' : ''} style={{ width: `${(v / max) * 78}%` }} />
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

const Said = ({ at, children }: { at: string; children?: ReactNode }) => {
  const [m, s] = at.split(':').map(Number)
  return (
    <a className="fix-said" href={`${VIDEO}&t=${m * 60 + s}s`} target="_blank" rel="noreferrer">
      {children ?? '인터뷰'} {at}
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

function Causes() {
  return (
    <Panel
      title="김용범이 꼽은 저평가의 두 원인"
      aside={
        <a className="fix-said" href={VIDEO} target="_blank" rel="noreferrer">
          삼프로TV 인터뷰 (2022.12)
        </a>
      }
      note="2022년 12월 11일 공개된 삼프로TV 인터뷰를 자동 자막으로 읽고 요약했어요. 발언을 그대로 옮긴 것이 아니니 정확한 표현은 시각 링크로 확인하세요. 김용범은 메리츠금융지주 부회장이고, 2026년 11월 자본시장 대전환위원회 위원장으로 뽑혔어요. 지분 30%와 배당 100억 원은 이해를 돕는 예시예요. 상속세 60%는 최고세율 50%에 최대주주 할증을 더한 값이에요."
    >
      <div className="fix-cols">
        <article>
          <h4>회사 돈을 자기 돈으로 여긴다</h4>
          <Bars
            rows={[
              { label: '100억 원을 배당하면', parts: [{ v: 30, text: '대주주 30억', tone: 'me' }, { v: 70, text: '일반주주 70억' }] },
              { label: '회사에 쌓아 두면', parts: [{ v: 100, text: '대주주가 쓸 곳을 정하는 돈 100억', tone: 'me' }] },
            ]}
          />
          <p>
            경영권이 있어도 재산에 대한 권리는 지분만큼이에요. 그런데 회사가 번 돈을 모두 자기 것으로 착각하면, 배당은 내 돈을 남에게 나눠 주는 일처럼 느껴집니다. 투자할 곳의
            수익률이 정말 높아서 배당을 미루는 경우와는 구분해야 해요.
          </p>
          <Said at="41:45" />
        </article>
        <article>
          <h4>승계를 앞두면 주가 상승이 반갑지 않다</h4>
          <Bars
            rows={[
              { label: '주식 100을 물려받으면', parts: [{ v: 40, text: '내 몫 40', tone: 'me' }, { v: 60, text: '상속세 60', tone: 'warn' }] },
              { label: '주가가 40% 떨어지면', parts: [{ v: 60, text: '상속세 60, 내 몫 0', tone: 'warn' }] },
            ]}
          />
          <p>
            지분을 전부 물려받으려면 자기 돈 40에 빚 60으로 주식을 산 것과 같은 처지가 돼요. 주가가 오르면 세금이 늘고, 낸 뒤에 떨어지면 남는 것이 없습니다. 그래서 상식적인 대주주도
            승계 전에는 주주환원과 주가 상승을 꺼리게 되고, 일반주주와 이해가 정면으로 부딪쳐요.
          </p>
          <Said at="10:47" />
        </article>
      </div>
    </Panel>
  )
}

const MERITZ = { symbol: '138040.KS', name: '메리츠금융지주', tag: 'KOSPI' }
const ANNOUNCED = '2022-11-21'

function MeritzChart({ t }: { t: ChartTheme }) {
  const [r, setR] = useState<BacktestResult | null>(null)
  const [error, setError] = useState(false)
  useEffect(() => {
    const ctl = new AbortController()
    runBacktest(
      {
        portfolios: [{ name: MERITZ.name, allocations: [{ symbol: MERITZ.symbol, weight: 100 }] }],
        benchmarks: ['^KS11'],
        start: ANNOUNCED,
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
        <h4>발표 날 1,000만 원을 넣었다면</h4>
        <button type="button" className="ghost-btn sm" onClick={() => sendToBacktest({ name: MERITZ.name, assets: [MERITZ], start: ANNOUNCED })}>
          백테스트로 보기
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
                {s.name} <b>{moneyKo(s.metrics.final_value, 'KRW')}</b> {pct(s.metrics.final_value / 10_000_000 - 1, true)}
              </span>
            ))}
          </p>
          <EChart option={option} height={280} ariaLabel="2022년 11월 21일 이후 메리츠금융지주와 코스피에 넣은 1,000만 원의 가치" />
        </>
      )}
    </div>
  )
}

function Meritz({ t }: { t: ChartTheme }) {
  return (
    <Panel
      title="메리츠가 한 일: 상장사 셋을 하나로"
      note="지분율은 2022년 11월 발표와 2023년 4월 편입을 마친 때 기준이에요. 그 밖의 주주에는 자사주도 들어 있어요. 인터뷰에서는 조정호 회장 지분을 79%에서 47%로 말했지만, 여기서는 보도된 75.8%와 46.9%를 썼어요. 차트는 발표 당일 종가에 사서 세금 없이 배당을 재투자했다고 본 값이고, 코스피에는 배당이 빠져 있어요. 주가에는 실적과 업황도 함께 들어 있어 구조 개편만의 효과가 아니에요."
    >
      <div className="fix-cols">
        <figure>
          <figcaption>2022년 11월, 상장사 3개</figcaption>
          <Structure
            label="개편 전: 조정호 회장이 메리츠금융지주 75.8%를, 지주가 메리츠화재 59.5%와 메리츠증권 53.4%를 보유. 세 회사 모두 상장"
            boxes={[
              { id: 'cho', x: 148, y: 0, name: '조정호 회장', kind: 'people' },
              { id: 'o1', x: 296, y: 0, name: '그 밖의 주주', kind: 'unlisted' },
              { id: 'o2', x: 0, y: 100, name: '화재의 주주들', kind: 'unlisted' },
              { id: 'hold', x: 222, y: 100, name: '메리츠금융지주', sub: '상장' },
              { id: 'o3', x: 444, y: 100, name: '증권의 주주들', kind: 'unlisted' },
              { id: 'fire', x: 111, y: 200, name: '메리츠화재', sub: '상장' },
              { id: 'sec', x: 333, y: 200, name: '메리츠증권', sub: '상장' },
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
              { id: 'cho', x: 148, y: 0, name: '조정호 회장', kind: 'people' },
              { id: 'o1', x: 296, y: 0, name: '그 밖의 주주', sub: '화재·증권 주주 합류', kind: 'unlisted' },
              { id: 'hold', x: 222, y: 100, name: '메리츠금융지주', sub: '상장' },
              { id: 'fire', x: 111, y: 200, name: '메리츠화재', sub: '비상장', kind: 'unlisted' },
              { id: 'sec', x: 333, y: 200, name: '메리츠증권', sub: '비상장', kind: 'unlisted' },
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
        <article>
          <h4>어떻게 합쳤나</h4>
          <p>
            화재 1주를 지주 1.2657378주로, 증권 1주를 지주 0.1607327주로 바꿔 줬어요. 자회사를 떼어 상장하는 흐름과 반대로, 상장된 자회사를 거둬들여 이익이 한 주식에만 쌓이게
            만들었습니다.
          </p>
          <p>
            대가는 대주주의 지분이었어요. 새 주식을 내주면서 조정호 회장 지분이 크게 줄었고, 인터뷰에 따르면 승계하지 않겠다는 결정이 먼저 있어서 가능했어요. 47%를 물려주면 세금을
            내고 18.8%만 남기 때문입니다.
          </p>
          <Said at="8:16" />
        </article>
        <article>
          <h4>조정호 회장의 지주 지분</h4>
          <Values
            max={100}
            rows={[
              ['2022년 말', 75.81],
              ['2023년 2월, 화재 편입', 67.69],
              ['2023년 4월, 증권 편입', 46.94, true],
              ['2026년 3월', 57.84],
            ]}
          />
          <p>합친 뒤에는 자사주를 사서 없앨 때마다 남은 주주 모두의 몫이 커져요. 대주주 지분도 새로 사지 않고 다시 올라갔습니다.</p>
        </article>
        <article>
          <h4>왜 합쳤나</h4>
          <ol className="fix-path">
            <li>화재가 번 돈</li>
            <li>
              다음 해 3월 주총 뒤 <b>배당</b>
            </li>
            <li>
              지주가 증권에 <b>유상증자</b>
            </li>
            <li>증권이 투자</li>
          </ol>
          <p>
            셋이 따로 상장돼 있을 때는 화재의 여윳돈을 증권의 투자 기회로 옮기는 데 10개월에서 1년이 걸렸어요. 계열사끼리 거래할 때마다 어느 쪽 주주에게 불리하지 않은지 따져야 했고요.
            지주가 100%를 가지면 이 과정이 짧아지고, 주주끼리 부딪칠 일도 없어집니다.
          </p>
          <Said at="15:38" />
        </article>
        <article>
          <h4>순이익 중 주주에게 돌려준 비율</h4>
          <Values
            max={100}
            rows={[
              ['2023년', 51.2, true],
              ['2024년', 53.1, true],
              ['2025년', 61.7, true],
            ]}
          />
          <p>
            ROE가 좋은데도 주가가 몇 년째 따라오지 않자, 환원을 남는 돈의 처리가 아니라 주주 수익률을 지키는 장치로 바꿔 봤어요. 그래서 연결 순이익의 50%를 원칙으로 못 박고, 주가가 쌀수록
            배당보다 자사주 매입·소각을 늘립니다.
          </p>
          <Said at="45:49" />
        </article>
      </div>

      <MeritzChart t={t} />

      <div className="fix-counter">
        <h4>함께 봐야 할 점</h4>
        <ul>
          <li>
            인터뷰에서는 발표 전 보안이 잘 지켜졌다고 했지만, 금융당국은 2025년 7월 이 발표를 미리 알고 주식을 산 혐의로 메리츠화재 전 사장 등을 고발했어요. 2026년 1월에는 검찰이 김용범
            부회장 사무실도 압수수색했습니다. 확인한 보도까지는 기소나 판결이 없었고, 혐의가 확정된 것도 아니에요.
          </li>
          <li>
            2026년 9월 말까지 3년 연평균 주주수익률은 33.0%로, 국내 금융지주 48.2%보다 낮았어요. 상승은 첫 2년에 몰렸습니다.
          </li>
          <li>승계를 포기한 대주주가 있어 가능했던 일이라, 김용범 부회장도 이 부분은 운이 좋았다고 했어요.</li>
        </ul>
      </div>
      <Sources
        list={[
          ['교환비율·지분', 'https://www.hankookilbo.com/news/article/A2022112119280005602'],
          ['회장 지분 변화', 'https://www.businesspost.co.kr/BP?command=article_view&num=440239'],
          ['환원율', 'https://m.news.nate.com/view/20260510n10528'],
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
    now: '인수 제안과 회사의 검토 의견을 공개하게 하는 법안이 국회에 있어요. 경영권을 살 때 일반주주 주식도 50%+1주까지 사게 하는 의무공개매수 법안은 10월 1일 본회의 상정이 보류됐고, 자본시장대전환위원회는 이 방식으로는 일반주주 보호가 부족할 수 있다고 했어요.',
    src: [
      ['인수 제안 공개', 'https://www.ajunews.com/view/20261217142700373'],
      ['의무공개매수', 'https://supple.kr/news/cmxcbf3f8iexgdgw0vtompsd7'],
      ['위원회 의견', 'https://view.asiae.co.kr/article/2026120720540558655'],
    ],
  },
  {
    title: '상속·증여세에 사회적 타협이 필요하다',
    said: '지금 세율은 양심적인 대주주마저 일반주주와 부딪치게 만든다고 봤어요. 대주주 개인을 탓하기보다 주가가 오르면 손해인 구조를 고치자는 뜻입니다.',
    at: '64:22',
    now: '12월 2일 주가 누르기 방지법이 국회를 통과했어요. PBR 0.8배 미만 상장사는 상속·증여 때 시가 대신 다른 평가 방법을 쓸 수 있어, 주가를 눌러 세금을 줄이기 어려워집니다. 2028년부터 적용되고, 세율을 둘러싼 타협은 아직 과제로 남아 있어요.',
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
      <div className="fix-conds">
        <div className="fix-cond head" aria-hidden>
          <span />
          <span>인터뷰에서</span>
          <span>지금은</span>
        </div>
        {CONDITIONS.map((c) => (
          <article key={c.title} className="fix-cond">
            <h4>{c.title}</h4>
            <div data-when="인터뷰에서">
              <p>{c.said}</p>
              <Said at={c.at} />
            </div>
            <div data-when="지금은">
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

type CaseKey = 'doosan' | 'dongwon' | 'zinc'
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
              { id: 'd', x: 111, y: 0, name: '㈜두산', sub: '밥캣 실질 지분 약 14%' },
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
              { id: 'd', x: 111, y: 0, name: '㈜두산', sub: '밥캣 실질 지분 42%' },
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
      </div>
      <div className="fix-text">
        <p>
          메리츠처럼 자회사를 거둬들이는 개편이었지만 방향이 달랐어요. 2023년에 1조 3,899억 원을 번 두산밥캣 1주를 적자였던 두산로보틱스 0.63주로 바꿔 주는 안이었고, ㈜두산의 밥캣 실질 지분은 약 14%에서
          42%로 세 배가 될 예정이었습니다. 메리츠에서는 대주주 지분이 줄었고, 두산에서는 늘어나는 구조였어요.
        </p>
        <p>
          <b>결과</b> 주주 반발과 금융감독원의 정정 요구가 이어지자 2024년 8월 29일 주식교환을 철회했고, 12월 10일에는 남은 분할합병도 접었어요.
        </p>
        <Sources
          list={[
            ['교환비율·철회', 'https://news.bizwatch.co.kr/article/industry/2024/08/30/0007'],
            ['실질 지분', 'https://economist.co.kr/article/view/ecn202407230045'],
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
            label="합병 전: 김남정 부회장이 비상장 지주사 동원엔터프라이즈 68.3%를, 동원엔터프라이즈가 상장사 동원산업을 보유"
            boxes={[
              { id: 'k', x: 0, y: 0, name: '김남정 부회장', kind: 'people' },
              { id: 'h', x: 0, y: 100, name: '엔터프라이즈', sub: '비상장 지주사', kind: 'unlisted' },
              { id: 'o', x: 222, y: 100, name: '그 밖의 주주', kind: 'unlisted' },
              { id: 's', x: 111, y: 200, name: '동원산업', sub: '상장' },
            ]}
            links={[
              ['k', 'h', '68.3%'],
              ['h', 's'],
              ['o', 's'],
            ]}
          />
        </figure>
        <figure>
          <figcaption>2022년 11월, 합병 후</figcaption>
          <Structure
            label="합병 후: 김남정 부회장이 지주사를 겸하는 동원산업을 직접 보유. 예상 지분 43.2%"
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
          <h4>합병 후 김남정 부회장 예상 지분</h4>
          <Values
            max={100}
            rows={[
              ['처음 계획', 48.43],
              ['변경한 계획', 43.15, true],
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
          <b>결과</b> 대주주 몫을 줄인 안으로 주주총회를 통과해 2022년 11월 합병을 마쳤어요. 주주의 요구로 1주의 값을 바로잡은 사례예요.
        </p>
        <Sources
          list={[
            ['비율 변경', 'https://economist.co.kr/article/view/ecn202205190034'],
            ['합병 전 지분', 'https://economist.co.kr/article/view/ecn202204260076'],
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
          <figcaption>2025년 1월, 새로 만든 고리</figcaption>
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
          <p>서로 지분을 10% 넘게 가진 회사끼리는 의결권을 못 쓰게 한 상법 조항을 경영권 방어에 쓴 거예요. 3월에는 SMC가 가진 영풍 지분을 SMH로 옮겨 다시 막았습니다.</p>
        </article>
      </div>
      <div className="fix-text">
        <p>
          적대적 M&A가 현실에서 왜 어려운지 보여 줘요. 2024년 가을 영풍·MBK가 지분을 모으자 회사는 1주 89만 원에 자사주를 사들였고, 그 일주일 뒤 1주 67만 원에 새 주식을 찍겠다고 발표했다가 금융감독원의 정정 요구와
          비판 속에 철회했습니다.
        </p>
        <p>
          <b>결과</b> 2026년 4월 대법원 가처분에서는 회사 측이 이겼지만, 11월 12일 본안 1심은 경영권을 지키려고 주주의 의결권을 막을 수 없다며 3월 주총 결의를 취소하라고 했어요. 회사가 항소해 결론은 바뀔 수
          있습니다.
        </p>
        <Sources
          list={[
            ['1심 판결·표 계산', 'https://www.lawtv.kr/news/articleView.html?idxno=61401'],
            ['고리의 지분', 'https://v.daum.net/v/Hy1HzhOcGd?f=p'],
            ['유상증자 철회', 'https://weekly.khan.co.kr/article/202411131409001'],
            ['항소', 'https://www.smarttoday.co.kr/ko-kr/articles/113702'],
          ]}
        />
      </div>
    </>
  )
}

function OtherCases() {
  const [key, setKey] = useState<CaseKey>('doosan')
  return (
    <Panel title="다른 회사에서는" aside={<Seg value={key} options={CASES} onChange={setKey} label="사례" />}>
      {key === 'doosan' ? <Doosan /> : key === 'dongwon' ? <Dongwon /> : <Zinc />}
    </Panel>
  )
}

/** What Kim Yong-beom of Meritz named as causes and remedies, with the restructurings that show them. */
export default function Fixes({ t }: { t: ChartTheme }) {
  return (
    <>
      <Causes />
      <Meritz t={t} />
      <Conditions />
      <OtherCases />
    </>
  )
}
