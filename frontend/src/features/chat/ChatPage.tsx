import { useQuery, useQueryClient } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { ArrowDown, ArrowRight, ArrowUp, Check, ChevronDown, Clock3, CookingPot, Flame, Heart, LoaderCircle, Mic, Pause, Play, Sparkles, Square, TriangleAlert, Utensils, Volume2, VolumeX } from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import Markdown from 'react-markdown'
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router'
import { Brand, EmptyState, ErrorState, Loading, Modal } from '@/components/ui/Shared'
import { useDelivery, useProfileData } from '@/components/layout/sessionData'
import { errorMessage, useAccountSession } from '@/features/auth/session'
import { CartSwitchDialog } from '@/features/cart/CartSwitchDialog'
import { OrderSuccess, Prices, QuoteDetails } from '@/features/cart/CartUI'
import { useCart } from '@/features/cart/useCart'
import { DishCard } from '@/features/catalog/FoodCards'
import type { ChatEvent, ChatInput, ChatTurn, Trace } from '@/features/chat/protocol'
import { readSse } from '@/features/chat/sse'
import { VoicePanel } from '@/features/chat/VoicePanel'
import { useVoice } from '@/features/chat/useVoice'
import { terminal, useOrderTracking } from '@/features/orders/useOrderTracking'
import { money, titleCase } from '@/lib/presentation'
import { api } from '@/services/api'
import type { Order, Preview, RestaurantSwitch } from '@/types/commerce'

const prompts = [
  { title: 'A little heat', text: 'Find something spicy under ₹300', icon: Flame, style: 'chilli' },
  { title: 'Crispy dosa', text: 'Find me a dosa', icon: CookingPot, style: 'dosa' },
  { title: 'Light and healthy', text: 'Recommend something light and healthy', icon: Heart, style: 'healthy' },
  { title: 'In a hurry', text: 'Find food that delivers within 30 minutes', icon: Clock3, style: 'quick' },
  { title: 'Surprise me', text: 'Surprise me', icon: Sparkles, style: 'surprise' },
  { title: 'My usual order', text: 'What is my usual order?', icon: Utensils, style: 'usual' },
]

const errors: Record<string, string> = {
  model_unavailable: 'Genie’s language model is unavailable. You can still use direct requests and browse menus.',
  model_rate_limited: 'Genie’s language model is at its rate limit. You can still use direct requests and browse menus.',
  turn_timeout: 'The turn timed out. Check your cart and orders before starting another request.',
  tool_unavailable: 'A food service did not respond. You can try again.',
  chat_unavailable: 'The conversation service could not complete this turn.',
  different_restaurant: 'Your cart already has food from another restaurant.',
}

interface LiveTurn {
  input: ChatInput
  events: Record<number, ChatEvent>
  state: 'streaming' | 'done' | 'disconnected' | 'stopped'
  error?: string
}

function TracePanel({ events }: { events: ChatEvent[] }) {
  const entries: Trace[] = []
  for (const event of events) {
    if (event.event === 'tool_start') entries.push(event.data)
    if (event.event === 'tool_result') {
      const position = entries.findLastIndex(item => item.name === event.data.name && !item.status)
      if (position >= 0) entries[position] = { ...entries[position], ...event.data }
    }
  }
  if (!entries.length) return null
  const running = entries.some(entry => !entry.status) && !events.some(event => event.event === 'message_end')
  return <details className="trace">
    <summary>{running ? <LoaderCircle size={15} className="spin" /> : <Check size={15} />}
      {running ? entries.findLast(entry => !entry.status)?.summary ?? 'Working…' : entries.length + (entries.length === 1 ? ' tool step' : ' tool steps')}
      <ChevronDown size={15} /></summary>
    <ol>{entries.map((entry, index) => <li key={index}>
      {entry.status === 'ok' ? <Check size={15} /> : entry.status === 'error' ? <TriangleAlert size={15} /> : <LoaderCircle size={15} />}
      <div><strong>{entry.summary || titleCase(entry.name)}</strong><small>
        {entry.name} · {entry.status === 'ok' ? 'Complete' : entry.status === 'error' ? 'Failed' : running ? 'Running' : 'Interrupted'}
        {entry.duration_ms !== undefined && ' · ' + entry.duration_ms + ' ms'}
        {entry.count != null && ' · ' + entry.count + ' results'}
        {entry.code && ' · ' + titleCase(entry.code)}
      </small></div>
    </li>)}</ol>
  </details>
}

