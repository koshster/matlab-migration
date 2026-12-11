import { describe, it, expect } from 'vitest'
import { mergeCanvasGradebookCsv, parseCsvGrid } from './canvasMerge'

const ASSIGNMENTS = [
  {
    id: 'a1',
    slug: 'hw-1',
    title: 'Truss HW 1',
    totalPoints: 10,
    isPublished: true,
    dueAt: '2026-10-15T23:59:00+00:00',
  },
  {
    id: 'a2',
    slug: 'hw-2',
    title: 'Beam HW 2',
    totalPoints: 8,
    isPublished: true,
    dueAt: '2026-10-22T23:59:00+00:00',
  },
]

const ROWS = [
  {
    studentId: 's1',
    displayName: 'Ada Lovelace',
    externalId: '123456789',
    email: 'ada@ucsd.edu',
    scores: { a1: 9.5, a2: null },
  },
  {
    studentId: 's2',
    displayName: 'Grace Hopper',
    externalId: 'A22222222',
    email: 'grace@ucsd.edu',
    scores: { a1: 10, a2: 8 },
  },
]

describe('canvasMerge', () => {
  it('parses quoted CSV fields and CRLF', () => {
    const grid = parseCsvGrid('\uFEFFStudent,ID\r\n"Lovelace, Ada",123456789\r\n')
    expect(grid).toEqual([
      ['Student', 'ID'],
      ['Lovelace, Ada', '123456789'],
    ])
  })

  it('merges selected assignments into an existing Canvas CSV while preserving metadata rows', () => {
    const template = [
      'Student,ID,SIS User ID,SIS Login ID,Section,Truss HW 1 (99812)',
      '    Points Possible,,,,,10',
      '"Lovelace, Ada",101,123456789,ada,Sec 01,',
      '"Hopper, Grace",102,A22222222,grace,Sec 01,5',
      '"Student, Test",999,,,,',
    ].join('\n')

    const res = mergeCanvasGradebookCsv({
      templateCsv: template,
      assignments: ASSIGNMENTS,
      rows: ROWS,
      selectedAssignmentIds: ['a1', 'a2'],
      fillZeroForMissing: false,
    })

    expect(res.matchedCount).toBe(2)
    expect(res.updatedColumns).toEqual(['Truss HW 1 (99812)'])
    expect(res.addedColumns).toEqual(['Beam HW 2'])
    expect(res.missingFromCanvas).toEqual([])
    expect(res.unmatchedCanvasRows).toEqual([])

    const out = parseCsvGrid(res.csv)
    expect(out[0]).toEqual([
      'Student',
      'ID',
      'SIS User ID',
      'SIS Login ID',
      'Section',
      'Truss HW 1 (99812)',
      'Beam HW 2',
    ])
    expect(out[1]).toEqual(['    Points Possible', '', '', '', '', '10', '8'])
    expect(out[2]).toEqual(['Lovelace, Ada', '101', '123456789', 'ada', 'Sec 01', '9.5', ''])
    expect(out[3]).toEqual(['Hopper, Grace', '102', 'A22222222', 'grace', 'Sec 01', '10', '8'])
    expect(out[4]?.[0]).toBe('Student, Test')
  })

  it('generates a standalone multi-assignment Canvas CSV when no template is uploaded', () => {
    const res = mergeCanvasGradebookCsv({
      templateCsv: null,
      assignments: ASSIGNMENTS,
      rows: ROWS,
      selectedAssignmentIds: ['a2'],
      fillZeroForMissing: true,
    })

    const out = parseCsvGrid(res.csv)
    expect(out[0]).toEqual(['Student', 'ID', 'SIS User ID', 'SIS Login ID', 'Section', 'Beam HW 2'])
    expect(out[1]).toEqual(['    Points Possible', '', '', '', '', '8'])
    expect(out[2]?.[5]).toBe('0')
    expect(out[3]?.[5]).toBe('8')
  })
})
