export type Currency = 'KRW' | 'USD'

/** One decimal is enough to compare returns; none from 1,000% up. */
export function pct(v: number | null | undefined, signed = false): string {
  return percent(v, signed, v != null && Math.abs(v) >= 10 ? 0 : 1)
}

/** Two decimals, for yields and other ratios of a few percent. */
export function pct2(v: number | null | undefined, signed = false): string {
  return percent(v, signed, 2)
}

function percent(v: number | null | undefined, signed: boolean, digits: number): string {
  if (v == null || !Number.isFinite(v)) return '–'
  const x = +(v * 100).toFixed(digits) || 0 // no "-0.0%"
  const s = x.toLocaleString('ko-KR', { minimumFractionDigits: digits, maximumFractionDigits: digits }) + '%'
  return signed && x > 0 ? '+' + s : s
}

export function num(v: number | null | undefined, digits = 2): string {
  if (v == null || !Number.isFinite(v)) return '–'
  return v.toLocaleString('ko-KR', { minimumFractionDigits: digits, maximumFractionDigits: digits })
}

export function money(v: number | null | undefined, ccy: Currency): string {
  if (v == null || !Number.isFinite(v)) return '–'
  if (ccy === 'KRW') return Math.round(v).toLocaleString('ko-KR') + '원'
  return '$' + v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

/** Short form for axes and tiles: 1.2억, 3,500만 / $1.2M */
export function moneyShort(v: number, ccy: Currency): string {
  if (!Number.isFinite(v)) return '–'
  if (ccy === 'KRW') {
    const a = Math.abs(v)
    const sign = v < 0 ? '-' : ''
    if (a >= 1e12) return sign + trim(a / 1e12) + '조'
    if (a >= 1e8) return sign + trim(a / 1e8) + '억'
    if (a >= 1e4) return sign + Math.round(a / 1e4).toLocaleString('ko-KR') + '만'
    return sign + Math.round(a).toLocaleString('ko-KR')
  }
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    notation: 'compact',
    maximumFractionDigits: 1,
  }).format(v)
}

/** Korean reading form for headline numbers: 1억 24만원, 7,863만원 / $1.23M */
export function moneyKo(v: number, ccy: Currency): string {
  if (!Number.isFinite(v)) return '–'
  if (ccy !== 'KRW') return moneyShort(v, ccy)
  const a = Math.round(Math.abs(v))
  const sign = v < 0 ? '-' : ''
  const jo = Math.floor(a / 1e12)
  const eok = Math.floor((a % 1e12) / 1e8)
  const man = Math.floor((a % 1e8) / 1e4)
  const parts: string[] = []
  if (jo) parts.push(`${jo.toLocaleString('ko-KR')}조`)
  if (eok) parts.push(`${eok.toLocaleString('ko-KR')}억`)
  if (man && !jo) parts.push(`${man.toLocaleString('ko-KR')}만`)
  if (!parts.length) return sign + a.toLocaleString('ko-KR') + '원'
  return sign + parts.join(' ') + '원'
}

function trim(x: number): string {
  return x >= 100 ? Math.round(x).toLocaleString('ko-KR') : x.toFixed(x >= 10 ? 1 : 2).replace(/\.?0+$/, '')
}

export function days(n: number | null): string {
  if (n == null) return '미회복'
  if (n < 60) return `${n}일`
  if (n < 730) return `${(n / 30.44).toFixed(1)}개월`
  return `${(n / 365.25).toFixed(1)}년`
}

export const REBALANCE_LABEL: Record<string, string> = {
  none: '리밸런싱 없음',
  monthly: '매월 리밸런싱',
  quarterly: '분기 리밸런싱',
  semiannual: '반기 리밸런싱',
  annual: '연 1회 리밸런싱',
}
