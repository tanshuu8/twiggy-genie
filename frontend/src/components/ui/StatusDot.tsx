import { cn } from '@/lib/utils'

export function StatusDot({ state }: { state: 'pending' | 'online' | 'offline' }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        'size-2.5 shrink-0 rounded-full',
        state === 'pending' && 'bg-amber-500',
        state === 'online' && 'bg-emerald-600',
        state === 'offline' && 'bg-red-600',
      )}
    />
  )
}
