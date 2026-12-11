import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  useAuthConfig,
  useStudentGoogleComplete,
  useStudentGoogleLogin,
  useStudentLogin,
  useStudentRegister,
} from '../api/hooks'
import { useSetSession } from '../context/SessionContext'
import { ApiError } from '../api/client'

interface GoogleIdClient {
  initialize: (config: {
    client_id: string
    callback: (response: { credential?: string }) => void
    hd?: string
  }) => void
  renderButton: (
    parent: HTMLElement,
    options: { theme?: string; size?: string; width?: number; text?: string },
  ) => void
}

declare global {
  interface Window {
    google?: {
      accounts?: {
        id?: GoogleIdClient
      }
    }
  }
}

type Tab = 'login' | 'register'

export default function StudentAuthPage() {
  const navigate = useNavigate()
  const setSession = useSetSession()
  const [tab, setTab] = useState<Tab>('login')
  const [registeredPid, setRegisteredPid] = useState<string | null>(null)

  const { data: authConfig } = useAuthConfig()
  const googleLoginMutation = useStudentGoogleLogin()
  const googleCompleteMutation = useStudentGoogleComplete()
  const loginMutation = useStudentLogin()
  const registerMutation = useStudentRegister()

  const [pendingGoogle, setPendingGoogle] = useState<{ token: string; email: string } | null>(null)
  const [pendingPid, setPendingPid] = useState('')
  const googleButtonRef = useRef<HTMLDivElement | null>(null)
  const googleMutateRef = useRef(googleLoginMutation.mutate)
  googleMutateRef.current = googleLoginMutation.mutate

  const googleClientId = authConfig?.googleClientId ?? null
  const passwordAuthEnabled = authConfig?.studentPasswordAuthEnabled ?? true

  useEffect(() => {
    if (!googleClientId || pendingGoogle) return

    let cancelled = false
    const renderGoogleButton = () => {
      if (cancelled || !googleButtonRef.current) return
      const idApi = window.google?.accounts?.id
      if (!idApi) return
      googleButtonRef.current.innerHTML = ''
      idApi.initialize({
        client_id: googleClientId,
        hd: 'ucsd.edu',
        callback: ({ credential }) => {
          if (!credential) return
          googleMutateRef.current(
            { credential },
            {
              onSuccess: (data) => {
                if (data.status === 'ok' && data.student) {
                  setSession({
                    studentId: data.student.id,
                    firstName: data.student.firstName,
                    lastName: data.student.lastName,
                  })
                  void navigate('/student/dashboard')
                } else if (data.status === 'needs_pid' && data.pendingToken) {
                  setPendingGoogle({ token: data.pendingToken, email: data.email ?? '' })
                }
              },
            },
          )
        },
      })
      idApi.renderButton(googleButtonRef.current, {
        theme: 'outline',
        size: 'large',
        width: 320,
        text: 'signin_with',
      })
    }

    if (window.google?.accounts?.id) {
      renderGoogleButton()
      return () => {
        cancelled = true
      }
    }

    const existing = document.querySelector<HTMLScriptElement>(
      'script[src="https://accounts.google.com/gsi/client"]',
    )
    if (existing) {
      existing.addEventListener('load', renderGoogleButton)
      return () => {
        cancelled = true
        existing.removeEventListener('load', renderGoogleButton)
      }
    }

    const script = document.createElement('script')
    script.src = 'https://accounts.google.com/gsi/client'
    script.async = true
    script.defer = true
    script.addEventListener('load', renderGoogleButton)
    document.head.appendChild(script)
    return () => {
      cancelled = true
      script.removeEventListener('load', renderGoogleButton)
    }
  }, [googleClientId, pendingGoogle, navigate, setSession])

  function handleGoogleComplete(e: FormEvent) {
    e.preventDefault()
    if (!pendingGoogle) return
    googleCompleteMutation.mutate(
      { pendingToken: pendingGoogle.token, pid: pendingPid },
      {
        onSuccess: (data) => {
          if (data.status === 'ok' && data.student) {
            setSession({
              studentId: data.student.id,
              firstName: data.student.firstName,
              lastName: data.student.lastName,
            })
            void navigate('/student/dashboard')
          }
        },
      },
    )
  }

  const [loginFields, setLoginFields] = useState({ pid: '', password: '' })
  const [registerFields, setRegisterFields] = useState({
    pid: '',
    firstName: '',
    lastName: '',
    password: '',
    confirmPassword: '',
  })
  const [passwordMismatch, setPasswordMismatch] = useState(false)

  function handleLoginChange(e: React.ChangeEvent<HTMLInputElement>) {
    setLoginFields((f) => ({ ...f, [e.target.name]: e.target.value }))
  }

  function handleRegisterChange(e: React.ChangeEvent<HTMLInputElement>) {
    setRegisterFields((f) => ({ ...f, [e.target.name]: e.target.value }))
    if (e.target.name === 'confirmPassword' || e.target.name === 'password') {
      setPasswordMismatch(false)
    }
  }

  function handleLogin(e: FormEvent) {
    e.preventDefault()
    loginMutation.mutate(loginFields, {
      onSuccess: (data) => {
        setSession({ studentId: data.student.id, firstName: data.student.firstName, lastName: data.student.lastName })
        void navigate('/student/dashboard')
      },
    })
  }

  function handleRegister(e: FormEvent) {
    e.preventDefault()
    if (registerFields.password !== registerFields.confirmPassword) {
      setPasswordMismatch(true)
      return
    }
    // Built explicitly so confirmPassword — or any field added to the form
    // later — can never be sent to the API by accident.
    const body = {
      pid: registerFields.pid,
      firstName: registerFields.firstName,
      lastName: registerFields.lastName,
      password: registerFields.password,
    }
    registerMutation.mutate(body, {
      onSuccess: () => {
        setRegisteredPid(body.pid)
        setRegisterFields({ pid: '', firstName: '', lastName: '', password: '', confirmPassword: '' })
        setTab('login')
      },
    })
  }

  const loginError = loginMutation.error
  const registerError = registerMutation.error
  const googleError = googleLoginMutation.error ?? googleCompleteMutation.error

  return (
    <main className="flex min-h-screen items-center justify-center bg-gray-50 p-4">
      <div className="w-full max-w-sm rounded-lg border border-gray-200 bg-white p-8 shadow-sm">
        <h1 className="mb-1 text-2xl font-bold text-gray-900">Statics Platform</h1>
        <p className="mb-6 text-sm text-gray-500">Student portal</p>

        {pendingGoogle ? (
          <form onSubmit={handleGoogleComplete} className="flex flex-col gap-4">
            <div className="rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-xs text-blue-900">
              Signed in as <strong>{pendingGoogle.email}</strong>. Enter your UCSD PID once to
              link your course roster.
            </div>
            <Field
              id="google-pid"
              name="pid"
              label="Student ID (TSN or PID)"
              type="text"
              value={pendingPid}
              onChange={(e) => {
                setPendingPid(e.target.value)
              }}
              disabled={googleCompleteMutation.isPending}
              placeholder="123456789 or A12345678"
            />
            {googleError && (
              <p className="text-sm text-red-600">
                {googleError instanceof ApiError ? googleError.message : 'Something went wrong.'}
              </p>
            )}
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => {
                  setPendingGoogle(null)
                  setPendingPid('')
                }}
                className="rounded-lg border border-gray-300 px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50"
              >
                Back
              </button>
              <button
                type="submit"
                disabled={googleCompleteMutation.isPending || !pendingPid.trim()}
                className="flex-1 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {googleCompleteMutation.isPending ? 'Linking…' : 'Continue'}
              </button>
            </div>
          </form>
        ) : (
          <>
            {googleClientId && (
              <div className="mb-5">
                <div ref={googleButtonRef} className="flex justify-center" />
                <p className="mt-2 text-center text-xs text-gray-400">
                  Use your @ucsd.edu Google account
                </p>
                {googleError && (
                  <p className="mt-2 text-center text-sm text-red-600">
                    {googleError instanceof ApiError
                      ? googleError.message
                      : 'Google sign-in failed. Please try again.'}
                  </p>
                )}
              </div>
            )}

            {!googleClientId && !passwordAuthEnabled && (
              <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">
                Student sign-in is not configured yet. Please contact your instructor.
              </p>
            )}

            {passwordAuthEnabled && (
              <>
                {googleClientId && (
                  <div className="mb-5 flex items-center gap-3 text-xs uppercase text-gray-400">
                    <div className="h-px flex-1 bg-gray-200" />
                    <span>or</span>
                    <div className="h-px flex-1 bg-gray-200" />
                  </div>
                )}

                {/* Tabs */}
                <div className="mb-6 flex rounded-lg border border-gray-200 p-1">
                  {(['login', 'register'] as Tab[]).map((t) => (
                    <button
                      key={t}
                      type="button"
                      onClick={() => {
                        setTab(t)
                        setRegisteredPid(null)
                      }}
                      className={[
                        'flex-1 rounded-md py-1.5 text-sm font-medium transition-colors',
                        tab === t
                          ? 'bg-blue-600 text-white shadow-sm'
                          : 'text-gray-500 hover:text-gray-700',
                      ].join(' ')}
                    >
                      {t === 'login' ? 'Sign In' : 'Register'}
                    </button>
                  ))}
                </div>

        {tab === 'login' && registeredPid && (
          <div className="mb-4 rounded-lg border border-green-200 bg-green-50 px-4 py-3 text-sm text-green-800">
            Account created for <strong>{registeredPid}</strong>. Sign in to continue.
          </div>
        )}

        {tab === 'login' ? (
          <form onSubmit={handleLogin} className="flex flex-col gap-4">
            <Field
              id="login-pid"
              name="pid"
              label="Student ID (TSN or PID)"
              type="text"
              value={loginFields.pid}
              onChange={handleLoginChange}
              disabled={loginMutation.isPending}
              placeholder="123456789 or A12345678"
            />
            <Field
              id="login-password"
              name="password"
              label="Password"
              type="password"
              value={loginFields.password}
              onChange={handleLoginChange}
              disabled={loginMutation.isPending}
              placeholder="••••••••"
            />

            {loginError && (
              <p className="text-sm text-red-600">
                {loginError instanceof ApiError && loginError.status === 401
                  ? 'Incorrect PID or password.'
                  : 'Something went wrong. Please try again.'}
              </p>
            )}

            <button
              type="submit"
              disabled={loginMutation.isPending || !loginFields.pid || !loginFields.password}
              className="mt-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {loginMutation.isPending ? 'Signing in…' : 'Sign in'}
            </button>
          </form>
        ) : (
          <form onSubmit={handleRegister} className="flex flex-col gap-4">
            <Field
              id="reg-pid"
              name="pid"
              label="Student ID (TSN or PID)"
              type="text"
              value={registerFields.pid}
              onChange={handleRegisterChange}
              disabled={registerMutation.isPending}
              placeholder="123456789 or A12345678"
            />
            <div className="flex gap-3">
              <Field
                id="reg-first"
                name="firstName"
                label="First Name"
                type="text"
                value={registerFields.firstName}
                onChange={handleRegisterChange}
                disabled={registerMutation.isPending}
                placeholder="John"
              />
              <Field
                id="reg-last"
                name="lastName"
                label="Last Name"
                type="text"
                value={registerFields.lastName}
                onChange={handleRegisterChange}
                disabled={registerMutation.isPending}
                placeholder="Doe"
              />
            </div>
            <Field
              id="reg-password"
              name="password"
              label="Password"
              type="password"
              value={registerFields.password}
              onChange={handleRegisterChange}
              disabled={registerMutation.isPending}
              placeholder="••••••••"
            />
            <Field
              id="reg-confirm"
              name="confirmPassword"
              label="Confirm Password"
              type="password"
              value={registerFields.confirmPassword}
              onChange={handleRegisterChange}
              disabled={registerMutation.isPending}
              placeholder="••••••••"
              error={passwordMismatch ? 'Passwords do not match.' : undefined}
            />

            {registerError && (
              <p className="text-sm text-red-600">
                {registerError instanceof ApiError && registerError.status === 409
                  ? 'An account with that PID already exists.'
                  : 'Something went wrong. Please try again.'}
              </p>
            )}

            <button
              type="submit"
              disabled={
                registerMutation.isPending ||
                !registerFields.pid ||
                !registerFields.firstName ||
                !registerFields.lastName ||
                !registerFields.password ||
                !registerFields.confirmPassword
              }
              className="mt-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {registerMutation.isPending ? 'Creating account…' : 'Create account'}
            </button>
          </form>
        )}
              </>
            )}
          </>
        )}
      </div>
    </main>
  )
}

