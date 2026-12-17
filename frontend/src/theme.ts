// Terminal theme: dark only. Series colors are the validated dark-mode categorical
// slots (fixed order; colour follows the entity, never its rank).
const SERIES = ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263']

export type ChartTheme = {
  series: string[]
  text: string
  textMuted: string
  grid: string
  axis: string
  surface: string
  accent: string
  neutral: string
  up: string // Korean convention: red = gain
  down: string // blue = loss
  mono: string
}

export const theme: ChartTheme = {
  series: SERIES,
  text: '#eef0f3',
  textMuted: '#8b939f',
  grid: '#232a33',
  axis: '#333b47',
  surface: '#161a20',
  accent: '#ffb020',
  neutral: '#7b8290',
  up: '#ff4d5e',
  down: '#3d8bff',
  mono: "'NanumSquare Neo', 'Pretendard Variable', sans-serif",
}
