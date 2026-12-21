import { useQueryClient } from '@tanstack/react-query'
import { Eye, EyeOff } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link, Navigate } from 'react-router'

import { errorMessage, setBrowserSession, useBrowserSession } from '@/features/auth/session'
import { ApiError, api } from '@/services/api'

export function AccessPage({ mode }: { mode: 'signup' | 'login' }) {
  const signup = mode === 'signup'
  const session = useBrowserSession()
  const client = useQueryClient()
  const [showPassword, setShowPassword] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  if (session.data) return <Navigate to={signup ? '/onboarding' : '/profile'} replace />

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const fields = new FormData(form)
    const credentials = {
      email: String(fields.get('email') ?? ''),
      password: String(fields.get('password') ?? ''),
    }
    setBusy(true)
    setError('')
    try {
      const next = signup
        ? await api.signup({ ...credentials, full_name: String(fields.get('fullName') ?? '') })
        : await api.login(credentials)
      await setBrowserSession(client, next)
    } catch (err) {
      setError(err instanceof ApiError && err.status === 401
        ? 'Email or password is incorrect.'
        : errorMessage(err))
    } finally {
      const password = form.elements.namedItem('password')
      if (password instanceof HTMLInputElement) password.value = ''
      setShowPassword(false)
      setBusy(false)
    }
  }

  return (
    <main className="mx-auto w-full max-w-md py-12 sm:py-20">
      <h1 className="account-title">{signup ? 'Create your account' : 'Sign in'}</h1>
      <p className="mt-3 text-muted">
        {signup ? 'Set up your food preferences and delivery addresses.' : 'Pick up where you left off.'}
      </p>
      <form className="account-card mt-7" onSubmit={submit} aria-label={signup ? 'Create account' : 'Sign in'}>
        <fieldset disabled={busy} className="grid gap-5">
          {signup && (
            <label className="account-field">
              Full name
              <input name="fullName" autoComplete="name" required maxLength={100} />
            </label>
          )}
          <label className="account-field">
            Email
            <input name="email" type="email" autoComplete="username" required maxLength={320} />
          </label>
          <div className="grid gap-2">
            <label htmlFor="account-password" className="text-sm font-medium">Password</label>
            <div className="relative">
              <input
                className="account-input w-full pr-12"
                id="account-password"
                name="password"
                type={showPassword ? 'text' : 'password'}
                autoComplete={signup ? 'new-password' : 'current-password'}
                minLength={signup ? 15 : undefined}
                maxLength={128}
                aria-describedby={signup ? 'account-password-hint' : undefined}
                required
              />
              <button
                className="absolute inset-y-0 right-0 px-3 text-muted hover:text-charcoal"
                type="button"
                onClick={() => setShowPassword(value => !value)}
                aria-label={showPassword ? 'Hide password' : 'Show password'}
              >
                {showPassword ? <EyeOff size={18} aria-hidden="true" /> : <Eye size={18} aria-hidden="true" />}
              </button>
            </div>
            {signup && <p id="account-password-hint" className="text-sm text-muted">At least 15 characters.</p>}
          </div>
          {error && <p role="alert" className="account-error">{error}</p>}
          <button type="submit" className="account-button primary w-full">
            {busy ? 'Please wait…' : signup ? 'Create account' : 'Sign in'}
          </button>
        </fieldset>
      </form>
      <p className="mt-5 text-sm text-muted">
        {signup ? 'Already have an account? ' : 'New to Twiggy Genie? '}
        <Link to={signup ? '/login' : '/signup'} className="font-semibold text-accent underline underline-offset-4">
          {signup ? 'Sign in' : 'Create an account'}
        </Link>
      </p>
    </main>
  )
}
