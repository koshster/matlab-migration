import { useState } from 'react'
import { useProblemTypes } from '../api/hooks'
import type { AdminProblemSlot, ParamFieldSpec, ProblemTypeInfo } from '../api/hooks'

interface PresetDef {
  label: string
  description?: string
  slots: Array<Record<string, number>>
}

const PRESETS_BY_TYPE: Record<string, PresetDef[]> = {
  truss: [
    {
      label: 'Standard (8)',
      description: '3 to 6 nodes, 2 per level',
      slots: [3, 3, 4, 4, 5, 5, 6, 6].map((n) => ({ num_nodes: n })),
    },
    {
      label: 'Gentle (6)',
      description: '3 to 4 nodes',
      slots: [3, 3, 3, 4, 4, 4].map((n) => ({ num_nodes: n })),
    },
    {
      label: 'Steep (8)',
      description: '4 to 8 nodes',
      slots: [4, 4, 5, 5, 6, 6, 7, 8].map((n) => ({ num_nodes: n })),
    },
    {
      label: 'Zero-Force Intro (5)',
      description: 'Identify zero-force members (4–6 nodes)',
      slots: [4, 4, 5, 5, 6].map((n) => ({
        num_nodes: n,
        question_mode: 2,
        load_count: 1,
      })),
    },
    {
      label: 'Mixed Forces & Zero-Force (6)',
      description: '3 zero-force warmups + 3 full force problems',
      slots: [
        { num_nodes: 4, question_mode: 2, load_count: 1 },
        { num_nodes: 5, question_mode: 2, load_count: 1 },
        { num_nodes: 6, question_mode: 2, load_count: 1 },
        { num_nodes: 4, question_mode: 1, load_count: 2 },
        { num_nodes: 5, question_mode: 1, load_count: 2 },
        { num_nodes: 6, question_mode: 1, load_count: 2 },
      ],
    },
  ],
  rigid_body: [
    {
      label: 'Intro Pin+Roller (4)',
      slots: [
        { support_case: 2, num_loads: 1, num_moments: 0, max_force: 3 },
        { support_case: 2, num_loads: 2, num_moments: 0, max_force: 3 },
        { support_case: 2, num_loads: 2, num_moments: 1, max_force: 4 },
        { support_case: 3, num_loads: 2, num_moments: 1, max_force: 4 },
      ],
    },
    {
      label: 'Balanced All Supports (6)',
      slots: [
        { support_case: 2, num_loads: 1, num_moments: 0, max_force: 3 },
        { support_case: 1, num_loads: 2, num_moments: 0, max_force: 3 },
        { support_case: 3, num_loads: 2, num_moments: 1, max_force: 4 },
        { support_case: 2, num_loads: 2, num_moments: 1, max_force: 4 },
        { support_case: 1, num_loads: 3, num_moments: 1, max_force: 5 },
        { support_case: 3, num_loads: 3, num_moments: 2, max_force: 5 },
      ],
    },
  ],
  beam: [
    {
      label: 'Reactions Only (6)',
      slots: [
        { question_mode: 1, support_case: 2, num_forces: 1, num_moments: 0, num_dist_forces: 0 },
        { question_mode: 1, support_case: 2, num_forces: 1, num_moments: 0, num_dist_forces: 1 },
        { question_mode: 1, support_case: 1, num_forces: 1, num_moments: 1, num_dist_forces: 0 },
        { question_mode: 1, support_case: 2, num_forces: 1, num_moments: 1, num_dist_forces: 1 },
        { question_mode: 1, support_case: 1, num_forces: 2, num_moments: 1, num_dist_forces: 1 },
        { question_mode: 1, support_case: 0, num_forces: 2, num_moments: 1, num_dist_forces: 2 },
      ],
    },
    {
      label: 'V & M Diagrams (6)',
      slots: [
        { question_mode: 2, support_case: 2, num_forces: 1, num_moments: 0, num_dist_forces: 0, num_choices: 4 },
        { question_mode: 2, support_case: 2, num_forces: 0, num_moments: 0, num_dist_forces: 1, num_choices: 4 },
        { question_mode: 2, support_case: 1, num_forces: 1, num_moments: 1, num_dist_forces: 0, num_choices: 4 },
        { question_mode: 2, support_case: 2, num_forces: 1, num_moments: 1, num_dist_forces: 1, num_choices: 4 },
        { question_mode: 2, support_case: 1, num_forces: 2, num_moments: 1, num_dist_forces: 1, num_choices: 5 },
        { question_mode: 2, support_case: 0, num_forces: 2, num_moments: 1, num_dist_forces: 2, num_choices: 6 },
      ],
    },
    {
      label: 'Two-Part Full Set (6)',
      slots: [
        { question_mode: 3, support_case: 2, num_forces: 1, num_moments: 0, num_dist_forces: 0, num_choices: 4 },
        { question_mode: 3, support_case: 2, num_forces: 1, num_moments: 0, num_dist_forces: 1, num_choices: 4 },
        { question_mode: 3, support_case: 1, num_forces: 1, num_moments: 1, num_dist_forces: 0, num_choices: 4 },
        { question_mode: 3, support_case: 2, num_forces: 1, num_moments: 1, num_dist_forces: 1, num_choices: 4 },
        { question_mode: 3, support_case: 1, num_forces: 2, num_moments: 1, num_dist_forces: 1, num_choices: 5 },
        { question_mode: 3, support_case: 0, num_forces: 2, num_moments: 1, num_dist_forces: 2, num_choices: 6 },
      ],
    },
    {
      label: 'Mixed Progression (6)',
      slots: [
        { question_mode: 1, support_case: 2, num_forces: 1, num_moments: 0, num_dist_forces: 1 },
        { question_mode: 1, support_case: 1, num_forces: 1, num_moments: 1, num_dist_forces: 1 },
        { question_mode: 2, support_case: 2, num_forces: 1, num_moments: 0, num_dist_forces: 1, num_choices: 4 },
        { question_mode: 2, support_case: 1, num_forces: 1, num_moments: 1, num_dist_forces: 1, num_choices: 4 },
        { question_mode: 3, support_case: 2, num_forces: 2, num_moments: 1, num_dist_forces: 1, num_choices: 4 },
        { question_mode: 3, support_case: 0, num_forces: 2, num_moments: 1, num_dist_forces: 2, num_choices: 5 },
      ],
    },
  ],
}

