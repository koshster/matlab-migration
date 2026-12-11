import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { http, HttpResponse } from 'msw'
import { describe, it, expect, beforeEach } from 'vitest'
import WorkspaceLayout from './WorkspaceLayout'
import { SessionProvider } from '../context/SessionContext'
import { server } from '../mocks/server'

function renderWorkspace() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  localStorage.setItem(
    'statics_session',
    JSON.stringify({ studentId: 's1', firstName: 'Ada', lastName: 'Lovelace' }),
  )
  return render(
    <QueryClientProvider client={client}>
      <SessionProvider>
        <MemoryRouter initialEntries={['/assignment/hw1']}>
          <Routes>
            <Route path="/assignment/:slug" element={<WorkspaceLayout />} />
            <Route path="/assignment/:slug/submitted" element={<p>submitted page</p>} />
          </Routes>
        </MemoryRouter>
      </SessionProvider>
    </QueryClientProvider>,
  )
}

describe('workspace submit confirmation modal', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it('shows custom modal warning for unattempted problems and remaining attempts', async () => {
    server.use(
      http.get('http://localhost:8000/api/v1/assignments/:slug', () =>
        HttpResponse.json({
          slug: 'hw1',
          title: 'HW 1',
          problemCount: 2,
          status: 'in_progress',
          feedbackMode: 'per_field',
          maxAttempts: 3,
          dueAt: '2026-12-31T23:59:00+00:00',
          locked: false,
          lockReason: null,
          closesAt: '2026-12-31T23:59:00+00:00',
          revealSolutions: false,
          problems: [
            { index: 1, status: 'incorrect', attemptCount: 1, locked: false },
            { index: 2, status: 'no_attempt', attemptCount: 0, locked: false },
          ],
        }),
      ),
    )

    const user = userEvent.setup()
    renderWorkspace()

    const submitBtn = await screen.findByRole('button', { name: /^submit$/i })
    await user.click(submitBtn)

    const dialog = await screen.findByRole('dialog', { name: /submit assignment\?/i })
    expect(within(dialog).getByText(/you have not attempted/i)).toBeInTheDocument()
    expect(within(dialog).getByText(/Problem #2/)).toBeInTheDocument()
    expect(
      within(dialog).getByText(/you still have remaining check attempts on/i),
    ).toBeInTheDocument()
    expect(within(dialog).getByText(/Problems #1, #2/)).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: /submit anyway/i }))
    expect(await screen.findByText('submitted page')).toBeInTheDocument()
  })
})
