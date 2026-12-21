import { Utensils } from 'lucide-react'
import { Link, Outlet } from 'react-router'

export function AppShell() {
  return (
    <div className="mx-auto flex min-h-dvh max-w-5xl flex-col px-6 sm:px-12">
      <header className="border-b border-border py-6 sm:py-8">
        <Link to="/" className="inline-flex items-center gap-3 font-semibold tracking-tight">
          <span className="grid size-9 place-items-center rounded-xl bg-primary text-charcoal">
            <Utensils size={18} aria-hidden="true" />
          </span>
          Twiggy Genie
        </Link>
      </header>
      <Outlet />
    </div>
  )
}
