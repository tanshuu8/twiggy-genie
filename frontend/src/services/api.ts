import type {
  Address, AddressInput, BrowserSession, CreatedToken, Credentials, HealthResponse, Profile,
  TokenMetadata,
} from '@/types/api'

const apiUrl = (import.meta.env.VITE_API_URL?.trim() || `http://${window.location.hostname}:8000`)
  .replace(/\/+$/, '')

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status?: number,
    readonly requestId?: string,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

type Options = {
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE'
  body?: object
  csrf?: string
  signal?: AbortSignal
}

const messages: Record<number, string> = {
  401: 'Sign in to continue.',
  403: 'This action could not be verified. Refresh the page and try again.',
  404: 'This item is unavailable.',
  409: 'An account with that email already exists.',
  422: 'Check the fields and try again.',
  429: 'Too many requests. Wait a moment and try again.',
  503: 'The service is temporarily unavailable.',
}

async function request<T>(path: string, options: Options = {}): Promise<T> {
  const timeout = AbortSignal.timeout(10000)
  const signal = options.signal ? AbortSignal.any([options.signal, timeout]) : timeout
  const headers = new Headers({ Accept: 'application/json' })
  if (options.body) headers.set('Content-Type', 'application/json')
  if (options.csrf) headers.set('X-CSRF-Token', options.csrf)

  let response: Response
  try {
    response = await fetch(apiUrl + path, {
      method: options.method,
      credentials: 'include',
      headers,
      body: options.body ? JSON.stringify(options.body) : undefined,
      signal,
    })
  } catch {
    options.signal?.throwIfAborted()
    throw new ApiError(timeout.aborted ? 'The request timed out.' : 'Could not reach the API.')
  }

  const requestId = response.headers.get('X-Request-ID') ?? undefined
  if (!response.ok) {
    throw new ApiError(messages[response.status] ?? 'The request could not be completed.', response.status, requestId)
  }
  if (response.status === 204) return undefined as T

  const data: unknown = await response.json().catch(() => null)
  options.signal?.throwIfAborted()
  if (timeout.aborted || data === null) {
    throw new ApiError('The API returned an incomplete response.', response.status, requestId)
  }
  return data as T
}

export const api = {
  health: async (signal: AbortSignal) => {
    const data = await request<HealthResponse>('/api/health', { signal })
    if (data.status !== 'ok') throw new ApiError('The API returned an unexpected health response.')
    return data
  },
  session: (signal: AbortSignal) => request<BrowserSession>('/api/auth/me', { signal }),
  signup: (body: Credentials & { full_name: string }) =>
    request<BrowserSession>('/api/auth/signup', { method: 'POST', body }),
  login: (body: Credentials) =>
    request<BrowserSession>('/api/auth/login', { method: 'POST', body }),
  logout: (csrf: string) => request<void>('/api/auth/logout', { method: 'POST', csrf }),
  profile: (signal: AbortSignal) => request<Profile>('/api/profile', { signal }),
  updateProfile: (body: Profile, csrf: string) =>
    request<Profile>('/api/profile', { method: 'PATCH', body, csrf }),
  addresses: (signal: AbortSignal) => request<Address[]>('/api/addresses', { signal }),
  createAddress: (body: AddressInput, csrf: string) =>
    request<Address>('/api/addresses', { method: 'POST', body, csrf }),
  updateAddress: (id: string, body: AddressInput, csrf: string) =>
    request<Address>(`/api/addresses/${encodeURIComponent(id)}`, { method: 'PATCH', body, csrf }),
  deleteAddress: (id: string, csrf: string) =>
    request<void>(`/api/addresses/${encodeURIComponent(id)}`, { method: 'DELETE', csrf }),
  tokens: (signal: AbortSignal) => request<TokenMetadata[]>('/api/mcp/tokens', { signal }),
  createToken: (label: string, csrf: string) =>
    request<CreatedToken>('/api/mcp/tokens', { method: 'POST', body: { label }, csrf }),
  revokeToken: (id: string, csrf: string) =>
    request<void>(`/api/mcp/tokens/${encodeURIComponent(id)}`, { method: 'DELETE', csrf }),
}
