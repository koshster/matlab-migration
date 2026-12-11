import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { http, HttpResponse } from 'msw'
import { describe, it, expect, beforeEach } from 'vitest'
import CourseDetailPage from './CourseDetailPage'
import { InstructorProvider } from '../context/InstructorContext'
import { server } from '../mocks/server'

const INSTRUCTOR = { id: 'i1', name: 'Prof. Marko', email: 'marko@university.edu' }
const COURSE_ID = '11111111-1111-4111-8111-111111111111'

function renderGrades() {
  server.use(
    http.get('http://localhost:8000/api/v1/auth/instructor/me', () =>
      HttpResponse.json({ instructor: INSTRUCTOR }),
    ),
  )
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  sessionStorage.setItem('instructor_session', JSON.stringify(INSTRUCTOR))
  return render(
    <QueryClientProvider client={client}>
      <InstructorProvider>
        <MemoryRouter initialEntries={[`/admin/courses/${COURSE_ID}`]}>
          <Routes>
            <Route path="/admin/courses/:courseId" element={<CourseDetailPage />} />
            <Route path="/admin/login" element={<p>login</p>} />
          </Routes>
        </MemoryRouter>
      </InstructorProvider>
    </QueryClientProvider>,
  )
}

async function openGradesTab() {
  const user = userEvent.setup()
  renderGrades()
  await user.click(await screen.findByRole('tab', { name: 'Grades' }))
  return user
}

