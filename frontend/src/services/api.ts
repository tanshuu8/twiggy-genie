import type { HealthResponse } from '@/types/api'

const apiUrl = (import.meta.env.VITE_API_URL?.trim() || 'http://localhost:8000').replace(/\/+$/, '')

class ApiError extends Error {
  constructor(
    message: string,
    readonly status?: number,
    readonly requestId?: string,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

function isHealthResponse(data: unknown): data is HealthResponse {
  return typeof data === 'object' && data !== null && 'status' in data && data.status === 'ok'
}

async function request<T>(
  path: string,
  valid: (data: unknown) => data is T,
  signal: AbortSignal,
): Promise<T> {
  const timeout = AbortSignal.timeout(5000)
  let response: Response
  try {
    response = await fetch(apiUrl + path, {
      headers: { Accept: 'application/json' },
      signal: AbortSignal.any([signal, timeout]),
    })
  } catch {
    signal.throwIfAborted()
    throw new ApiError(timeout.aborted ? 'The API check timed out.' : 'Could not reach the API.')
  }

  const requestId = response.headers.get('X-Request-ID') ?? undefined
  if (!response.ok) {
    throw new ApiError(`The API returned HTTP ${response.status}.`, response.status, requestId)
  }

  const data: unknown = await response.json().catch(() => null)
  signal.throwIfAborted()
  if (timeout.aborted) {
    throw new ApiError('The API check timed out.', response.status, requestId)
  }
  if (!valid(data)) {
    throw new ApiError('The API returned an unexpected response.', response.status, requestId)
  }
  return data
}

export const api = {
  health: (signal: AbortSignal) => request('/api/health', isHealthResponse, signal),
}
