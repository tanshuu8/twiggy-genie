import type {
  Address, AddressInput, BrowserSession, CreatedToken, Credentials, HealthResponse, Profile,
  TokenMetadata,
} from '@/types/api'
import type { ChatInput, Conversation, ConversationDetail } from '@/features/chat/protocol'
import type { Cart, CatalogueFilters, Dish, Order, Page, PrivatePreview, RecommendationPage, Restaurant, RestaurantSwitch, Tracking } from '@/types/commerce'

const configuredUrl = new URL(import.meta.env.VITE_API_URL?.trim() || `http://${window.location.hostname}:8000`, window.location.origin)
const loopback = new Set(['127.0.0.1', 'localhost', '[::1]'])
if (loopback.has(configuredUrl.hostname) && loopback.has(window.location.hostname)) {
  // Keep same-site cookies working when local users choose either loopback alias.
  configuredUrl.hostname = window.location.hostname
}
export const apiUrl = configuredUrl.toString().replace(/\/+$/, '')

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status?: number,
    readonly requestId?: string,
    readonly code?: string,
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
  409: 'This action conflicts with a recent change. Refresh and review it again.',
  422: 'Check the fields and try again.',
  429: 'Too many requests. Wait a moment and try again.',
  503: 'The service is temporarily unavailable.',
}

export async function responseError(response: Response) {
  const body: { error?: { code?: string; message?: string } } | null = await response.json().catch(() => null)
  return new ApiError(
    body?.error?.message || messages[response.status] || 'The request could not be completed.',
    response.status, response.headers.get('X-Request-ID') ?? undefined, body?.error?.code,
  )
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
    throw await responseError(response)
  }
  if (response.status === 204) return undefined as T

  const data: unknown = await response.json().catch(() => null)
  options.signal?.throwIfAborted()
  if (timeout.aborted || data === null) {
    throw new ApiError('The API returned an incomplete response.', response.status, requestId)
  }
  return data as T
}

function query(path: string, filters: CatalogueFilters) {
  const params = new URLSearchParams()
  Object.entries(filters).forEach(([key, value]) => {
    if (value !== undefined && value !== '') params.set(key, String(value))
  })
  const suffix = params.toString()
  return suffix ? path + '?' + suffix : path
}

const id = encodeURIComponent
const destination = (address?: string) => address ? { address_id: address } : {}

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
  restaurants: (filters: CatalogueFilters, signal: AbortSignal) =>
    request<Page<Restaurant>>(query('/api/restaurants', filters), { signal }),
  restaurant: (key: string, filters: CatalogueFilters, signal: AbortSignal) =>
    request<Restaurant>(query('/api/restaurants/' + id(key), filters), { signal }),
  menu: (key: string, filters: CatalogueFilters, signal: AbortSignal) =>
    request<Page<Dish>>(query('/api/restaurants/' + id(key) + '/menu', filters), { signal }),
  search: (filters: CatalogueFilters, signal: AbortSignal) =>
    request<Page<Dish>>(query('/api/search', filters), { signal }),
  dishes: (filters: CatalogueFilters, signal: AbortSignal) =>
    request<Page<Dish>>(query('/api/dishes', filters), { signal }),
  suggestions: (filters: CatalogueFilters, signal: AbortSignal) =>
    request<Page<Dish>>(query('/api/search/suggestions', filters), { signal }),
  recommendations: (filters: CatalogueFilters, signal: AbortSignal, cart = false) =>
    request<RecommendationPage>(query(cart ? '/api/recommendations/cart' : '/api/recommendations', filters), { signal }),
  usual: (filters: CatalogueFilters, signal: AbortSignal) =>
    request<{ most_recent_order_id: string | null; most_recent_order_reorderable: boolean }>(
      query('/api/recommendations/usual', filters), { signal },
    ),
  cart: (address: string | undefined, signal: AbortSignal) =>
    request<Cart>(query('/api/cart', destination(address)), { signal }),
  addItem: (dish_id: string, address: string | undefined, csrf: string) =>
    request<Cart>('/api/cart/items', { method: 'POST', csrf, body: { dish_id, ...destination(address) } }),
  switchRestaurant: ({ dish_id, cart_id, cart_version, quantity, constraints }: RestaurantSwitch, address: string | undefined, csrf: string) =>
    request<Cart>('/api/cart/switch-restaurant', {
      method: 'POST', csrf, body: { dish_id, cart_id, cart_version, quantity, constraints, ...destination(address) },
    }),
  quantity: (key: string, quantity: number, address: string | undefined, csrf: string) =>
    request<Cart>('/api/cart/items/' + id(key), { method: 'PATCH', csrf, body: { quantity, ...destination(address) } }),
  removeItem: (key: string, csrf: string) =>
    request<Cart>('/api/cart/items/' + id(key), { method: 'DELETE', csrf }),
  clearCart: (csrf: string) => request<Cart>('/api/cart', { method: 'DELETE', csrf }),
  preview: (address: string | undefined, csrf: string, signal: AbortSignal) =>
    request<PrivatePreview>('/api/orders/preview', { method: 'POST', csrf, body: destination(address), signal }),
  confirm: (confirmation_id: string, expected_total_paise: number, csrf: string) =>
    request<{ warning_id: string; expires_at: string; message: string }>('/api/orders/confirm', {
      method: 'POST', csrf, body: { confirmation_id, expected_total_paise },
    }),
  highValue: (confirmation_id: string, expected_total_paise: number, warning_id: string, csrf: string) =>
    request<{ approval_id: string }>('/api/orders/confirm-high-value', {
      method: 'POST', csrf, body: { confirmation_id, expected_total_paise, warning_id },
    }),
  placeOrder: (confirmation_id: string, approval_id: string | undefined, csrf: string) =>
    request<Order>('/api/orders', { method: 'POST', csrf, body: { confirmation_id, approval_id } }),
  orders: (page: number, signal: AbortSignal) =>
    request<Page<Order>>(query('/api/orders', { page, page_size: 24 }), { signal }),
  order: (key: string, signal: AbortSignal) =>
    request<Order>('/api/orders/' + id(key), { signal }),
  track: (key: string, signal: AbortSignal) =>
    request<Tracking>('/api/orders/' + id(key) + '/track', { signal }),
  cancel: (key: string, csrf: string) =>
    request<Order>('/api/orders/' + id(key) + '/cancel', { method: 'POST', csrf }),
  conversations: (signal: AbortSignal) => request<Conversation[]>('/api/chat/conversations', { signal }),
  conversation: (key: string, signal: AbortSignal) =>
    request<ConversationDetail>('/api/chat/conversations/' + id(key), { signal }),
  createConversation: (title: string, csrf: string) =>
    request<Conversation>('/api/chat/conversations', { method: 'POST', body: { title }, csrf }),
  deleteConversation: (key: string, csrf: string) =>
    request<void>('/api/chat/conversations/' + id(key), { method: 'DELETE', csrf }),
  stream: async (body: ChatInput, csrf: string, signal: AbortSignal) => {
    const response = await fetch(apiUrl + '/api/chat/stream', {
      method: 'POST', credentials: 'include', signal, body: JSON.stringify(body),
      headers: { Accept: 'text/event-stream', 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
    })
    if (!response.ok) throw await responseError(response)
    if (!response.body || !response.headers.get('Content-Type')?.startsWith('text/event-stream')) {
      throw new ApiError('The conversation stream is unavailable.')
    }
    return response.body
  },
}
