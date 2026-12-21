import { Link } from 'react-router'

export function NotFoundPage() {
  return (
    <main className="grow py-20">
      <h1 className="mb-5 text-4xl font-semibold tracking-tight">Page unavailable</h1>
      <Link to="/" className="font-medium text-accent underline underline-offset-4">
        Back to Twiggy Genie
      </Link>
    </main>
  )
}
