export interface RawBeamElement {
  element_type: string
  properties: Record<string, unknown>
}

export interface BeamSpan {
  xMin: number
  xMax: number
  span: number
}

export interface BeamSupportEl {
  kind: 'pin' | 'roller' | 'fixed_wall'
  x: number
  y: number
  label: string
  rotation: number
}

export interface BeamPointLoad {
  x: number
  y: number
  fx: number
  fy: number
  label: string
}

export interface BeamMoment {
  x: number
  y: number
  magnitude: number
  direction: 'CCW' | 'CW'
  label: string
}

export interface BeamDistLoad {
  x1: number
  x2: number
  w: number
  wSigned: number
  order: number
  slope: number
  direction: 'down' | 'up'
  label: string
}

export interface VMChoiceItem {
  id: string
  x: number[]
  v: number[]
  m: number[]
}

export interface ParsedBeamGeometry {
  span: BeamSpan | null
  supports: BeamSupportEl[]
  pointLoads: BeamPointLoad[]
  moments: BeamMoment[]
  distLoads: BeamDistLoad[]
  vmChoices: VMChoiceItem[]
}

function asNum(v: unknown, fallback = 0): number {
  return typeof v === 'number' && Number.isFinite(v) ? v : fallback
}

function asStr(v: unknown, fallback = ''): string {
  return typeof v === 'string' ? v : fallback
}

function asNumArray(v: unknown): number[] {
  if (!Array.isArray(v)) return []
  return v.filter((x): x is number => typeof x === 'number' && Number.isFinite(x))
}

export function parseBeamGeometry(geometry: unknown): ParsedBeamGeometry {
  const empty: ParsedBeamGeometry = {
    span: null,
    supports: [],
    pointLoads: [],
    moments: [],
    distLoads: [],
    vmChoices: [],
  }
  if (!geometry || typeof geometry !== 'object') return empty
  const raw = (geometry as { elements?: unknown }).elements
  if (!Array.isArray(raw)) return empty

  const result: ParsedBeamGeometry = { ...empty }

  for (const item of raw) {
    if (!item || typeof item !== 'object') continue
    const el = item as RawBeamElement
    const p = el.properties

    if (el.element_type === 'beam_span') {
      result.span = {
        xMin: asNum(p.xMin, 0),
        xMax: asNum(p.xMax, 6),
        span: asNum(p.span, 6),
      }
    } else if (
      el.element_type === 'pin' ||
      el.element_type === 'roller' ||
      el.element_type === 'fixed_wall'
    ) {
      result.supports.push({
        kind: el.element_type,
        x: asNum(p.x),
        y: asNum(p.y),
        label: asStr(p.label),
        rotation: asNum(p.rotation),
      })
    } else if (el.element_type === 'point_load') {
      result.pointLoads.push({
        x: asNum(p.x),
        y: asNum(p.y),
        fx: asNum(p.fx),
        fy: asNum(p.fy),
        label: asStr(p.label),
      })
    } else if (el.element_type === 'moment') {
      const dir = asStr(p.direction, 'CCW') === 'CW' ? 'CW' : 'CCW'
      result.moments.push({
        x: asNum(p.x),
        y: asNum(p.y),
        magnitude: asNum(p.magnitude, 1),
        direction: dir,
        label: asStr(p.label),
      })
    } else if (el.element_type === 'distributed_load') {
      const dir = asStr(p.direction, 'down') === 'up' ? 'up' : 'down'
      result.distLoads.push({
        x1: asNum(p.x1),
        x2: asNum(p.x2),
        w: asNum(p.w, 1),
        wSigned: asNum(p.wSigned, 1),
        order: asNum(p.order, 0),
        slope: asNum(p.slope, 0),
        direction: dir,
        label: asStr(p.label),
      })
    } else if (el.element_type === 'vm_choices' && Array.isArray(p.choices)) {
      for (const c of p.choices) {
        if (!c || typeof c !== 'object') continue
        const obj = c as Record<string, unknown>
        const id = asStr(obj.id)
        const x = asNumArray(obj.x)
        const v = asNumArray(obj.v)
        const m = asNumArray(obj.m)
        if (id && x.length > 1 && v.length === x.length && m.length === x.length) {
          result.vmChoices.push({ id, x, v, m })
        }
      }
    }
  }

  return result
}
