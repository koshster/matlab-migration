import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { http, HttpResponse } from 'msw'
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import StudentAuthPage from './AuthPage'
import { SessionProvider } from '../context/SessionContext'
import { server } from '../mocks/server'

function renderStudentAuth() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={client}>
      <SessionProvider>
        <MemoryRouter initialEntries={['/student/login']}>
          <Routes>
            <Route path="/student/login" element={<StudentAuthPage />} />
            <Route path="/student/dashboard" element={<p>student dashboard</p>} />
          </Routes>
        </MemoryRouter>
      </SessionProvider>
    </QueryClientProvider>,
  )
}

describe('student google auth', () => {
  beforeEach(() => {
    sessionStorage.clear()
  })

  afterEach(() => {
    delete window.google
  })

  it('hides password tabs when studentPasswordAuthEnabled is false', async () => {
    server.use(
      http.get('http://localhost:8000/api/v1/auth/config', () =>
        HttpResponse.json({
          googleClientId: 'test-client.apps.googleusercontent.com',
          studentPasswordAuthEnabled: false,
        }),
      ),
    )

    window.google = {
      accounts: {
        id: {
          initialize: vi.fn(),
          renderButton: vi.fn(),
        },
      },
    }

    renderStudentAuth()

    expect(await screen.findByText(/use your @ucsd\.edu google account/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Sign In' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Register' })).toBeNull()
  })

  it('prompts for PID once when Google login returns needs_pid and navigates on completion', async () => {
    let capturedCallback: ((res: { credential?: string }) => void) | null = null
    window.google = {
      accounts: {
        id: {
          initialize: vi.fn((cfg: { callback: (res: { credential?: string }) => void }) => {
            capturedCallback = cfg.callback
          }),
          renderButton: vi.fn(),
        },
      },
    }

    server.use(
      http.get('http://localhost:8000/api/v1/auth/config', () =>
        HttpResponse.json({
          googleClientId: 'test-client.apps.googleusercontent.com',
          studentPasswordAuthEnabled: false,
        }),
      ),
      http.post('http://localhost:8000/api/v1/auth/student/google', () =>
        HttpResponse.json({
          status: 'needs_pid',
          pendingToken: 'pending-tok-123',
          email: 'carol@ucsd.edu',
        }),
      ),
      http.post('http://localhost:8000/api/v1/auth/student/google/complete', async ({ request }) => {
        const body = (await request.json()) as { pendingToken: string; pid: string }
        expect(body).toEqual({ pendingToken: 'pending-tok-123', pid: 'A55555555' })
        return HttpResponse.json({
          status: 'ok',
          student: { id: 's-carol', firstName: 'Carol', lastName: 'Late' },
        })
      }),
    )

    const user = userEvent.setup()
    renderStudentAuth()

    await waitFor(() => {
      expect(capturedCallback).not.toBeNull()
    })
    const cb = capturedCallback as ((res: { credential?: string }) => void) | null
    cb?.({ credential: 'mock-id-token' })

    expect(await screen.findByText(/carol@ucsd\.edu/i)).toBeInTheDocument()
    await user.type(screen.getByLabelText(/student id \(tsn or pid\)/i), 'A55555555')
    await user.click(screen.getByRole('button', { name: /continue/i }))

    expect(await screen.findByText('student dashboard')).toBeInTheDocument()
  })
})
