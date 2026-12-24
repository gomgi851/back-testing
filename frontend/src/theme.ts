// Dark only; keep in step with the tokens in index.css. Series colors are the validated dark-mode categorical
// slots (fixed order; colour follows the entity, never its rank).
const SERIES = ['#2ba583', '#dd6637', '#4a8be0', '#c08a26', '#c95c9e', '#7f9440', '#9384e2', '#e0605f']

export type ChartTheme = {
  series: string[]
  text: string
  textMuted: string
  grid: string
  axis: string
  surface: string
  neutral: string
  up: string // Korean convention: red = gain
  down: string // blue = loss
  mono: string
}

export const theme: ChartTheme = {
  series: SERIES,
  text: '#f0f5f4',
  textMuted: '#869290',
  grid: '#1e2725',
  axis: '#35403e',
  surface: '#101615',
  neutral: '#7d8987',
  up: '#f4606b',
  down: '#5a9bff',
  mono: "'NanumSquare Neo', 'Pretendard Variable', sans-serif",
}
