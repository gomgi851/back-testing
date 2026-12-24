// Dark only; keep in step with the tokens in index.css. Series colors are the validated dark-mode categorical
// slots (fixed order; colour follows the entity, never its rank). None is blue or red: those mean loss and gain. The
// last one is a pale grey, as no eighth hue stays apart from the others.
const SERIES = ['#2ba583', '#dd6637', '#7c4bd0', '#c08a26', '#c95c9e', '#7f9440', '#9384e2', '#bccbc8']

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
