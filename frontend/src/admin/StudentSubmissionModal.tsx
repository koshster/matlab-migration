import { Suspense, useEffect, useMemo, useState, type FormEvent } from 'react'
import {
  useStudentSubmissionDetail,
  useUpdateStudentAccommodations,
  type StudentSubmissionProblem,
} from '../api/hooks'
import { getRenderer } from '../problems/registry'

interface Props {
  assignmentId: string
  studentId: string
  studentName: string
  totalPoints: number
  onClose: () => void
}

function toDatetimeLocalValue(iso: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function fromDatetimeLocalValue(val: string): string | null {
  if (!val.trim()) return null
  const d = new Date(val)
  if (Number.isNaN(d.getTime())) return null
  return d.toISOString()
}

function ProblemReplayCard({
  problem,
  onSaveProblemOverride,
  isSaving,
}: {
  problem: StudentSubmissionProblem
  onSaveProblemOverride: (problemId: string, score: number | null) => void
  isSaving: boolean
}) {
  const Renderer = useMemo(() => getRenderer(problem.problemType), [problem.problemType])
  const fields = useMemo(
    () => problem.answerSchema.groups.flatMap((g) => g.fields),
    [problem.answerSchema],
  )
  const [questionScore, setQuestionScore] = useState(
    problem.scoreOverride !== null ? String(problem.scoreOverride) : '',
  )

  useEffect(() => {
    setQuestionScore(problem.scoreOverride !== null ? String(problem.scoreOverride) : '')
  }, [problem.scoreOverride])

  return (
    <div className="rounded-lg border border-gray-200 bg-white p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-gray-100 pb-3">
        <div>
          <h4 className="text-sm font-semibold text-gray-900">
            Problem {problem.index}: {problem.prompt.title}
          </h4>
          {problem.prompt.body && (
            <p className="mt-0.5 text-xs text-gray-600">{problem.prompt.body}</p>
          )}
        </div>
        <div className="flex items-center gap-2 text-xs">
          <span
            className={[
              'rounded-full px-2.5 py-0.5 font-medium',
              problem.isPassed
                ? 'bg-green-100 text-green-800'
                : problem.attemptCount > 0
                  ? 'bg-red-100 text-red-800'
                  : 'bg-gray-100 text-gray-600',
            ].join(' ')}
          >
            {problem.isPassed
              ? 'Passed'
              : problem.attemptCount > 0
                ? 'Not passed'
                : 'No attempts'}
          </span>
          <span className="rounded bg-gray-100 px-2 py-0.5 font-medium tabular-nums text-gray-700">
            {problem.scoreOverride !== null
              ? `${problem.scoreOverride} / ${problem.points} pts (overridden)`
              : `${problem.bestNetScore} / ${problem.points} pts`}
          </span>
        </div>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2 rounded border border-gray-200 bg-gray-50 px-3 py-2 text-xs">
        <label
          htmlFor={`problem-override-${problem.problemId}`}
          className="font-medium text-gray-700"
        >
          Question score override (out of {problem.points}):
        </label>
        <input
          id={`problem-override-${problem.problemId}`}
          type="number"
          min={0}
          step="0.01"
          placeholder="Auto"
          value={questionScore}
          onChange={(e) => {
            setQuestionScore(e.target.value)
          }}
          className="w-24 rounded border border-gray-300 bg-white px-2 py-1 text-xs"
        />
        <button
          type="button"
          disabled={isSaving}
          onClick={() => {
            const trimmed = questionScore.trim()
            if (!trimmed) {
              onSaveProblemOverride(problem.problemId, null)
              return
            }
            const parsed = Number.parseFloat(trimmed)
            if (!Number.isNaN(parsed) && parsed >= 0) {
              onSaveProblemOverride(problem.problemId, parsed)
            }
          }}
          className="rounded border border-gray-300 bg-white px-2.5 py-1 font-medium text-gray-700 hover:bg-gray-100 disabled:opacity-50"
        >
          Apply
        </button>
        {problem.scoreOverride !== null && (
          <button
            type="button"
            disabled={isSaving}
            onClick={() => {
              onSaveProblemOverride(problem.problemId, null)
            }}
            className="rounded border border-gray-300 bg-white px-2 py-1 text-gray-600 hover:bg-gray-100 disabled:opacity-50"
          >
            Clear
          </button>
        )}
      </div>

      {problem.geometry && (
        <div className="my-3 overflow-hidden rounded-md border border-gray-100 bg-gray-50 p-2">
          <Suspense
            fallback={<div className="py-8 text-center text-xs text-gray-400">Loading diagram…</div>}
          >
            <Renderer geometry={problem.geometry} />
          </Suspense>
        </div>
      )}

      {fields.length > 0 && (
        <div className="mt-3 overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 text-xs">
            <thead className="bg-gray-50">
              <tr>
                <th className="px-3 py-1.5 text-left font-semibold text-gray-600">Field</th>
                <th className="px-3 py-1.5 text-left font-semibold text-gray-600">
                  Student answer
                </th>
                <th className="px-3 py-1.5 text-left font-semibold text-gray-600">
                  Reference solution
                </th>
                <th className="px-3 py-1.5 text-center font-semibold text-gray-600">Verdict</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {fields.map((f) => {
                const studentVal = problem.latestAnswers[f.key] as string | number | undefined
                const correctVal = problem.correctAnswers?.[f.key]
                const verdict = problem.latestVerdicts[f.key] as boolean | undefined
                return (
                  <tr key={f.key}>
                    <td className="px-3 py-1.5 font-medium text-gray-800">
                      {f.label}
                      {f.unit ? <span className="ml-1 text-gray-400">({f.unit})</span> : null}
                    </td>
                    <td className="px-3 py-1.5 tabular-nums text-gray-800">
                      {studentVal !== undefined && String(studentVal) !== '' ? (
                        String(studentVal)
                      ) : (
                        <span className="text-gray-400">—</span>
                      )}
                    </td>
                    <td className="px-3 py-1.5 tabular-nums text-gray-700">
                      {correctVal !== undefined ? (
                        String(correctVal)
                      ) : (
                        <span className="text-gray-400">—</span>
                      )}
                    </td>
                    <td className="px-3 py-1.5 text-center">
                      {verdict === true ? (
                        <span className="font-semibold text-green-700">✓</span>
                      ) : verdict === false ? (
                        <span className="font-semibold text-red-700">✗</span>
                      ) : (
                        <span className="text-gray-400">–</span>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {problem.attempts.length > 0 && (
        <details className="mt-3 rounded border border-gray-100 bg-gray-50 px-3 py-2 text-xs">
          <summary className="cursor-pointer font-medium text-gray-700">
            Attempt history ({problem.attempts.length})
          </summary>
          <ul className="mt-2 space-y-1.5">
            {problem.attempts.map((a) => (
              <li
                key={a.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded bg-white px-2.5 py-1.5 ring-1 ring-gray-200"
              >
                <span className="font-medium text-gray-800">
                  Attempt #{a.attemptNumber}{' '}
                  <span className={a.isPassed ? 'text-green-700' : 'text-red-700'}>
                    ({a.isPassed ? 'Passed' : 'Incorrect'})
                  </span>
                </span>
                <span className="tabular-nums text-gray-600">
                  Net: {a.netScore} · Raw: {a.rawScore}
                  {a.submittedAt ? ` · ${new Date(a.submittedAt).toLocaleString()}` : ''}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}

export default function StudentSubmissionModal({
  assignmentId,
  studentId,
  studentName,
  totalPoints,
  onClose,
}: Props) {
  const { data: detail, isLoading, error } = useStudentSubmissionDetail(assignmentId, studentId)
  const updateAccommodations = useUpdateStudentAccommodations(assignmentId, studentId)

  const [dueOverride, setDueOverride] = useState('')
  const [extraAttempts, setExtraAttempts] = useState('0')
  const [scoreOverride, setScoreOverride] = useState('')
  const [overrideReason, setOverrideReason] = useState('')
  const [saveNotice, setSaveNotice] = useState<string | null>(null)

  useEffect(() => {
    if (!detail) return
    setDueOverride(toDatetimeLocalValue(detail.dueAtOverride))
    setExtraAttempts(String(detail.extraAttempts))
    setScoreOverride(detail.scoreOverride !== null ? String(detail.scoreOverride) : '')
    setOverrideReason(detail.overrideReason ?? '')
  }, [detail])

  function handleSave(e: FormEvent) {
    e.preventDefault()
    setSaveNotice(null)
    const parsedExtra = Math.max(0, Number.parseInt(extraAttempts || '0', 10) || 0)
    const parsedScore =
      scoreOverride.trim() === '' ? null : Number.parseFloat(scoreOverride.trim())
    if (parsedScore !== null && (Number.isNaN(parsedScore) || parsedScore < 0)) {
      setSaveNotice('Score override must be a non-negative number.')
      return
    }

    updateAccommodations.mutate(
      {
        dueAtOverride: fromDatetimeLocalValue(dueOverride),
        extraAttempts: parsedExtra,
        scoreOverride: parsedScore,
        overrideReason: overrideReason.trim() || null,
      },
      {
        onSuccess: () => {
          setSaveNotice('Saved accommodations and overrides.')
        },
        onError: (err) => {
          setSaveNotice(err.message || 'Failed to save changes.')
        },
      },
    )
  }

  function handleProblemOverride(problemId: string, score: number | null) {
    setSaveNotice(null)
    updateAccommodations.mutate(
      { problemOverrides: { [problemId]: score } },
      {
        onSuccess: () => {
          setSaveNotice(score === null ? 'Cleared question score override.' : 'Saved question score override.')
        },
        onError: (err) => {
          setSaveNotice(err.message || 'Failed to save question override.')
        },
      },
    )
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      role="dialog"
      aria-modal="true"
      aria-label={`Submission details for ${detail?.student.name ?? studentName}`}
    >
      <div className="flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-lg border border-gray-200 bg-gray-50 shadow-lg">
        <header className="flex items-start justify-between gap-4 border-b border-gray-200 bg-white px-6 py-4">
          <div>
            <h3 className="text-lg font-semibold text-gray-900">
              {detail?.student.name ?? studentName}
            </h3>
            <p className="mt-0.5 text-xs text-gray-500">
              {detail?.student.pid ? `ID: ${detail.student.pid}` : ''}
              {detail?.student.email ? ` | ${detail.student.email}` : ''}
              {detail?.seed !== null && detail?.seed !== undefined
                ? ` | Seed: ${detail.seed}`
                : ''}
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

        <div className="flex-1 space-y-5 overflow-y-auto p-6">
          {isLoading && (
            <div className="flex justify-center py-12">
              <div className="h-8 w-8 animate-spin rounded-full border-4 border-blue-600 border-t-transparent" />
            </div>
          )}

          {error && (
            <div className="rounded-md border border-red-200 bg-red-50 p-4 text-sm text-red-700">
              {error.message || 'Could not load student submission details.'}
            </div>
          )}

          {detail && (
            <>
              <form
                onSubmit={handleSave}
                className="rounded-lg border border-gray-200 bg-white p-4 shadow-sm"
              >
                <h4 className="text-xs font-semibold uppercase tracking-wide text-gray-500">
                  Accommodations & Score Override
                </h4>
                <div className="mt-3 grid grid-cols-1 gap-4 sm:grid-cols-3">
                  <div>
                    <label
                      htmlFor="due-at-override"
                      className="block text-xs font-medium text-gray-700"
                    >
                      Due date extension
                    </label>
                    <div className="mt-1 flex gap-1">
                      <input
                        id="due-at-override"
                        type="datetime-local"
                        value={dueOverride}
                        onChange={(e) => {
                          setDueOverride(e.target.value)
                        }}
                        className="w-full rounded-md border border-gray-300 px-2.5 py-1.5 text-xs"
                      />
                      {dueOverride && (
                        <button
                          type="button"
                          onClick={() => {
                            setDueOverride('')
                          }}
                          className="rounded border border-gray-300 px-2 text-xs text-gray-600 hover:bg-gray-50"
                        >
                          Clear
                        </button>
                      )}
                    </div>
                  </div>

                  <div>
                    <label
                      htmlFor="extra-attempts"
                      className="block text-xs font-medium text-gray-700"
                    >
                      Extra attempts
                      {detail.assignmentMaxAttempts !== null
                        ? ` (base ${detail.assignmentMaxAttempts})`
                        : ' (unlimited)'}
                    </label>
                    <input
                      id="extra-attempts"
                      type="number"
                      min={0}
                      max={100}
                      value={extraAttempts}
                      onChange={(e) => {
                        setExtraAttempts(e.target.value)
                      }}
                      className="mt-1 w-full rounded-md border border-gray-300 px-2.5 py-1.5 text-xs"
                    />
                  </div>

                  <div>
                    <label
                      htmlFor="score-override"
                      className="block text-xs font-medium text-gray-700"
                    >
                      Score override (out of {totalPoints})
                    </label>
                    <div className="mt-1 flex gap-1">
                      <input
                        id="score-override"
                        type="number"
                        min={0}
                        step="0.01"
                        placeholder="Use computed score"
                        value={scoreOverride}
                        onChange={(e) => {
                          setScoreOverride(e.target.value)
                        }}
                        className="w-full rounded-md border border-gray-300 px-2.5 py-1.5 text-xs"
                      />
                      {scoreOverride && (
                        <button
                          type="button"
                          onClick={() => {
                            setScoreOverride('')
                          }}
                          className="rounded border border-gray-300 px-2 text-xs text-gray-600 hover:bg-gray-50"
                        >
                          Clear
                        </button>
                      )}
                    </div>
                  </div>
                </div>

                <div className="mt-3 flex flex-col gap-3 sm:flex-row sm:items-end">
                  <div className="flex-1">
                    <label
                      htmlFor="override-reason"
                      className="block text-xs font-medium text-gray-700"
                    >
                      Override / accommodation note
                    </label>
                    <input
                      id="override-reason"
                      type="text"
                      maxLength={512}
                      placeholder="e.g. OSD accommodation, partial credit for sign error"
                      value={overrideReason}
                      onChange={(e) => {
                        setOverrideReason(e.target.value)
                      }}
                      className="mt-1 w-full rounded-md border border-gray-300 px-2.5 py-1.5 text-xs"
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={updateAccommodations.isPending}
                    className="rounded-md bg-blue-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-50"
                  >
                    {updateAccommodations.isPending ? 'Saving…' : 'Save overrides'}
                  </button>
                </div>

                {saveNotice && (
                  <p className="mt-2 text-xs font-medium text-gray-700">{saveNotice}</p>
                )}
              </form>

              {!detail.started ? (
                <div className="rounded-lg border border-dashed border-gray-300 bg-white p-6 text-center text-sm text-gray-500">
                  This student has not started this assignment yet.
                </div>
              ) : (
                <div className="space-y-4">
                  {detail.problems.map((p) => (
                    <ProblemReplayCard
                      key={p.problemId}
                      problem={p}
                      onSaveProblemOverride={handleProblemOverride}
                      isSaving={updateAccommodations.isPending}
                    />
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}
