import { useEffect, useMemo, useState } from 'react'
import { useCourseGradebook } from '../api/hooks'
import { mergeCanvasGradebookCsv } from './canvasMerge'

interface Props {
  courseId: string
  onClose: () => void
}

const RESERVED_CANVAS_COLS = new Set([
  'student',
  'id',
  'sis user id',
  'sis login id',
  'section',
  'integration id',
  'root account',
])

export default function CanvasSyncModal({ courseId, onClose }: Props) {
  const { data: courseBook, isLoading, error } = useCourseGradebook(courseId)
  const [templateName, setTemplateName] = useState<string | null>(null)
  const [templateCsv, setTemplateCsv] = useState<string | null>(null)
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [initialized, setInitialized] = useState(false)
  const [fillZero, setFillZero] = useState(false)
  const [columnTargets, setColumnTargets] = useState<Record<string, string>>({})

  useEffect(() => {
    if (!courseBook || initialized) return
    setSelectedIds(courseBook.assignments.filter((a) => a.isPublished).map((a) => a.id))
    setInitialized(true)
  }, [courseBook, initialized])

  const mergeResult = useMemo(() => {
    if (!courseBook) return null
    return mergeCanvasGradebookCsv({
      templateCsv,
      assignments: courseBook.assignments,
      rows: courseBook.rows,
      selectedAssignmentIds: selectedIds,
      fillZeroForMissing: fillZero,
      columnTargets,
    })
  }, [courseBook, templateCsv, selectedIds, fillZero, columnTargets])

  const assignableTemplateCols = useMemo(() => {
    if (!mergeResult) return []
    return mergeResult.templateColumns.filter(
      (col) => col.trim() !== '' && !RESERVED_CANVAS_COLS.has(col.trim().toLowerCase()),
    )
  }, [mergeResult])

  function toggleAssignment(id: string) {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    )
  }

  function handleDownload() {
    if (!mergeResult) return
    const blob = new Blob([mergeResult.csv], { type: 'text/csv;charset=utf-8;' })
    const url = URL.createObjectURL(blob)
    const a = Object.assign(document.createElement('a'), {
      href: url,
      download: templateName ? `filled-${templateName}` : 'canvas-gradebook.csv',
    })
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      role="dialog"
      aria-modal="true"
      aria-label="Canvas CSV Sync"
    >
      <div className="flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-lg border border-gray-200 bg-gray-50 shadow-lg">
        <header className="flex items-start justify-between gap-4 border-b border-gray-200 bg-white px-6 py-4">
          <div>
            <h3 className="text-lg font-semibold text-gray-900">Canvas CSV Sync</h3>
            <p className="mt-0.5 text-xs text-gray-500">
              Upload your current Canvas gradebook export to fill in selected assignments, or
              generate a fresh multi-assignment Canvas CSV.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md border border-gray-300 px-3 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-100"
          >
            Close
          </button>
        </header>

        <div className="flex-1 space-y-4 overflow-y-auto p-6">
          {isLoading && (
            <div className="flex justify-center py-12">
              <div className="h-8 w-8 animate-spin rounded-full border-4 border-blue-600 border-t-transparent" />
            </div>
          )}

          {error && (
            <div className="rounded-md border border-red-200 bg-red-50 p-4 text-sm text-red-700">
              {error.message || 'Could not load course gradebook.'}
            </div>
          )}

          {courseBook && (
            <>
              <section className="rounded-lg border border-gray-200 bg-white p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h4 className="text-sm font-semibold text-gray-900">
                      1. Existing Canvas CSV (optional)
                    </h4>
                    <p className="text-xs text-gray-500">
                      {templateName
                        ? `Loaded: ${templateName}`
                        : 'No file uploaded. Will generate a standalone Canvas CSV.'}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <label className="cursor-pointer rounded-md border border-gray-300 bg-white px-3 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-50">
                      Upload Canvas CSV
                      <input
                        type="file"
                        accept=".csv"
                        className="hidden"
                        onChange={(e) => {
                          const file = e.target.files?.[0]
                          if (!file) return
                          setTemplateName(file.name)
                          const reader = new FileReader()
                          reader.onload = () => {
                            if (typeof reader.result === 'string') {
                              setTemplateCsv(reader.result)
                            }
                          }
                          reader.readAsText(file)
                          e.target.value = ''
                        }}
                      />
                    </label>
                    {templateCsv && (
                      <button
                        type="button"
                        onClick={() => {
                          setTemplateCsv(null)
                          setTemplateName(null)
                          setColumnTargets({})
                        }}
                        className="rounded-md border border-gray-300 px-2.5 py-1.5 text-xs text-gray-600 hover:bg-gray-50"
                      >
                        Clear
                      </button>
                    )}
                  </div>
                </div>
              </section>

              <section className="rounded-lg border border-gray-200 bg-white p-4">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-gray-100 pb-2.5">
                  <h4 className="text-sm font-semibold text-gray-900">
                    2. Assignments to include ({selectedIds.length} of{' '}
                    {courseBook.assignments.length})
                  </h4>
                  <div className="flex gap-1.5 text-xs">
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedIds(courseBook.assignments.map((a) => a.id))
                      }}
                      className="rounded border border-gray-300 px-2 py-1 text-gray-700 hover:bg-gray-50"
                    >
                      All
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedIds(
                          courseBook.assignments.filter((a) => a.isPublished).map((a) => a.id),
                        )
                      }}
                      className="rounded border border-gray-300 px-2 py-1 text-gray-700 hover:bg-gray-50"
                    >
                      Published only
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedIds([])
                      }}
                      className="rounded border border-gray-300 px-2 py-1 text-gray-700 hover:bg-gray-50"
                    >
                      None
                    </button>
                  </div>
                </div>

                {courseBook.assignments.length === 0 ? (
                  <p className="mt-3 text-xs text-gray-500">No assignments in this course yet.</p>
                ) : (
                  <div className="mt-3 space-y-2">
                    {courseBook.assignments.map((a) => {
                      const checked = selectedIds.includes(a.id)
                      return (
                        <div
                          key={a.id}
                          className="flex flex-wrap items-center justify-between gap-2 rounded border border-gray-100 bg-gray-50 px-3 py-2 text-xs"
                        >
                          <label className="flex items-center gap-2 font-medium text-gray-800">
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() => {
                                toggleAssignment(a.id)
                              }}
                            />
                            <span>{a.title}</span>
                            <span className="text-gray-400">({a.totalPoints} pts)</span>
                            {!a.isPublished && (
                              <span className="rounded bg-gray-200 px-1.5 py-0.5 text-[10px] text-gray-600">
                                Draft
                              </span>
                            )}
                          </label>

                          {checked && templateCsv && (
                            <select
                              aria-label={`Canvas column for ${a.title}`}
                              value={columnTargets[a.id] ?? ''}
                              onChange={(e) => {
                                const val = e.target.value
                                setColumnTargets((prev) => ({ ...prev, [a.id]: val }))
                              }}
                              className="rounded border border-gray-300 bg-white px-2 py-1 text-xs text-gray-700"
                            >
                              <option value="">Auto-match or add new column</option>
                              <option value="__new__">Always add as new column</option>
                              {assignableTemplateCols.map((col) => (
                                <option key={col} value={col}>
                                  Update: {col}
                                </option>
                              ))}
                            </select>
                          )}
                        </div>
                      )
                    })}
                  </div>
                )}

                <label className="mt-3 flex items-center gap-2 text-xs text-gray-700">
                  <input
                    type="checkbox"
                    checked={fillZero}
                    onChange={(e) => {
                      setFillZero(e.target.checked)
                    }}
                  />
                  Fill 0 for unfinalized or unsubmitted work (unchecked leaves cells blank so Canvas
                  does not overwrite existing grades)
                </label>
              </section>

              {mergeResult && (
                <section className="rounded-lg border border-gray-200 bg-white p-4 text-xs">
                  <h4 className="text-sm font-semibold text-gray-900">3. Preview</h4>
                  <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-3">
                    <div className="rounded bg-gray-50 px-3 py-2">
                      <span className="text-gray-500">Matched students:</span>{' '}
                      <strong className="text-gray-900">
                        {mergeResult.matchedCount} / {courseBook.rows.length}
                      </strong>
                    </div>
                    <div className="rounded bg-gray-50 px-3 py-2">
                      <span className="text-gray-500">Columns updated:</span>{' '}
                      <strong className="text-gray-900">{mergeResult.updatedColumns.length}</strong>
                    </div>
                    <div className="rounded bg-gray-50 px-3 py-2">
                      <span className="text-gray-500">New columns:</span>{' '}
                      <strong className="text-gray-900">{mergeResult.addedColumns.length}</strong>
                    </div>
                  </div>

                  {mergeResult.missingFromCanvas.length > 0 && (
                    <details className="mt-2 text-amber-800">
                      <summary className="cursor-pointer font-medium">
                        {mergeResult.missingFromCanvas.length} course student(s) not found in the
                        uploaded Canvas CSV
                      </summary>
                      <p className="mt-1 text-gray-600">
                        {mergeResult.missingFromCanvas.join(', ')}
                      </p>
                    </details>
                  )}

                  {mergeResult.unmatchedCanvasRows.length > 0 && (
                    <details className="mt-1 text-gray-700">
                      <summary className="cursor-pointer font-medium">
                        {mergeResult.unmatchedCanvasRows.length} Canvas CSV row(s) had no matching
                        course roster entry (kept unchanged)
                      </summary>
                      <p className="mt-1 text-gray-600">
                        {mergeResult.unmatchedCanvasRows.join(', ')}
                      </p>
                    </details>
                  )}
                </section>
              )}
            </>
          )}
        </div>

        <footer className="flex justify-end gap-2 border-t border-gray-200 bg-white px-6 py-3">
          <button
            type="button"
            onClick={onClose}
            className="rounded-md border border-gray-300 px-4 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={!mergeResult || selectedIds.length === 0}
            onClick={handleDownload}
            className="rounded-md bg-blue-600 px-4 py-1.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
          >
            Download Filled Canvas CSV
          </button>
        </footer>
      </div>
    </div>
  )
}