function defaultParams(info: ProblemTypeInfo): Record<string, number> {
  return Object.fromEntries(info.paramsSchema.map((f) => [f.name, f.default]))
}

export default function ProblemSlotEditor({
  problems,
  onChange,
  onPreview,
}: {
  problems: AdminProblemSlot[]
  onChange: (problems: AdminProblemSlot[]) => void
  onPreview?: (orderIndex: number) => void
}) {
  const { data: problemTypes, isLoading } = useProblemTypes()
  const [presetType, setPresetType] = useState<string>('')

  if (isLoading || !problemTypes || problemTypes.length === 0) {
    return <p className="text-sm text-gray-500">Loading problem types…</p>
  }

  // Hoisted `function` bodies below don't inherit the narrowing above.
  const types = problemTypes
  const infoFor = (type: string) =>
    types.find((t) => t.problemType === type) ?? types[0]

  const activePresetType =
    presetType && types.some((t) => t.problemType === presetType)
      ? presetType
      : (problems[0]?.problemType ?? types[0].problemType)
  const activePresets = PRESETS_BY_TYPE[activePresetType] ?? []

  // Renumber so orderIndex always matches position after any edit.
  const renumber = (slots: AdminProblemSlot[]) =>
    slots.map((s, i) => ({ ...s, orderIndex: i + 1 }))

  function addSlot() {
    const info = infoFor(activePresetType)
    // Explicit length check rather than bare indexing: noUncheckedIndexedAccess
    // is off, so `problems[n]` is typed non-nullable even when the array is
    // empty — which it is for a brand-new assignment.
    const previous =
      problems.length > 0 ? problems[problems.length - 1] : undefined
    onChange(
      renumber([
        ...problems,
        {
          orderIndex: problems.length + 1,
          problemType: previous?.problemType ?? info.problemType,
          // Copy the previous slot's settings — consecutive problems are
          // usually variations on each other.
          params: previous ? { ...previous.params } : defaultParams(info),
          points: previous?.points ?? 1,
        },
      ]),
    )
  }

  function applyPreset(preset: PresetDef) {
    const info = infoFor(activePresetType)
    onChange(
      renumber(
        preset.slots.map((overrides, i) => ({
          orderIndex: i + 1,
          problemType: info.problemType,
          params: { ...defaultParams(info), ...overrides },
          points: i < problems.length ? problems[i].points : 1,
        })),
      ),
    )
  }

  function updateSlot(index: number, patch: Partial<AdminProblemSlot>) {
    onChange(renumber(problems.map((s, i) => (i === index ? { ...s, ...patch } : s))))
  }

  function move(index: number, delta: number) {
    const target = index + delta
    if (target < 0 || target >= problems.length) return
    const next = [...problems]
    const [moved] = next.splice(index, 1)
    next.splice(target, 0, moved)
    onChange(renumber(next))
  }

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium text-gray-500">Presets for</span>
        {types.length > 1 && (
          <select
            aria-label="Preset problem type"
            value={activePresetType}
            onChange={(e) => { setPresetType(e.target.value) }}
            className="rounded-md border border-gray-300 bg-white px-2 py-1 text-xs font-medium text-gray-700"
          >
            {types.map((t) => (
              <option key={t.problemType} value={t.problemType}>
                {t.displayName}
              </option>
            ))}
          </select>
        )}
        {activePresets.map((preset) => (
          <button
            key={preset.label}
            type="button"
            title={preset.description}
            onClick={() => { applyPreset(preset) }}
            className="rounded-md border border-gray-300 px-2.5 py-1 text-xs font-medium text-gray-700 hover:border-blue-400 hover:text-blue-700"
          >
            {preset.label}
          </button>
        ))}
        {activePresetType === 'truss' && (
          <span className="text-xs text-gray-400">
            (node-count ramp: Standard 3–6, Gentle 3–4, Steep 4–8)
          </span>
        )}
      </div>

      {problems.length === 0 ? (
        <div className="rounded-lg border border-dashed border-gray-300 p-8 text-center">
          <p className="text-sm text-gray-500">
            No problems yet. Pick a preset above or add one at a time.
          </p>
        </div>
      ) : (
        <ul className="flex flex-col gap-2">
          {problems.map((slotSpec, i) => (
            <li
              key={slotSpec.orderIndex}
              className="rounded-lg border border-gray-200 bg-white p-3"
            >
              <div className="flex flex-wrap items-end gap-3">
                <span className="w-6 shrink-0 text-sm font-semibold text-gray-400">
                  {slotSpec.orderIndex}
                </span>

                {types.length > 1 ? (
                  <label className="flex flex-col gap-1">
                    <span className="text-xs font-medium text-gray-600">Type</span>
                    <select
                      value={slotSpec.problemType}
                      onChange={(e) => {
                        const info = infoFor(e.target.value)
                        updateSlot(i, {
                          problemType: info.problemType,
                          params: defaultParams(info),
                        })
                      }}
                      className="rounded-md border border-gray-300 px-2 py-1 text-sm"
                    >
                      {types.map((t) => (
                        <option key={t.problemType} value={t.problemType}>
                          {t.displayName}
                        </option>
                      ))}
                    </select>
                  </label>
                ) : (
                  <span className="pb-1 text-xs text-gray-500">
                    {infoFor(slotSpec.problemType).displayName}
                  </span>
                )}

                {infoFor(slotSpec.problemType).paramsSchema.map((field) => (
                  <ParamInput
                    key={field.name}
                    field={field}
                    value={slotSpec.params[field.name] ?? field.default}
                    onChange={(value) => {
                      updateSlot(i, { params: { ...slotSpec.params, [field.name]: value } })
                    }}
                  />
                ))}

                <label className="flex w-20 flex-col gap-1">
                  <span className="text-xs font-medium text-gray-600">Points</span>
                  <input
                    type="number"
                    min={0}
                    step={0.5}
                    value={slotSpec.points}
                    onChange={(e) => { updateSlot(i, { points: Number(e.target.value) }) }}
                    className="rounded-md border border-gray-300 px-2 py-1 text-sm"
                  />
                </label>

                <div className="ml-auto flex items-center gap-1">
                  {onPreview && (
                    <button
                      type="button"
                      onClick={() => { onPreview(slotSpec.orderIndex) }}
                      className="rounded-md px-2 py-1 text-xs font-medium text-blue-600 hover:bg-blue-50"
                    >
                      Preview
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => { move(i, -1) }}
                    disabled={i === 0}
                    aria-label={`Move problem ${String(slotSpec.orderIndex)} up`}
                    className="rounded-md px-2 py-1 text-xs text-gray-500 hover:bg-gray-100 disabled:opacity-30"
                  >
                    ↑
                  </button>
                  <button
                    type="button"
                    onClick={() => { move(i, 1) }}
                    disabled={i === problems.length - 1}
                    aria-label={`Move problem ${String(slotSpec.orderIndex)} down`}
                    className="rounded-md px-2 py-1 text-xs text-gray-500 hover:bg-gray-100 disabled:opacity-30"
                  >
                    ↓
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      onChange(renumber(problems.filter((_, idx) => idx !== i)))
                    }}
                    aria-label={`Remove problem ${String(slotSpec.orderIndex)}`}
                    className="rounded-md px-2 py-1 text-xs text-gray-500 hover:bg-red-50 hover:text-red-600"
                  >
                    ✕
                  </button>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}

      <div className="mt-3 flex items-center justify-between">
        <button
          type="button"
          onClick={addSlot}
          className="rounded-md border border-gray-300 px-3 py-1.5 text-sm font-medium text-gray-700 hover:border-blue-400 hover:text-blue-700"
        >
          Add problem
        </button>
        {problems.length > 0 && (
          <span className="text-xs text-gray-500">
            {problems.length} problems ·{' '}
            {problems.reduce((sum, s) => sum + s.points, 0)} points total
          </span>
        )}
      </div>
    </div>
  )
}

function ParamInput({
  field,
  value,
  onChange,
}: {
  field: ParamFieldSpec
  value: number
  onChange: (value: number) => void
}) {
  // A knob whose range is a closed set of choices arrives with labelled
  // options, so the builder shows "Downward only" rather than the bare 3 the
  // generator switches on. Values stay numeric either way, which keeps the
  // slot's params a flat number map and keeps this component generic.
  const options = field.options
  if (options && options.length > 0) {
    // A stored slot can hold a value outside the catalogue — a ramp preset
    // writes joint counts into whichever knob comes first, and an assignment
    // saved before an option was retired keeps its old code. Surfacing it as an
    // extra choice beats a silently blank select that saves a value the
    // instructor never picked.
    const known = options.some((option) => option.value === value)
    return (
      <label className="flex w-44 flex-col gap-1">
        <span className="text-xs font-medium text-gray-600" title={field.helpText}>
          {field.label}
        </span>
        <select
          value={value}
          aria-label={field.label}
          onChange={(e) => { onChange(Number(e.target.value)) }}
          className="rounded-md border border-gray-300 px-2 py-1 text-sm"
        >
          {options.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
          {!known && <option value={value}>{`Unknown (${String(value)})`}</option>}
        </select>
      </label>
    )
  }

  return (
    <label className="flex w-28 flex-col gap-1">
      <span className="text-xs font-medium text-gray-600" title={field.helpText}>
        {field.label}
      </span>
      <input
        type="number"
        value={value}
        min={field.minimum ?? undefined}
        max={field.maximum ?? undefined}
        step={field.step ?? (field.valueType === 'integer' ? 1 : 'any')}
        aria-label={field.label}
        onChange={(e) => { onChange(Number(e.target.value)) }}
        className="rounded-md border border-gray-300 px-2 py-1 text-sm"
      />
    </label>
  )
}