function spokenResponse(events: ChatEvent[], preview?: Preview) {
  const pending = events.findLast(event => event.event === 'confirmation_required')
  const quote = events.findLast(event => event.event === 'order_preview')?.data.preview ?? preview
  if (pending && quote) {
    const items = quote.items.map(item => item.quantity + ' ' + item.name).join(', ')
    const question = pending.data.stage === 'high_value'
      ? 'Please approve this high-value order again.' : 'Would you like me to place the order?'
    return `Your order includes ${items}. Your total is ${money(quote.pricing.total_paise)}. ${question}`
  }
  const placed = events.findLast(event => event.event === 'order_placed')?.data.order
  if (placed) return 'Your order is placed. Your total is ' + money(placed.pricing.total_paise) + '.'
  const status = events.findLast(event => event.event === 'order_status')?.data
  const order = status?.order ?? (status?.orders?.length === 1 ? status.orders[0] : undefined)
  if (order) return 'Your order status is ' + titleCase(order.status).toLowerCase() + '.'
  return events.flatMap(event => event.event === 'text_delta' ? [event.data.text] : []).join('')
}

function LiveChatOrder({ order, watch }: { order: Order; watch: boolean }) {
  const tracking = useOrderTracking(order.id, order.status, watch && !terminal(order.status))
  return <Link to={'/orders/' + order.id}>
    {order.restaurant.name} · {titleCase(tracking.data?.status ?? order.status)}<ArrowRight size={15} />
  </Link>
}

function ChatTurnView({ turn, streaming, read, canRead, watchOrder }: {
  turn: ChatTurn; streaming: boolean; read: (text: string) => void; canRead: boolean; watchOrder: boolean
}) {
  const text = turn.events.flatMap(event => event.event === 'text_delta' ? [event.data.text] : []).join('')
  return <motion.article className="chat-turn" initial={{ opacity: .5, y: 4 }} animate={{ opacity: 1, y: 0 }}>
    <div className="user-message">{turn.message}</div>
    <div className="assistant-message">
      <span className="assistant-avatar"><Sparkles size={17} /></span>
      <div className="assistant-body">
        <TracePanel events={turn.events} />
        {text && <div className="markdown"><Markdown skipHtml components={{ a: ({ children }) => <span>{children}</span>, img: () => null }}>{text}</Markdown></div>}
        {text && !streaming && canRead && <button className="icon-button read-aloud" type="button" aria-label="Read aloud"
          onClick={() => read(spokenResponse(turn.events))}><Volume2 size={16} /></button>}
        {streaming && !text && <span className="typing" role="status" aria-label="Genie is working"><i /><i /><i /></span>}
        {turn.events.map((event, index) => {
          if (event.event === 'recommendations') {
            const list = event.data.recommendations ?? event.data.usual?.suggestions
            const names = new Map(event.data.restaurants?.map(restaurant => [restaurant.id, restaurant.name]))
            const cuisine = new Map(event.data.restaurants?.map(restaurant => [restaurant.id, restaurant.cuisine]))
            const dishes = list?.length ? list.map(item => item.dish) : event.data.dishes ?? []
            if (!dishes.length) return null
            return <div className="food-grid chat-food-grid" key={index}>{dishes.map((dish, position) => <DishCard key={dish.id} dish={dish}
              cuisine={list?.[position]?.cuisine ?? cuisine.get(dish.restaurant_id)}
              restaurant={list?.[position]?.restaurant_name ?? names.get(dish.restaurant_id)} />)}</div>
          }
          if (event.event === 'error') return <ErrorState key={index} message={event.data.message ?? errors[event.data.code] ?? titleCase(event.data.code)} />
          if (event.event === 'cart_updated' && event.data.cart.items.length) return <div className="inline-cart" key={index}>
            <strong>{event.data.cart.restaurant?.name ?? 'Your cart'}</strong><Prices pricing={event.data.cart.pricing} /></div>
          if (event.event === 'order_placed') return <div key={index}>
            <OrderSuccess order={event.data.order} />
            <div className="order-links"><LiveChatOrder order={event.data.order} watch={watchOrder} /></div>
          </div>
          if (event.event === 'order_status') {
            const item = event.data.order
            const orders = event.data.orders ?? (item && ('order' in item ? [item.order] : 'id' in item ? [item as Order] : [])) ?? []
            return <div className="order-links" key={index}>{orders.map((order, position) =>
              <LiveChatOrder key={order.id} order={order} watch={watchOrder && position < 4} />)}</div>
          }
          return null
        })}
      </div>
    </div>
  </motion.article>
}

