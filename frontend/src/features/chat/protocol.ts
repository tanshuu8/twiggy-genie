import type { Cart, Dish, Order, Preview, Recommendation, Restaurant, RestaurantSwitch, Tracking } from '@/types/commerce'

export interface Conversation {
  id: string
  title: string
  created_at: string
  updated_at: string
}

export interface ChatInput {
  conversation_id: string
  client_message_id: string
  message: string
  input_mode: 'text' | 'voice'
  address_id?: string
}

export interface Trace {
  name: string
  summary?: string
  status?: 'ok' | 'error'
  duration_ms?: number
  count?: number | null
  code?: string
}

interface EventData {
  message_start: { conversation_id: string; client_message_id: string }
  tool_start: Trace
  tool_result: Trace
  text_delta: { text: string }
  recommendations: {
    dishes?: Dish[]
    restaurants?: Restaurant[]
    recommendations?: Recommendation[]
    usual?: { completed_orders: number; suggestions: Recommendation[] }
  }
  cart_updated: { cart: Cart }
  cart_switch_required: RestaurantSwitch
  order_preview: { preview: Preview }
  confirmation_required: { stage: 'checkout' | 'high_value'; question: string }
  clarification_required: { question: string }
  order_placed: { order: Order }
  order_status: { order?: Order | (Tracking & { order: Order }); orders?: Order[] }
  error: { code: string; message?: string; recoverable?: boolean }
  message_end: { status: 'complete' | 'paused' | 'interrupted' }
}

export type ChatEvent = { [K in keyof EventData]: { event: K; data: EventData[K] } }[keyof EventData]
export interface ChatTurn {
  id: string
  message: string
  input_mode: 'text' | 'voice'
  status: string
  events: ChatEvent[]
  created_at: string
}

export interface ConversationDetail extends Conversation {
  turns: ChatTurn[]
}