describe('instructor grades tab', () => {
  beforeEach(() => {
    sessionStorage.clear()
  })

  it('shows class summary statistics', async () => {
    await openGradesTab()

    expect(await screen.findByText('Students')).toBeInTheDocument()
    expect(screen.getByText('Completed')).toBeInTheDocument()
    expect(screen.getByText('Average')).toBeInTheDocument()
    // 1 of 3 students has final work; the average is over that one.
    expect(screen.getByText('over 1 graded')).toBeInTheDocument()
  })

  it('lists every roster student, including one who never started', async () => {
    await openGradesTab()

    expect(await screen.findByText('Alice Chen')).toBeInTheDocument()
    expect(screen.getByText('Bob Torres')).toBeInTheDocument()
    // The point of a roster-driven denominator: absence is visible.
    expect(screen.getByText('Carol Kim')).toBeInTheDocument()
    expect(screen.getByText('Not started')).toBeInTheDocument()
  })

  it('withholds a score until the student’s work is final', async () => {
    await openGradesTab()

    const alice = (await screen.findByText('Alice Chen')).closest('tr')
    const bob = screen.getByText('Bob Torres').closest('tr')
    if (!alice || !bob) throw new Error('expected a row per student')

    expect(within(alice).getByText('3 / 3')).toBeInTheDocument()
    // Bob is mid-assignment: showing a partial score as a grade would
    // misrepresent him.
    expect(within(bob).getByText('—')).toBeInTheDocument()
  })

  it('filters the roster by status', async () => {
    const user = await openGradesTab()
    await screen.findByText('Alice Chen')

    await user.click(screen.getByRole('button', { name: /^Not started \(1\)$/ }))

    expect(screen.getByText('Carol Kim')).toBeInTheDocument()
    expect(screen.queryByText('Alice Chen')).toBeNull()
  })

  it('searches by name or student id', async () => {
    const user = await openGradesTab()
    await screen.findByText('Alice Chen')

    await user.type(screen.getByLabelText('Search students'), 'A22222222')

    expect(screen.getByText('Bob Torres')).toBeInTheDocument()
    expect(screen.queryByText('Alice Chen')).toBeNull()
  })

  it('shows per-problem success rates', async () => {
    await openGradesTab()

    expect(await screen.findByText('Success rate by problem')).toBeInTheDocument()
    // Problem 2: one of two students who attempted it got it right.
    expect(screen.getByText('50% of 2')).toBeInTheDocument()
  })

  it('opens student submission modal on name click and saves overrides', async () => {
    let patchBody: Record<string, unknown> | null = null
    server.use(
      http.get(
        'http://localhost:8000/api/v1/admin/assignments/:assignmentId/students/:studentId',
        ({ params }) =>
          HttpResponse.json({
            assignmentId: params['assignmentId'],
            student: {
              id: params['studentId'],
              name: 'Alice Chen',
              email: 'alice@ucsd.edu',
              pid: 'A11111111',
            },
            started: true,
            seed: 42,
            startedAt: '2026-10-01T10:00:00+00:00',
            submittedAt: '2026-10-01T11:00:00+00:00',
            finalizedAt: '2026-10-01T11:00:00+00:00',
            finalScore: 3,
            dueAtOverride: null,
            extraAttempts: 0,
            scoreOverride: null,
            problemOverrides: {},
            overrideReason: null,
            assignmentMaxAttempts: 3,
            effectiveMaxAttempts: 3,
            effectiveDueAt: null,
            problems: [
              {
                problemId: 'p1',
                index: 1,
                problemType: 'rigid_body',
                points: 3,
                isPassed: true,
                bestNetScore: 3,
                scoreOverride: null,
                attemptCount: 1,
                attempts: [
                  {
                    id: 'sub1',
                    attemptNumber: 1,
                    answers: { reaction_Ay: 10 },
                    rawScore: 3,
                    netScore: 3,
                    isPassed: true,
                    fieldVerdicts: { reaction_Ay: true },
                    submittedAt: '2026-10-01T10:30:00+00:00',
                  },
                ],
                prompt: { title: 'Beam Reactions', body: 'Find Ay.', notes: [] },
                geometry: null,
                answerSchema: {
                  groups: [
                    {
                      id: 'g1',
                      label: 'Reactions',
                      fields: [{ key: 'reaction_Ay', label: 'Ay', unit: 'kN' }],
                    },
                  ],
                },
                correctAnswers: { reaction_Ay: 10 },
                latestAnswers: { reaction_Ay: 10 },
                latestVerdicts: { reaction_Ay: true },
              },
            ],
          }),
      ),
      http.patch(
        'http://localhost:8000/api/v1/admin/assignments/:assignmentId/students/:studentId',
        async ({ request, params }) => {
          patchBody = (await request.json()) as Record<string, unknown>
          return HttpResponse.json({
            assignmentId: params['assignmentId'],
            studentId: params['studentId'],
            dueAtOverride: null,
            extraAttempts: 2,
            scoreOverride: 2.5,
            problemOverrides: {},
            overrideReason: 'Partial credit',
            effectiveMaxAttempts: 5,
            effectiveDueAt: null,
          })
        },
      ),
    )

    const user = await openGradesTab()
    await user.click(await screen.findByRole('button', { name: 'Alice Chen' }))

    const dialog = await screen.findByRole('dialog', {
      name: /submission details for alice chen/i,
    })
    expect(within(dialog).getByText(/problem 1: beam reactions/i)).toBeInTheDocument()
    expect(within(dialog).getByText(/attempt history \(1\)/i)).toBeInTheDocument()

    const extraInput = within(dialog).getByLabelText(/extra attempts/i)
    await user.clear(extraInput)
    await user.type(extraInput, '2')

    const scoreInput = within(dialog).getByLabelText(/^score override/i)
    await user.type(scoreInput, '2.5')

    const reasonInput = within(dialog).getByLabelText(/override \/ accommodation note/i)
    await user.type(reasonInput, 'Partial credit')

    await user.click(within(dialog).getByRole('button', { name: /save overrides/i }))

    expect(
      await within(dialog).findByText(/saved accommodations and overrides/i),
    ).toBeInTheDocument()
    expect(patchBody).toMatchObject({
      extraAttempts: 2,
      scoreOverride: 2.5,
      overrideReason: 'Partial credit',
    })
  })

  it('displays Extended and Overridden badges when accommodations are set', async () => {
    server.use(
      http.get('http://localhost:8000/api/v1/admin/assignments/:assignmentId/gradebook', () =>
        HttpResponse.json({
          assignmentId: 'a1',
          problems: [{ index: 1, problemType: 'truss', points: 3, gradeable: true }],
          rows: [
            {
              studentId: 's-ext',
              displayName: 'Grace Hopper',
              externalId: 'A99999999',
              status: 'submitted',
              earned: 2.5,
              total: 3,
              submittedAt: '2026-10-01T10:00:00+00:00',
              lastActivityAt: '2026-10-01T10:00:00+00:00',
              dueAtOverride: '2026-10-05T10:00:00+00:00',
              extraAttempts: 1,
              scoreOverride: 2.5,
              problemOverrides: {},
              overrideReason: 'OSD',
              problems: [{ index: 1, status: 'correct', attemptCount: 1 }],
            },
          ],
        }),
      ),
    )

    await openGradesTab()
    const row = (await screen.findByText('Grace Hopper')).closest('tr')
    if (!row) throw new Error('expected Grace Hopper row')
    expect(within(row).getByText('Extended')).toBeInTheDocument()
    expect(within(row).getByText('Overridden')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Extended \(1\)$/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Overridden \(1\)$/ })).toBeInTheDocument()
  })

  it('opens Canvas CSV Sync modal, uploads template, and previews merge', async () => {
    server.use(
      http.get('http://localhost:8000/api/v1/admin/courses/:courseId/gradebook', ({ params }) =>
        HttpResponse.json({
          courseId: params['courseId'],
          assignments: [
            {
              id: 'a1',
              slug: 'hw1',
              title: 'Truss HW 1',
              totalPoints: 10,
              isPublished: true,
              dueAt: null,
            },
            {
              id: 'a2',
              slug: 'hw2',
              title: 'Beam HW 2',
              totalPoints: 8,
              isPublished: false,
              dueAt: null,
            },
          ],
          rows: [
            {
              studentId: 's1',
              displayName: 'Alice Chen',
              externalId: '123456789',
              email: 'alice@ucsd.edu',
              scores: { a1: 9, a2: null },
            },
          ],
        }),
      ),
    )

    const user = await openGradesTab()
    await user.click(await screen.findByRole('button', { name: /canvas csv sync/i }))

    const dialog = await screen.findByRole('dialog', { name: /canvas csv sync/i })
    expect(await within(dialog).findByText(/1 of 2/i)).toBeInTheDocument()

    const fileInput = dialog.querySelector('input[type="file"]')
    if (!(fileInput instanceof HTMLInputElement)) throw new Error('expected file input')
    const csvContent = [
      'Student,ID,SIS User ID,SIS Login ID,Section,Truss HW 1 (111)',
      '    Points Possible,,,,,10',
      '"Chen, Alice",101,123456789,alice,Sec 01,',
    ].join('\n')
    const file = new File([csvContent], 'canvas-export.csv', { type: 'text/csv' })
    await user.upload(fileInput, file)

    expect(await within(dialog).findByText(/Loaded: canvas-export\.csv/i)).toBeInTheDocument()
    expect(within(dialog).getByText('1 / 1')).toBeInTheDocument()
  })
})
