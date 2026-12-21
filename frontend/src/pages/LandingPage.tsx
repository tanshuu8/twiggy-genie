import { useQuery } from '@tanstack/react-query'
import { MessageSquare, Mic, RefreshCw } from 'lucide-react'
import { motion, useReducedMotion } from 'framer-motion'

import { StatusDot } from '@/components/ui/StatusDot'
import { api } from '@/services/api'

export function LandingPage() {
  const reduceMotion = useReducedMotion()
  const health = useQuery({ queryKey: ['api-health'], queryFn: ({ signal }) => api.health(signal) })
  const state = health.isFetching ? 'pending' : health.isSuccess ? 'online' : 'offline'

  return (
    <motion.main
      className="grow py-16 sm:py-24"
      initial={reduceMotion ? false : { opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ duration: reduceMotion ? 0 : 0.25 }}
    >
      <section className="max-w-2xl" aria-labelledby="page-title">
        <p className="mb-5 flex items-center gap-2 text-sm font-semibold text-muted">
          <span className="h-px w-6 bg-primary" />
          Phase 1B · Development preview
        </p>
        <h1 id="page-title" className="text-5xl font-semibold tracking-[-0.07em] sm:text-7xl">
          Twiggy Genie<span className="text-primary">.</span>
        </h1>
        <p className="mt-5 text-lg leading-relaxed text-muted">
          A food-ordering assistant in development for India AI Open.
        </p>
      </section>

      <section className="mt-12 max-w-2xl rounded-2xl border border-border bg-white p-5 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <h2 className="font-semibold">Backend connectivity</h2>
          <button
            type="button"
            onClick={() => void health.refetch()}
            disabled={health.isFetching}
            className="inline-flex items-center gap-2 rounded-lg border border-border px-3 py-2 text-sm font-medium hover:bg-background disabled:opacity-60"
          >
            <RefreshCw size={15} aria-hidden="true" />
            Check again
          </button>
        </div>
        <div role="status" className="mt-3 flex items-center gap-2.5 text-sm text-muted">
          <StatusDot state={state} />
          {state === 'pending' && 'Checking the API…'}
          {state === 'online' && 'Backend reachable'}
          {state === 'offline' && (health.error?.message ?? 'Backend unavailable')}
        </div>
      </section>

      <section className="mt-8 max-w-2xl" aria-labelledby="planned">
        <h2 id="planned" className="mb-3 text-sm font-semibold text-muted">Planned features</h2>
        <ul className="grid gap-3 sm:grid-cols-2">
          <li className="flex items-center gap-3 rounded-xl border border-border p-4 font-medium">
            <MessageSquare size={18} aria-hidden="true" className="text-accent" />
            Text ordering
          </li>
          <li className="flex items-center gap-3 rounded-xl border border-border p-4 font-medium">
            <Mic size={18} aria-hidden="true" className="text-accent" />
            Voice ordering
          </li>
        </ul>
      </section>
    </motion.main>
  )
}
