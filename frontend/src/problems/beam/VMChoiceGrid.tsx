import type { VMChoiceItem } from './schema'

const PLOT_W = 240
const PLOT_H = 82
const PAD_L = 32
const PAD_R = 10
const PAD_T = 10
const PAD_B = 18

function formatATick(x: number): string {
  if (x === 0) return '0'
  if (x === 1) return 'a'
  return `${String(x)}a`
}

function buildCurvePath(
  xs: number[],
  ys: number[],
  xMin: number,
  xMax: number,
  yAbsMax: number,
): { linePath: string; areaPath: string; zeroY: number } {
  const innerW = PLOT_W - PAD_L - PAD_R
  const innerH = PLOT_H - PAD_T - PAD_B
  const zeroY = PAD_T + innerH / 2
  const span = Math.max(xMax - xMin, 1e-6)
  const scaleY = yAbsMax > 1e-9 ? (innerH / 2 - 2) / yAbsMax : 1

  const pts = xs.map((x, i) => {
    const px = PAD_L + ((x - xMin) / span) * innerW
    const py = zeroY - (ys[i] ?? 0) * scaleY
    return [px, py] as const
  })

  const linePath = pts
    .map(([px, py], i) => `${i === 0 ? 'M' : 'L'}${px.toFixed(1)},${py.toFixed(1)}`)
    .join(' ')

  const firstX = pts[0]?.[0] ?? PAD_L
  const lastX = pts[pts.length - 1]?.[0] ?? PLOT_W - PAD_R
  const areaPath = `${linePath} L${lastX.toFixed(1)},${zeroY.toFixed(1)} L${firstX.toFixed(1)},${zeroY.toFixed(1)} Z`

  return { linePath, areaPath, zeroY }
}

function MiniCurve({
  title,
  xs,
  ys,
  span,
  color,
  fill,
}: {
  title: string
  xs: number[]
  ys: number[]
  span: number
  color: string
  fill: string
}) {
  const xMin = xs[0] ?? 0
  const xMax = xs[xs.length - 1] ?? Math.max(span, 1)
  const yMin = Math.min(...ys, 0)
  const yMax = Math.max(...ys, 0)
  const yAbsMax = Math.max(Math.abs(yMin), Math.abs(yMax), 0.5)

  const { linePath, areaPath, zeroY } = buildCurvePath(xs, ys, xMin, xMax, yAbsMax)
  const innerW = PLOT_W - PAD_L - PAD_R
  const maxInt = Math.max(1, Math.round(span))
  const step = maxInt <= 6 ? 1 : 2
  const xTicks: number[] = []
  for (let t = 0; t <= maxInt; t += step) xTicks.push(t)
  if (xTicks[xTicks.length - 1] !== maxInt) xTicks.push(maxInt)

  return (
    <svg viewBox={`0 0 ${String(PLOT_W)} ${String(PLOT_H)}`} className="w-full" aria-label={title}>
      <line
        x1={PAD_L}
        y1={zeroY}
        x2={PLOT_W - PAD_R}
        y2={zeroY}
        stroke="#9CA3AF"
        strokeWidth="1"
        strokeDasharray="3,2"
      />
      <line x1={PAD_L} y1={PAD_T} x2={PAD_L} y2={PLOT_H - PAD_B} stroke="#D1D5DB" strokeWidth="1" />
      <path d={areaPath} fill={fill} opacity={0.22} />
      <path d={linePath} fill="none" stroke={color} strokeWidth="1.75" />
      {xTicks.map((t) => {
        const px = PAD_L + (t / maxInt) * innerW
        return (
          <g key={t}>
            <line
              x1={px}
              y1={PLOT_H - PAD_B}
              x2={px}
              y2={PLOT_H - PAD_B + 3}
              stroke="#9CA3AF"
              strokeWidth="1"
            />
            <text
              x={px}
              y={PLOT_H - 3}
              fontSize="7.5"
              fill="#6B7280"
              textAnchor={t === 0 ? 'start' : t === maxInt ? 'end' : 'middle'}
            >
              {formatATick(t)}
            </text>
          </g>
        )
      })}
      <text x={4} y={PAD_T + 8} fontSize="9" fill="#4B5563" fontWeight="600">
        {title}
      </text>
      <text x={PAD_L - 3} y={PAD_T + 6} fontSize="8" fill="#6B7280" textAnchor="end">
        {yAbsMax.toFixed(1)}
      </text>
      <text x={PAD_L - 3} y={PLOT_H - PAD_B} fontSize="8" fill="#6B7280" textAnchor="end">
        -{yAbsMax.toFixed(1)}
      </text>
    </svg>
  )
}

export default function VMChoiceGrid({
  choices,
  span,
}: {
  choices: VMChoiceItem[]
  span: number
}) {
  if (choices.length === 0) return null

  return (
    <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
      {choices.map((c) => (
        <div
          key={c.id}
          className="rounded-lg border border-gray-200 bg-white p-2.5 shadow-sm"
          data-testid={`vm-choice-${c.id}`}
        >
          <div className="mb-1 flex items-center justify-between">
            <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-slate-800 text-xs font-bold text-white">
              {c.id}
            </span>
            <span className="text-[11px] text-gray-400">V(x) &amp; M(x)</span>
          </div>
          <MiniCurve title="V" xs={c.x} ys={c.v} span={span} color="#1D4ED8" fill="#3B82F6" />
          <MiniCurve title="M" xs={c.x} ys={c.m} span={span} color="#B91C1C" fill="#EF4444" />
        </div>
      ))}
    </div>
  )
}
