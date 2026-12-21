import { useQueryClient } from '@tanstack/react-query'
import { LogOut } from 'lucide-react'
import { useState } from 'react'
import { Navigate, NavLink, Outlet, useNavigate } from 'react-router'

import { errorMessage, setBrowserSession, useBrowserSession } from '@/features/auth/session'
import { ApiError, api } from '@/services/api'

const tabs = [
  { to: '/profile', label: 'Profile' },
  { to: '/addresses', label: 'Delivery addresses' },
  { to: '/mcp-tokens', label: 'MCP tokens' },
]

export function AccountLayout() {
  const session = useBrowserSession()
  const client = useQueryClient()
  const navigate = useNavigate()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  if (session.isPending) return <main className="py-12" role="status">Restoring your session…</main>
  if (session.data === null) return <Navigate to="/login" replace />
  if (!session.data) {
    return (
      <main className="py-12">
        <p role="alert" className="account-error">{errorMessage(session.error)}</p>
        <button type="button" className="account-button secondary mt-4" onClick={() => void session.refetch()}>
          Try again
        </button>
      </main>
    )
  }

  const current = session.data
  async function logout() {
    setBusy(true)
    setError('')
    try {
      await api.logout(current.csrf_token)
      await setBrowserSession(client, null)
      navigate('/login', { replace: true })
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        await setBrowserSession(client, null)
        navigate('/login', { replace: true })
      } else {
        setError(errorMessage(err))
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="grid items-start gap-8 py-8 lg:grid-cols-[12rem_minmax(0,1fr)] lg:py-12">
      <aside className="flex flex-col gap-4">
        <nav aria-label="Account settings" className="flex flex-wrap gap-2 lg:flex-col">
          {tabs.map(tab => (
            <NavLink
              to={tab.to}
              key={tab.to}
              className={({ isActive }) => `rounded-xl px-4 py-2.5 text-sm font-semibold ${
                isActive ? 'bg-orange-100 text-accent' : 'text-muted hover:bg-white hover:text-charcoal'
              }`}
            >
              {tab.label}
            </NavLink>
          ))}
        </nav>
        <button type="button" className="account-button secondary self-start" disabled={busy} onClick={() => void logout()}>
          <LogOut size={16} aria-hidden="true" />
          {busy ? 'Signing out…' : 'Sign out'}
        </button>
        {error && <p className="account-error" role="alert">{error}</p>}
      </aside>
      <Outlet key={current.user.id} context={current} />
    </main>
  )
}
