import { useQuery, type QueryClient } from '@tanstack/react-query'
import { useOutletContext } from 'react-router'

import { ApiError, api } from '@/services/api'
import type { BrowserSession } from '@/types/api'

export const sessionKey = ['browser-session'] as const

export function useBrowserSession() {
  return useQuery({
    queryKey: sessionKey,
    queryFn: async ({ signal }) => {
      try {
        return await api.session(signal)
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) return null
        throw error
      }
    },
    staleTime: 10000,
  })
}

export async function setBrowserSession(client: QueryClient, session: BrowserSession | null) {
  await client.cancelQueries()
  client.getMutationCache().clear()
  client.removeQueries({ predicate: ({ queryKey }) => queryKey[0] !== sessionKey[0] })
  client.setQueryData(sessionKey, session)
}

export function useAccountSession() {
  return useOutletContext<BrowserSession>()
}

export function errorMessage(error: unknown) {
  return error instanceof ApiError ? error.message : 'Something went wrong. Try again.'
}
