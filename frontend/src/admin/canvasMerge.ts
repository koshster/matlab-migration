import type { components } from '@statics/contract/src/index'

export type CourseGradebookAssignment = components['schemas']['CourseGradebookAssignment']
export type CourseGradebookRow = components['schemas']['CourseGradebookRow']

export interface CanvasMergeInput {
  templateCsv: string | null
  assignments: CourseGradebookAssignment[]
  rows: CourseGradebookRow[]
  selectedAssignmentIds: string[]
  fillZeroForMissing?: boolean
  columnTargets?: Record<string, string>
}

export interface CanvasMergeResult {
  csv: string
  templateColumns: string[]
  matchedCount: number
  unmatchedCanvasRows: string[]
  missingFromCanvas: string[]
  addedColumns: string[]
  updatedColumns: string[]
}

function escapeCsvCell(raw: string): string {
  const safe = /^[=+\-@\t\r]/.test(raw) ? `'${raw}` : raw
  return /[,"\n\r]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe
}

/**
 * Parse an RFC-4180 CSV string into a 2D grid, handling BOMs, CRLF,
 * escaped double quotes (""), and quoted newlines.
 */
export function parseCsvGrid(input: string): string[][] {
  const text = input.replace(/^\uFEFF/, '')
  const rows: string[][] = []
  let row: string[] = []
  let cell = ''
  let inQuotes = false

  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i] ?? ''
    if (inQuotes) {
      if (ch === '"') {
        if (text[i + 1] === '"') {
          cell += '"'
          i += 1
        } else {
          inQuotes = false
        }
      } else {
        cell += ch
      }
      continue
    }

    if (ch === '"') {
      inQuotes = true
    } else if (ch === ',') {
      row.push(cell)
      cell = ''
    } else if (ch === '\r') {
      if (text[i + 1] === '\n') i += 1
      row.push(cell)
      if (row.some((c) => c.trim() !== '')) rows.push(row)
      row = []
      cell = ''
    } else if (ch === '\n') {
      row.push(cell)
      if (row.some((c) => c.trim() !== '')) rows.push(row)
      row = []
      cell = ''
    } else {
      cell += ch
    }
  }

  row.push(cell)
  if (row.some((c) => c.trim() !== '')) rows.push(row)
  return rows
}

function normalizeHeader(h: string): string {
  return h.trim().toLowerCase().replace(/\s+/g, ' ')
}

function stripCanvasIdSuffix(h: string): string {
  return h.replace(/\s*\(\d+\)\s*$/, '').trim().toLowerCase()
}

function isPointsPossibleRow(row: string[]): boolean {
  return (row[0] ?? '').trim().toLowerCase() === 'points possible'
}

function isTestStudentRow(row: string[]): boolean {
  const name = (row[0] ?? '').trim().toLowerCase()
  return name === 'student, test' || name === 'test student'
}

function serializeCsvGrid(grid: string[][]): string {
  return grid.map((r) => r.map(escapeCsvCell).join(',')).join('\n')
}

/**
 * Merge selected assignment scores into an existing Canvas Gradebook CSV export,
 * or generate a fresh multi-assignment Canvas CSV when `templateCsv` is null.
 */
