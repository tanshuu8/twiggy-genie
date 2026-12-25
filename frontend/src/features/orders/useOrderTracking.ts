import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useAccountSession } from '@/features/auth/session'
import { titleCase } from '@/lib/presentation'
import { useUI } from '@/lib/ui'
import { api, apiUrl } from '@/services/api'
import type { OrderStatus, Tracking } from '@/types/commerce'

export const terminal = (status?: OrderStatus) => status === 'DELIVERED' || status === 'CANCELLED'
const newest = (snapshot?: Tracking) => snapshot?.events.at(-1)?.id ?? 0

export function useOrderTracking(orderId: string, initialStatus?: OrderStatus, enabled = true) {
  const { user } = useAccountSession()
  const client = useQueryClient()
  const [subscription, setSubscription] = useState<{ orderId: string; open: boolean; snapshot?: Tracking }>()
  const received = subscription?.orderId === orderId ? subscription : undefined
  const tracking = useQuery({
    queryKey: ['tracking', user.id, orderId], queryFn: ({ signal }) => api.track(orderId, signal),
    enabled: enabled && Boolean(orderId),
    refetchInterval: query => received?.open || terminal(received?.snapshot?.status ?? query.state.data?.status) ? false : 7000,
  })
  const data = received?.snapshot && newest(received.snapshot) >= newest(tracking.data) ? received.snapshot : tracking.data
  const initialTerminal = terminal(initialStatus)

  useEffect(() => {
    if (!enabled || !orderId || initialTerminal || typeof EventSource !== 'function') return
    const source = new EventSource(apiUrl + '/api/orders/' + encodeURIComponent(orderId) + '/events', { withCredentials: true })
    let currentId = 0
    let currentStatus: OrderStatus | undefined
    const receive = (event: MessageEvent<string>) => {
      let snapshot: Tracking
      try { snapshot = JSON.parse(event.data) as Tracking } catch { return }
      if (snapshot.order_id !== orderId || !Array.isArray(snapshot.events)) return
      const last = newest(snapshot)
      if (currentStatus && last <= currentId) {
        setSubscription(previous => previous?.orderId === orderId ? { ...previous, open: !terminal(currentStatus) } : previous)
        return
      }
      const active = !terminal(snapshot.status)
      setSubscription({ orderId, open: active, snapshot })
      const key = ['tracking', user.id, orderId]
      const previous = client.getQueryData<Tracking>(key)
      if (last >= newest(previous)) {
        const previousStatus = previous?.status ?? currentStatus
        if (previousStatus && previousStatus !== snapshot.status) {
          useUI.getState().notify('Order ' + titleCase(snapshot.status).toLowerCase())
          void client.invalidateQueries({ queryKey: ['orders', user.id] })
        }
        client.setQueryData(key, snapshot)
      }
      currentId = last
      currentStatus = snapshot.status
      if (!active) source.close()
    }
    source.addEventListener('tracking', receive)
    source.onerror = () => {
      setSubscription(previous => ({ orderId, open: false, snapshot: previous?.orderId === orderId ? previous.snapshot : undefined }))
      void client.invalidateQueries({ queryKey: ['tracking', user.id, orderId] })
    }
    return () => source.close()
  }, [client, enabled, initialTerminal, orderId, user.id])

  return { ...tracking, data, live: received?.open ?? false }
}