function Welcome({ send }: { send: (value: string) => void }) {
  const { user } = useAccountSession()
  const address = useDelivery()
  const profile = useProfileData(user.id)
  const recommendations = useQuery({
    queryKey: ['recommendations', user.id, address?.id],
    queryFn: ({ signal }) => api.recommendations({ address_id: address?.id, page_size: 3 }, signal),
    staleTime: 30_000,
  })
  const hour = Number(new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Kolkata', hour: 'numeric', hourCycle: 'h23' }).format(new Date()))
  const period = recommendations.data?.period
  const suitable = recommendations.data?.items.filter(item => period && item.reasons.includes('Suitable for ' + period.replaceAll('_', ' '))) ?? []
  const picks = suitable.length ? suitable : recommendations.data?.items
  const meal = period === 'late_night' ? 'Late-night food' : period ? titleCase(period) : ''
  const greeting = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening'
  const firstName = (profile.data?.full_name || user.full_name).trim().split(/\s+/)[0]
  return <div className="welcome">
    <div className="welcome-hero">
      <img src="/food/indian-table.webp" alt="" fetchPriority="high" />
      <div><span className="welcome-greeting"><Sparkles size={17} />{greeting}, {firstName}.</span>
        <h1>What are you<br />craving today?</h1>
        <p>Tell Genie what sounds good.</p></div>
    </div>
    <div className="prompt-grid">{prompts.map(({ title, text, icon: Icon, style }) =>
      <button key={title} className="prompt-card" onClick={() => send(text)}><span className={'prompt-icon ' + style}><Icon size={18} /></span><strong>{title}</strong><ArrowRight size={15} className="prompt-arrow" /></button>)}</div>
    {picks?.length ? <section className="welcome-recommendations"><h2>{suitable.length ? meal + ' ideas' : 'Recommended for you'}</h2><div className="food-grid chat-food-grid">{picks.map(item => <DishCard key={item.dish.id} dish={item.dish} restaurant={item.restaurant_name} cuisine={item.cuisine} />)}</div></section> : null}
  </div>
}

export function ChatPage() {
  const { conversationId } = useParams()
  const { key: navigationKey } = useLocation()
  const [params] = useSearchParams()
  const initialDraft = params.get('ask')?.slice(0, 2000) ?? ''
  const [draft, setDraft] = useState(initialDraft)
  const [live, setLive] = useState<LiveTurn>()
  const [startError, setStartError] = useState('')
  const [creating, setCreating] = useState(false)
  const [atBottom, setAtBottom] = useState(true)
  const [approvalOpen, setApprovalOpen] = useState(false)
  const [voicePanel, setVoicePanel] = useState<string>()
  const voice = useVoice()
  const { cancelCapture, stopSpeech } = voice
  const spokenTurn = useRef<string | undefined>(undefined)
  const { user, csrf_token } = useAccountSession()
  const client = useQueryClient()
  const navigate = useNavigate()
  const controller = useRef<AbortController | null>(null)
  const starting = useRef(false)
  const scroll = useRef<HTMLDivElement>(null)
  const textarea = useRef<HTMLTextAreaElement>(null)
  const active = live?.input.conversation_id === conversationId ? live : undefined
  const detail = useQuery({
    queryKey: ['conversation', user.id, conversationId],
    queryFn: ({ signal }) => api.conversation(conversationId!, signal),
    enabled: Boolean(conversationId),
    refetchInterval: query => query.state.data?.turns.at(-1)?.status === 'running' && active?.state !== 'streaming' ? 1200 : false,
  })
  const persisted = detail.data?.turns.find(turn => turn.id === active?.input.client_message_id)
  const saved = Boolean(persisted && persisted.status !== 'running')
  const streamError = saved ? undefined : active?.error
  const turns = useMemo(() => {
    const stored = detail.data?.turns ?? []
    if (!active || saved) return stored
    return [...stored.filter(turn => turn.id !== active.input.client_message_id), {
      id: active.input.client_message_id, message: active.input.message, input_mode: active.input.input_mode,
      events: Object.values(active.events), status: active.state, created_at: '',
    }]
  }, [active, detail.data, saved])
  const last = turns.at(-1)
  const latestOrderTurn = turns.findLast(turn => turn.events.some(event => event.event === 'order_status' || event.event === 'order_placed'))?.id
  const pending = last?.events.findLast(event => event.event === 'confirmation_required')
  const clarification = last?.events.findLast(event => event.event === 'clarification_required')
  const switchOffer = last?.events.findLast(event => event.event === 'cart_switch_required')
  const suggested = last?.events.some(event => event.event === 'recommendations' && Boolean(event.data.dishes?.length))
  const preview = turns.flatMap(turn => turn.events).findLast(event => event.event === 'order_preview')?.data.preview
  const streaming = !saved && active?.state === 'streaming'
  const busy = creating || streaming || persisted?.status === 'running'
    || last?.status === 'running' || Boolean(conversationId && detail.isPending && !active)

  useEffect(() => () => controller.current?.abort(), [])
  useEffect(() => {
    cancelCapture()
    stopSpeech()
  }, [navigationKey, cancelCapture, stopSpeech])
  useEffect(() => {
    const voiceCheckout = pending && turns.some(turn => turn.input_mode === 'voice')
    if (!active || (!voiceCheckout && active.input.input_mode !== 'voice') || last?.id !== active.input.client_message_id
      || spokenTurn.current === last.id || !last.events.some(event => event.event === 'message_end')) return
    spokenTurn.current = last.id
    if (voice.automatic) voice.speak(spokenResponse(last.events, preview))
  }, [active, last, pending, preview, turns, voice])
  useEffect(() => {
    if (scroll.current && atBottom && turns.length) scroll.current.scrollTop = scroll.current.scrollHeight
  }, [turns, atBottom])
  useEffect(() => {
    if (!conversationId) scroll.current?.scrollTo({ top: 0 })
  }, [conversationId, navigationKey])
  useEffect(() => {
    const field = textarea.current
    if (!field) return
    field.style.height = 'auto'
    field.style.height = Math.min(field.scrollHeight, 136) + 'px'
  }, [draft])

  async function run(input: ChatInput) {
    const aborter = new AbortController()
    controller.current?.abort()
    controller.current = aborter
    setLive(previous => ({ input, events: previous?.input.client_message_id === input.client_message_id ? previous.events : {}, state: 'streaming' }))
    let complete = false
    try {
      const body = await api.stream(input, csrf_token, aborter.signal)
      await readSse(body, (id, event) => {
        if (event.event === 'message_end') complete = true
        setLive(previous => previous && previous.input.client_message_id === input.client_message_id && !(id in previous.events)
          ? { ...previous, events: { ...previous.events, [id]: event } } : previous)
        if (event.event === 'cart_updated' || event.event === 'order_placed') void client.invalidateQueries({ queryKey: ['cart', user.id] })
        if (event.event === 'order_placed' || event.event === 'order_status') void client.invalidateQueries({ queryKey: ['orders', user.id] })
      })
      if (!complete) throw new Error('The connection ended before Genie finished.')
      setLive(previous => previous?.input.client_message_id === input.client_message_id ? { ...previous, state: 'done' } : previous)
    } catch (err) {
      const stopped = aborter.signal.aborted
      setLive(previous => previous?.input.client_message_id !== input.client_message_id ? previous : {
        ...previous, state: stopped ? 'stopped' : 'disconnected',
        error: stopped ? 'Stream stopped. Genie may still finish the request.' : errorMessage(err),
      })
    } finally {
      if (controller.current === aborter) controller.current = null
      void client.invalidateQueries({ queryKey: ['conversation', user.id, input.conversation_id] })
      void client.invalidateQueries({ queryKey: ['conversations', user.id] })
      void client.invalidateQueries({ queryKey: ['cart', user.id] })
    }
  }

  async function send(value: string, mode: ChatInput['input_mode'] = 'text') {
    const message = value.trim()
    if (!message || busy || starting.current) return
    starting.current = true
    setCreating(true)
    setStartError('')
    try {
      const thread = conversationId ?? (await api.createConversation(message.slice(0, 80), csrf_token)).id
      if (!conversationId) navigate('/chat/' + thread)
      setDraft('')
      setAtBottom(true)
      setApprovalOpen(false)
      void run({ conversation_id: thread, client_message_id: crypto.randomUUID(), message, input_mode: mode })
    } catch (err) {
      setStartError(errorMessage(err))
    } finally {
      starting.current = false
      setCreating(false)
    }
  }

  function submit(event: FormEvent) { event.preventDefault(); void send(draft) }
  const canApprove = pending && !busy && last?.status !== 'disconnected' && last?.status !== 'stopped'
  const noTurns = !turns.length && !conversationId
  return <section className={'chat-page' + (noTurns ? ' chat-empty' : '')}>
    <div ref={scroll} className="chat-scroll" onScroll={event => {
      const viewport = event.currentTarget
      setAtBottom(viewport.scrollHeight - viewport.scrollTop - viewport.clientHeight < 72)
    }}>
      <div className="chat-width">
        {noTurns && <Welcome send={value => void send(value)} />}
        {conversationId && detail.isPending && !active && <Loading label="Restoring the conversation…" />}
        {conversationId && detail.isError && !active && <ErrorState message={errorMessage(detail.error)} retry={() => void detail.refetch()} />}
        {conversationId && detail.isSuccess && !turns.length && <EmptyState title="Start this conversation" detail="Tell Genie what you’re craving." />}
        {turns.map(turn => <ChatTurnView key={turn.id} turn={turn} read={voice.speak} canRead={Boolean(voice.voice && !voice.muted)}
          streaming={Boolean(streaming && turn.id === active?.input.client_message_id)} watchOrder={turn.id === latestOrderTurn} />)}
        {clarification && !busy && <div className="chips chat-replies">
          <button className="chip" onClick={() => textarea.current?.focus()}>Reply</button></div>}
        {switchOffer && !busy && <ChatSwitchOffer key={last?.id} review={switchOffer.data} />}
        {suggested && !busy && !pending && !streamError && <div className="chips chat-replies">
          <button className="chip" onClick={() => void send('Add the first one')}>Add the first one</button>
          <button className="chip" onClick={() => void send('Something cheaper')}>Something cheaper</button>
        </div>}
        {canApprove && <div className="approval-callout"><div><Sparkles size={17} /><strong>{pending.data.stage === 'high_value' ? 'Separate approval required' : 'Ready for your approval'}</strong></div>
          <div className="dialog-actions">
            <button className="account-button secondary" onClick={() => void send('No')}>Decline</button>
            <button className="account-button primary" onClick={() => setApprovalOpen(true)}>Review order <ArrowRight size={16} /></button>
          </div></div>}
        {active && streamError && <ErrorState message={streamError} retry={() => void run(active.input)} />}
        {startError && <ErrorState message={startError} />}
        {voice.playError && <ErrorState message={voice.playError} />}
      </div>
    </div>
    <div className="composer-zone"><div className="chat-width">
      {streaming && active?.input.input_mode === 'voice' && <span className="voice-playback" role="status">Processing voice request…</span>}
      {voice.playback !== 'idle' && <div className="voice-playback" role="group" aria-label="Speech playback">
        <span role="status">{voice.playback === 'paused' ? 'Speech paused' : 'Genie is speaking'}</span>
        <button type="button" className="icon-button" aria-label={voice.playback === 'paused' ? 'Resume speech' : 'Pause speech'}
          onClick={voice.togglePlayback}>{voice.playback === 'paused' ? <Play size={17} /> : <Pause size={17} />}</button>
        <button type="button" className="icon-button" aria-label="Stop speech" onClick={voice.stopSpeech}><Square size={16} /></button>
      </div>}
      {!atBottom && <button type="button" className="jump-button account-button secondary" onClick={() => { setAtBottom(true); scroll.current?.scrollTo({ top: scroll.current.scrollHeight }) }}><ArrowDown size={15} /> Latest message</button>}
      <form className="composer glass" onSubmit={submit}>
        <span className="composer-icon"><Brand label={false} /></span>
        <textarea ref={textarea} aria-label="Message Genie" placeholder="Ask Genie anything about food..." rows={1} maxLength={2000} value={draft} onChange={event => setDraft(event.target.value)}
          onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); void send(draft) } }} />
        {voice.voice && <button type="button" className="icon-button composer-voice" aria-label={voice.muted ? 'Unmute voice' : 'Mute voice'}
          onClick={() => voice.mute(!voice.muted)}>{voice.muted ? <VolumeX size={19} /> : <Volume2 size={19} />}</button>}
        <button type="button" className="icon-button composer-voice" aria-label="Open voice input" disabled={busy}
          onClick={() => { voice.stopSpeech(); setVoicePanel(navigationKey) }}><Mic size={20} /></button>
        {streaming ? <button type="button" className="send-button" aria-label="Stop streaming" title="Stop this stream" onClick={() => controller.current?.abort()}><Square size={18} /></button>
          : <button type="submit" className="send-button" disabled={busy || !draft.trim()} aria-label="Send message"><ArrowUp size={21} /></button>}
      </form>
    </div></div>
    {voicePanel === navigationKey && <VoicePanel voice={voice} busy={busy} pending={Boolean(canApprove)} preview={preview}
      readQuote={() => voice.speak(spokenResponse(last?.events ?? [], preview))}
      close={() => { voice.cancelCapture(); setVoicePanel(undefined) }}
      send={message => { voice.cancelCapture(); setVoicePanel(undefined); void send(message, 'voice') }} />}
    {canApprove && approvalOpen && <ChatApproval quote={preview} high={pending.data.stage === 'high_value'}
      close={() => setApprovalOpen(false)} approve={() => void send('Yes')} refresh={() => void send('Checkout')} />}
  </section>
}