interface FieldProps {
  id: string
  name: string
  label: string
  type: 'text' | 'email' | 'password'
  value: string
  onChange: (e: React.ChangeEvent<HTMLInputElement>) => void
  disabled: boolean
  placeholder: string
  error?: string
}

function Field({ id, name, label, type, value, onChange, disabled, placeholder, error }: FieldProps) {
  const [showPassword, setShowPassword] = useState(false)
  const isPassword = type === 'password'
  const effectiveType = isPassword && showPassword ? 'text' : type

  return (
    <div className="flex-1">
      <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor={id}>
        {label}
      </label>
      <div className="relative">
        <input
          id={id}
          name={name}
          type={effectiveType}
          value={value}
          onChange={onChange}
          disabled={disabled}
          placeholder={placeholder}
          autoComplete={isPassword ? 'current-password' : type === 'email' ? 'email' : 'off'}
          className={[
            'w-full rounded-lg border px-3 py-2 text-sm focus:outline-none focus:ring-1 disabled:opacity-50',
            isPassword ? 'pr-14' : '',
            error
              ? 'border-red-400 focus:border-red-500 focus:ring-red-500'
              : 'border-gray-300 focus:border-blue-500 focus:ring-blue-500',
          ].join(' ')}
          required
        />
        {isPassword && (
          <button
            type="button"
            onClick={() => { setShowPassword((v) => !v) }}
            className="absolute right-2.5 top-1/2 -translate-y-1/2 text-xs font-medium text-gray-500 hover:text-gray-800"
          >
            {showPassword ? 'Hide' : 'Show'}
          </button>
        )}
      </div>
      {error && <p className="mt-1 text-xs text-red-600">{error}</p>}
    </div>
  )
}