export function mergeCanvasGradebookCsv(input: CanvasMergeInput): CanvasMergeResult {
  const selectedSet = new Set(input.selectedAssignmentIds)
  const selectedAssignments = input.assignments.filter((a) => selectedSet.has(a.id))
  const fillZero = input.fillZeroForMissing ?? false

  if (!input.templateCsv || input.templateCsv.trim() === '') {
    const header = [
      'Student',
      'ID',
      'SIS User ID',
      'SIS Login ID',
      'Section',
      ...selectedAssignments.map((a) => a.title),
    ]
    const pointsRow = [
      '    Points Possible',
      '',
      '',
      '',
      '',
      ...selectedAssignments.map((a) => String(a.totalPoints)),
    ]
    const body = input.rows.map((r) => [
      r.displayName,
      r.externalId,
      r.externalId,
      r.email ?? '',
      '',
      ...selectedAssignments.map((a) => {
        const val = r.scores[a.id] ?? null
        if (val !== null) return String(val)
        return fillZero ? '0' : ''
      }),
    ])
    return {
      csv: serializeCsvGrid([header, pointsRow, ...body]),
      templateColumns: [],
      matchedCount: input.rows.length,
      unmatchedCanvasRows: [],
      missingFromCanvas: [],
      addedColumns: selectedAssignments.map((a) => a.title),
      updatedColumns: [],
    }
  }

  const grid = parseCsvGrid(input.templateCsv)
  if (grid.length === 0) {
    return mergeCanvasGradebookCsv({ ...input, templateCsv: null })
  }

  const header = [...(grid[0] ?? [])]
  const templateColumns = [...header]
  const sisUserCol = header.findIndex((h) => normalizeHeader(h) === 'sis user id')
  const sisLoginCol = header.findIndex((h) => normalizeHeader(h) === 'sis login id')
  const idCol = header.findIndex((h) => normalizeHeader(h) === 'id')
  const emailCol = header.findIndex((h) => normalizeHeader(h) === 'email')

  const byExternalId = new Map<string, CourseGradebookRow>()
  const byEmail = new Map<string, CourseGradebookRow>()
  for (const r of input.rows) {
    if (r.externalId.trim()) byExternalId.set(r.externalId.trim().toUpperCase(), r)
    if (r.email?.trim()) byEmail.set(r.email.trim().toLowerCase(), r)
  }

  const addedColumns: string[] = []
  const updatedColumns: string[] = []
  const colIndexByAssignment = new Map<string, number>()

  for (const a of selectedAssignments) {
    const explicit = input.columnTargets?.[a.id]
    let colIdx = -1
    if (explicit && explicit !== '__new__') {
      colIdx = header.findIndex((h) => h === explicit)
    } else if (explicit !== '__new__') {
      colIdx = header.findIndex(
        (h) =>
          normalizeHeader(h) === normalizeHeader(a.title) ||
          stripCanvasIdSuffix(h) === normalizeHeader(a.title),
      )
    }

    if (colIdx >= 0) {
      colIndexByAssignment.set(a.id, colIdx)
      const colName = header[colIdx] ?? a.title
      if (!updatedColumns.includes(colName)) updatedColumns.push(colName)
    } else {
      colIdx = header.length
      header.push(a.title)
      colIndexByAssignment.set(a.id, colIdx)
      addedColumns.push(a.title)
    }
  }

  const matchedIds = new Set<string>()
  const unmatchedCanvasRows: string[] = []
  const outRows: string[][] = [header]

  for (let rIdx = 1; rIdx < grid.length; rIdx += 1) {
    const row = [...(grid[rIdx] ?? [])]
    while (row.length < header.length) row.push('')

    if (isPointsPossibleRow(row)) {
      for (const a of selectedAssignments) {
        const colIdx = colIndexByAssignment.get(a.id)
        if (colIdx !== undefined && colIdx >= templateColumns.length) {
          row[colIdx] = String(a.totalPoints)
        }
      }
      outRows.push(row)
      continue
    }

    if (isTestStudentRow(row)) {
      outRows.push(row)
      continue
    }

    const sisUser = sisUserCol >= 0 ? (row[sisUserCol] ?? '').trim().toUpperCase() : ''
    const sisLogin = sisLoginCol >= 0 ? (row[sisLoginCol] ?? '').trim() : ''
    const rawId = idCol >= 0 ? (row[idCol] ?? '').trim().toUpperCase() : ''
    const rawEmail = emailCol >= 0 ? (row[emailCol] ?? '').trim().toLowerCase() : ''

    const matched =
      (sisUser ? byExternalId.get(sisUser) : undefined) ??
      (sisLogin ? byExternalId.get(sisLogin.toUpperCase()) : undefined) ??
      (sisLogin ? byEmail.get(sisLogin.toLowerCase()) : undefined) ??
      (sisLogin && !sisLogin.includes('@')
        ? byEmail.get(`${sisLogin.toLowerCase()}@ucsd.edu`)
        : undefined) ??
      (rawEmail ? byEmail.get(rawEmail) : undefined) ??
      (rawId ? byExternalId.get(rawId) : undefined)

    if (!matched) {
      const label = (row[0] ?? '').trim() || sisUser || sisLogin || `Row ${rIdx + 1}`
      unmatchedCanvasRows.push(label)
      outRows.push(row)
      continue
    }

    matchedIds.add(matched.externalId || matched.displayName)
    for (const a of selectedAssignments) {
      const colIdx = colIndexByAssignment.get(a.id)
      if (colIdx === undefined) continue
      const score = matched.scores[a.id] ?? null
      if (score !== null) {
        row[colIdx] = String(score)
      } else if (fillZero) {
        row[colIdx] = '0'
      }
    }
    outRows.push(row)
  }

  const missingFromCanvas = input.rows
    .filter((r) => !matchedIds.has(r.externalId || r.displayName))
    .map((r) => `${r.displayName} (${r.externalId || r.email || 'no ID'})`)

  return {
    csv: serializeCsvGrid(outRows),
    templateColumns,
    matchedCount: matchedIds.size,
    unmatchedCanvasRows,
    missingFromCanvas,
    addedColumns,
    updatedColumns,
  }
}
