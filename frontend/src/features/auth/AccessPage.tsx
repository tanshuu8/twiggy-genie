import { useQueryClient } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { ArrowRight, Eye, EyeOff, LockKeyhole, Sparkles } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link, Navigate, useLocation } from 'react-router'
import { Brand, ErrorState, Loading, ThemeButton } from '@/components/ui/Shared'
import { useLoginDestination } from '@/components/layout/sessionData'
import { errorMessage, setBrowserSession, useBrowserSession } from '@/features/auth/session'
import { ApiError, api } from '@/services/api'

export function AccessPage({ mode }: { mode: 'signup' | 'login' }) {
  const signup = mode === 'signup'
  const session = useBrowserSession()
  const client = useQueryClient()
  const location = useLocation()
  const destination = useLoginDestination()
  const [visible, setVisible] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  if (session.data) return <Navigate to={signup ? '/onboarding' : destination} state={{ from: destination }} replace />

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const fields = new FormData(event.currentTarget)
    const credentials = { email: String(fields.get('email')).trim(), password: String(fields.get('password')) }
    if (signup && credentials.password !== fields.get('confirm')) {
      setError('Your passwords do not match.')
      return
    }
    setBusy(true)
    setError('')
    try {
      const next = signup
        ? await api.signup({ ...credentials, full_name: String(fields.get('fullName')).trim() })
        : await api.login(credentials)
      await setBrowserSession(client, next)
    } catch (err) {
      setError(err instanceof ApiError && err.status === 401 ? 'Email or password is incorrect.'
        : err instanceof ApiError && err.status === 409 && signup ? 'An account with this email already exists.'
        : errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return <main className="access-layout">
    <section className="access-photo">
      <img src="/food/indian-table.webp" alt="" fetchPriority="high" />
      <div className="access-photo-inner">
        <Brand />
        <div className="access-editorial">
          <span className="access-chip"><Sparkles size={15} /> Your AI food companion</span>
          <h1>What are you<br />craving today?</h1>
          <p>Discover food you'll love, just by asking.</p>
        </div>
      </div>
    </section>
    <section className="access-form-area" aria-label={signup ? 'Create an account' : 'Sign in'}>
      <div className="access-theme"><ThemeButton /></div>
      {session.isPending ? <Loading label="Restoring your session…" /> : session.isError
        ? <ErrorState message={errorMessage(session.error)} retry={() => void session.refetch()} />
        : <motion.div key={mode} className="access-card glass" initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ type: 'spring', stiffness: 190, damping: 24 }}>
          <span className="access-lock"><LockKeyhole size={21} strokeWidth={1.7} /></span>
          <h2>{signup ? 'Create your account' : 'Welcome back'}</h2>
          <p className="muted access-intro">{signup ? 'Set up your tastes and find your next favourite meal.' : 'Sign in to pick up where you left off.'}</p>
          <form onSubmit={submit} aria-label={signup ? 'Create account' : 'Sign in'}>
            <fieldset className="form-grid" disabled={busy}>
              {signup && <label className="account-field">Full name<input name="fullName" autoComplete="name" maxLength={100} required placeholder="Your name" /></label>}
              <label className="account-field">Email address<input name="email" type="email" autoComplete="username" maxLength={320} required placeholder="you@example.com" /></label>
              <div className="account-field"><label htmlFor="access-password">Password</label>
                <div className="password-field"><input className="account-input" name="password" id="access-password" type={visible ? 'text' : 'password'} autoComplete={signup ? 'new-password' : 'current-password'} minLength={signup ? 15 : undefined} maxLength={128} required placeholder={signup ? 'At least 15 characters' : 'Enter your password'} />
                  <button type="button" className="icon-button" onClick={() => setVisible(!visible)} aria-label={visible ? 'Hide password' : 'Show password'}>{visible ? <EyeOff size={17} /> : <Eye size={17} />}</button>
                </div>
              </div>
              {signup && <label className="account-field">Confirm password<input name="confirm" minLength={15} maxLength={128} type={visible ? 'text' : 'password'} autoComplete="new-password" required placeholder="Repeat your password" /></label>}
              {error && <ErrorState message={error} />}
              <button type="submit" className="account-button primary access-submit">{busy ? 'Please wait…' : signup ? 'Create account' : 'Sign in'}<ArrowRight size={17} /></button>
            </fieldset>
          </form>
          <p className="access-switch">{signup ? 'Already have an account? ' : 'New to Twiggy Genie? '}<Link to={signup ? '/login' : '/signup'} state={location.state}>{signup ? 'Sign in' : 'Create an account'}</Link></p>
        </motion.div>}
    </section>
  </main>
}
