import { useId } from 'react'
import MomentArc from '../rigid_body/MomentArc'
import Axes from '../shared/Axes'
import BodyPipes from '../shared/BodyPipes'
import { COLORS, GEOM } from '../shared/constants'
import ForceArrow from '../shared/ForceArrow'
import MathLabel from '../shared/MathLabel'
import PinSupport from '../shared/PinSupport'
import { plotWindow, viewBox } from '../shared/plotWindow'
import RollerSupport from '../shared/RollerSupport'
import { SupportLabel } from '../shared/SupportGlyph'
import WallSupport, { wallBaseAngle } from '../shared/WallSupport'
import { parseBeamGeometry, type BeamDistLoad } from './schema'
import VMChoiceGrid from './VMChoiceGrid'

function DistributedLoadGlyph({ dl }: { dl: BeamDistLoad }) {
  const { x1, x2, order, slope, direction, label } = dl
  const h = 0.55
  const sign = direction === 'down' ? 1 : -1
  // Downward distributed loads sit above the beam (y > 0) pointing down;
  // upward distributed loads sit below (y < 0) pointing up.
  const yBase = sign * 0.06
  const yMax = sign * (0.06 + h)

  const heightAt = (x: number): number => {
    if (order === 0) return yMax
    const t = Math.max(0, Math.min(1, (x - x1) / Math.max(x2 - x1, 1e-6)))
    return yBase + (yMax - yBase) * (slope > 0 ? t : 1 - t)
  }

  const polyPts = [
    `${String(x1)},${String(yBase)}`,
    `${String(x1)},${String(heightAt(x1))}`,
    `${String(x2)},${String(heightAt(x2))}`,
    `${String(x2)},${String(yBase)}`,
  ].join(' ')

  const arrowCount = Math.max(3, Math.round((x2 - x1) * 2) + 1)
  const xs = Array.from({ length: arrowCount }, (_, i) => x1 + ((x2 - x1) * i) / (arrowCount - 1))

  return (
    <g>
      <polygon
        points={polyPts}
        fill={COLORS.force}
        fillOpacity={0.14}
        stroke={COLORS.force}
        strokeWidth={GEOM.outlineWidth * 1.4}
      />
      {xs.map((ax, idx) => {
        const yTop = heightAt(ax)
        if (Math.abs(yTop - yBase) < 0.08) return null
        const tipY = yBase
        const headY = tipY + sign * 0.1
        return (
          <g key={idx}>
            <line
              x1={ax}
              y1={yTop}
              x2={ax}
              y2={headY}
              stroke={COLORS.force}
              strokeWidth={GEOM.outlineWidth * 1.5}
            />
            <polygon
              points={`${String(ax)},${String(tipY)} ${String(ax - 0.05)},${String(headY)} ${String(ax + 0.05)},${String(headY)}`}
              fill={COLORS.force}
            />
          </g>
        )
      })}
      <MathLabel
        x={(x1 + x2) / 2}
        y={yMax + sign * 0.22}
        label={label}
        fontSize={0.24}
        fill={COLORS.force}
        anchor="middle"
      />
    </g>
  )
}

export default function BeamDiagram({ geometry }: { geometry: unknown }) {
  const uid = useId()
  const titleId = `beam-title-${uid}`
  const descId = `beam-desc-${uid}`

  const parsed = parseBeamGeometry(geometry)
  if (!parsed.span) {
    return (
      <div className="flex h-full items-center justify-center rounded-lg border border-dashed border-gray-300 p-8 text-center text-sm text-gray-500">
        This problem has no diagram to display.
      </div>
    )
  }

  const { xMin, xMax } = parsed.span
  const pts: Array<{ x: number; y: number }> = [
    { x: xMin, y: -0.9 },
    { x: xMax, y: 1.0 },
  ]
  const win = plotWindow(pts)

  return (
    <div className="flex h-full w-full flex-col overflow-y-auto">
      <div className={parsed.vmChoices.length > 0 ? 'min-h-[220px] flex-shrink-0' : 'h-full w-full'}>
        <svg
          viewBox={viewBox(win)}
          className="h-full w-full"
          role="img"
          aria-labelledby={`${titleId} ${descId}`}
        >
          <title id={titleId}>Beam loading diagram</title>
          <desc id={descId}>
            A beam of span {parsed.span.span} with {parsed.supports.length} support
            {parsed.supports.length === 1 ? '' : 's'}, {parsed.pointLoads.length} point load
            {parsed.pointLoads.length === 1 ? '' : 's'}, {parsed.distLoads.length} distributed load
            {parsed.distLoads.length === 1 ? '' : 's'}, and {parsed.moments.length} moment
            {parsed.moments.length === 1 ? '' : 's'}.
          </desc>

          <g transform="scale(1,-1)">
            <Axes xMin={win.xMin} xMax={win.xMax} yMin={win.yMin} yMax={win.yMax} />

            <BodyPipes
              paths={[
                [
                  { x: xMin, y: 0 },
                  { x: xMax, y: 0 },
                ],
              ]}
            />

            {parsed.supports.map((s, i) => {
              // Fixed wall at left end (x === 0) has body extending right (0 deg);
              // wall at right end has body extending left (180 deg).
              const wallRot = s.kind === 'fixed_wall' ? (s.x <= xMin ? 0 : 180) : s.rotation
              const drawnAngle = s.kind === 'fixed_wall' ? wallBaseAngle(wallRot) : s.rotation

              return (
                <g key={`sup-${String(i)}`}>
                  {s.kind === 'pin' && <PinSupport x={s.x} y={s.y} angleDeg={s.rotation} />}
                  {s.kind === 'roller' && <RollerSupport x={s.x} y={s.y} angleDeg={s.rotation} />}
                  {s.kind === 'fixed_wall' && <WallSupport x={s.x} y={s.y} angleDeg={wallRot} />}
                  <SupportLabel x={s.x} y={s.y} label={s.label} angleDeg={drawnAngle} />
                </g>
              )
            })}

            {parsed.distLoads.map((dl, i) => (
              <DistributedLoadGlyph key={`dl-${String(i)}`} dl={dl} />
            ))}

            {parsed.pointLoads.map((pl, i) => (
              <ForceArrow
                key={`pl-${String(i)}`}
                node={{ x: pl.x, y: pl.y }}
                fx={pl.fx}
                fy={pl.fy}
                label={pl.label}
                shifted={pl.fy < 0}
              />
            ))}

            {parsed.moments.map((m, i) => {
              const underDownwardDist = parsed.distLoads.some(
                (dl) => dl.direction === 'down' && m.x >= dl.x1 && m.x <= dl.x2,
              )
              return (
                <MomentArc
                  key={`m-${String(i)}`}
                  x={m.x}
                  y={m.y}
                  direction={m.direction === 'CCW' ? 1 : -1}
                  arrowAngle={underDownwardDist ? 270 : 90}
                  arcAngle={160}
                  label={m.label}
                />
              )
            })}
          </g>
        </svg>
      </div>

      <VMChoiceGrid choices={parsed.vmChoices} span={parsed.span.span} />
    </div>
  )
}
