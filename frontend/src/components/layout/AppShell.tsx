import { Utensils } from 'lucide-react'
import { Link, Outlet } from 'react-router'

import { useBrowserSession } from '@/features/auth/session'

export function AppShell() {
  const { data: session } = useBrowserSession()
  return (
    <div className="mx-auto flex min-h-dvh max-w-5xl flex-col px-6 sm:px-12">
      <header className="flex items-center justify-between gap-4 border-b border-border py-6 sm:py-8">
        <Link to="/" className="inline-flex items-center gap-3 font-semibold tracking-tight">
          <span className="grid size-9 place-items-center rounded-xl bg-primary text-charcoal">
            <Utensils size={18} aria-hidden="true" />
          </span>
          Twiggy Genie
        </Link>
        <nav aria-label="Primary navigation" className="flex items-center gap-3 sm:gap-5">
          {session ? (
            <Link className="text-sm font-semibold hover:text-accent" to="/profile">Your account</Link>
          ) : (
            <>
              <Link className="text-sm font-semibold hover:text-accent" to="/login">Sign in</Link>
              <Link className="account-button primary" to="/signup">Sign up</Link>
            </>
          )}
        </nav>
      </header>
      <Outlet />
    </div>
  )
}
