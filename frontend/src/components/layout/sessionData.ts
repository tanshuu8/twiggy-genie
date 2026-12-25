import { useQuery, type QueryClient } from '@tanstack/react-query'
import { useLocation } from 'react-router'
import { api } from '@/services/api'
import { useAccountSession } from '@/features/auth/session'

const foodQueries = new Set([
  'cart', 'cart-recommendations', 'recommendations', 'restaurants', 'restaurant', 'menu',
  'dishes', 'suggestions', 'usual-order',
])

export function refreshFoodQueries(client: QueryClient, owner: string) {
  return client.invalidateQueries({
    predicate: ({ queryKey }) => queryKey[1] === owner && foodQueries.has(String(queryKey[0])),
  })
}

export function useProfileData(userId: string | undefined) {
  return useQuery({
    queryKey: ['profile', userId],
    queryFn: ({ signal }) => api.profile(signal),
    enabled: Boolean(userId),
    staleTime: 30_000,
  })
}

export function useAddressesData(userId: string | undefined) {
  return useQuery({
    queryKey: ['addresses', userId],
    queryFn: ({ signal }) => api.addresses(signal),
    enabled: Boolean(userId),
    staleTime: 30_000,
  })
}

export function useDelivery() {
  const identity = useAccountSession()
  const addresses = useAddressesData(identity.user.id)
  return addresses.data?.find(address => address.is_default) ?? addresses.data?.[0]
}

export function safeDestination(next: unknown) {
  return typeof next === 'string' && /^\/(?:chat|restaurants|explore|orders|profile|addresses|settings)(?:[/?#]|$)/.test(next)
    ? next : '/chat'
}

export function useLoginDestination() {
  const { state } = useLocation()
  return safeDestination((state as { from?: unknown } | null)?.from)
}