function ChatSwitchOffer({ review }: { review: RestaurantSwitch }) {
  const { cart, address } = useCart()
  const [open, setOpen] = useState(false)
  const current = cart.data?.id === review.cart_id && cart.data.version === review.cart_version
    && (!review.address_id || address?.id === review.address_id)
  return <>
    {current && <div className="chips chat-replies">
      <button className="chip" onClick={() => setOpen(true)}>Review restaurant switch</button>
    </div>}
    {open && <CartSwitchDialog review={review} close={() => setOpen(false)} />}
  </>
}

function ChatApproval({ quote, high, close, approve, refresh }: {
  quote?: Preview; high: boolean; close: () => void; approve: () => void; refresh: () => void
}) {
  const { cart } = useCart()
  const [expired, setExpired] = useState(() => Boolean(quote && Date.parse(quote.expires_at) <= Date.now()))
  useEffect(() => {
    if (!quote) return
    const timer = window.setTimeout(() => setExpired(true), Math.max(0, Date.parse(quote.expires_at) - Date.now()))
    return () => window.clearTimeout(timer)
  }, [quote])
  const stale = Boolean(quote && cart.data && (
    cart.data.version > quote.cart_version ||
    cart.data.version === quote.cart_version && cart.data.restaurant?.id !== quote.restaurant.id
  ))
  return <Modal title={high ? 'Review high-value order' : 'Review your order'} onClose={close} sheet>
    {quote ? <QuoteDetails quote={quote} /> : <ErrorState message="The preview is unavailable. Ask Genie for a new checkout preview." />}
    {high && <ErrorState message="This order exceeds ₹2,000. Confirm the total again to place it." />}
    {expired && <ErrorState message="This preview has expired. Ask Genie for a new checkout preview." />}
    {stale && <ErrorState message="Your cart changed after this preview. Review a fresh quote to continue." />}
    <div className="dialog-actions"><button className="account-button secondary" onClick={close}>Back to chat</button>
      {!quote || expired || stale
        ? <button className="account-button primary" onClick={refresh}>Refresh preview</button>
        : <button className="account-button primary" onClick={approve}>{high ? 'Approve and place order' : 'Confirm order'}</button>}
    </div>
  </Modal>
}
