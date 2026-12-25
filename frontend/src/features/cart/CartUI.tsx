import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'framer-motion'
import { ArrowRight, Check, ChefHat, Clock3, MapPin, Minus, Plus, ShoppingBag, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { EmptyState, ErrorState, Loading, Modal } from '@/components/ui/Shared'
import { errorMessage, useAccountSession } from '@/features/auth/session'
import { useCart } from '@/features/cart/useCart'
import { foodImage, money, titleCase } from '@/lib/presentation'
import { api } from '@/services/api'
import type { Cart, CartLine, Dish, Order, Pricing, PrivatePreview, Preview } from '@/types/commerce'

export function FoodPhoto({ name, cuisine, diet, venue, className = '', labelled = true }: { name: string; cuisine?: string; diet?: Dish['veg_type']; venue?: boolean; className?: string; labelled?: boolean }) {
  const src = foodImage(name, cuisine, diet, venue)
  const [failed, setFailed] = useState<string>()
  return <div className={'food-photo ' + className}>
    {src && src !== failed ? <><img src={src} alt="" loading="lazy" onError={() => setFailed(src)} />
      {labelled && <span>{venue ? 'Cuisine illustration' : 'Illustrative photo'}</span>}</> : <ChefHat className="photo-fallback" strokeWidth={1.3} size={42} />}
  </div>
}

export function Quantity({ line, busy, onChange, onRemove }: { line: CartLine; busy: boolean; onChange: (quantity: number) => void; onRemove: () => void }) {
  return <span className="quantity">
    <button type="button" disabled={busy} onClick={() => line.quantity === 1 ? onRemove() : onChange(line.quantity - 1)} aria-label={'Decrease ' + line.name}><Minus size={15} /></button>
    <motion.span key={line.quantity} initial={{ opacity: 0, y: 3 }} animate={{ opacity: 1, y: 0 }} aria-label={'Quantity ' + line.quantity}>{line.quantity}</motion.span>
    <button type="button" disabled={busy || line.quantity >= 99} onClick={() => onChange(line.quantity + 1)} aria-label={'Increase ' + line.name}><Plus size={15} /></button>
  </span>
}

export function Prices({ pricing }: { pricing: Pricing }) {
  return <dl className="prices">
    <div><dt>Subtotal</dt><dd>{money(pricing.subtotal_paise)}</dd></div>
    <div><dt>Delivery</dt><dd>{pricing.delivery_paise ? money(pricing.delivery_paise) : 'Free'}</dd></div>
    {pricing.additional_paise !== 0 && <div><dt>Additional fees</dt><dd>{money(pricing.additional_paise)}</dd></div>}
    <div className="price-total"><dt>Total</dt><dd>{money(pricing.total_paise)}</dd></div>
  </dl>
}

export function BudgetLine({ budget, total }: { budget: Cart['budget']; total: number }) {
  if (budget.budget_paise === null) return null
  return <div className={'budget-line ' + (budget.status === 'over_budget' ? 'over-budget' : '')}>
    <span>{budget.status === 'over_budget' ? 'Over your budget' : 'Within your budget'}</span>
    <strong>{money(total)} / {money(budget.budget_paise)}</strong>
    <progress aria-label="Budget used" max={Math.max(1, budget.budget_paise)} value={Math.min(total, budget.budget_paise)} />
  </div>
}

export function QuoteDetails({ quote }: { quote: Preview }) {
  return <div className="quote-details">
    <div className="quote-restaurant"><strong>{quote.restaurant.name}</strong>{quote.eta_minutes !== null && <span><Clock3 size={15} />{quote.eta_minutes} min</span>}</div>
    <ul className="quote-lines">{quote.items.map(item => <li key={item.id}><span>{item.quantity} × {item.name}</span><strong>{money(item.line_total_paise)}</strong></li>)}</ul>
    <div className="quote-address"><MapPin size={18} /><div><strong>{quote.delivery_address.label || 'Delivery address'}</strong>
      <p>{[quote.delivery_address.details, quote.delivery_address.city, quote.delivery_address.postal_code].filter(Boolean).join(', ')}</p></div></div>
    {Boolean(quote.constraints.diet || quote.constraints.exclude_allergens?.length) && <p className="muted">
      {quote.constraints.diet && titleCase(quote.constraints.diet)}{quote.constraints.exclude_allergens?.length ? ' · Excludes ' + quote.constraints.exclude_allergens.join(', ') : ''}
    </p>}
    <BudgetLine budget={quote.budget} total={quote.pricing.total_paise} />
    <Prices pricing={quote.pricing} />
  </div>
}

export function OrderSuccess({ order, onNavigate }: { order: Order; onNavigate?: () => void }) {
  return <div className="order-success">
    <motion.span className="success-symbol" initial={{ scale: .6 }} animate={{ scale: 1 }}><Check size={26} /></motion.span>
    <h3>Order placed</h3><p>{order.restaurant.name}{order.eta_minutes !== null ? ' · ' + order.eta_minutes + ' min' : ''}</p>
    <small>Order {order.id}</small><Link className="account-button primary" to={'/orders/' + order.id} onClick={onNavigate}>Track order <ArrowRight size={16} /></Link>
  </div>
}

function CartSuggestions({ addressId, version, add, busy }: { addressId?: string; version: number; add: (id: string) => void; busy: boolean }) {
  const { user } = useAccountSession()
  const result = useQuery({
    queryKey: ['cart-recommendations', user.id, addressId, version],
    queryFn: ({ signal }) => api.recommendations({ address_id: addressId, page_size: 2 }, signal, true),
    staleTime: 15_000,
  })
  if (!result.data?.items.length) return null
  return <div className="cart-suggestions"><h3>Goes well with your cart</h3>{result.data.items.map(({ dish }) =>
    <div key={dish.id}><span>{dish.name} <small>{money(dish.price_paise)}</small></span>
      <button className="icon-button" type="button" aria-label={'Add ' + dish.name} disabled={busy || !dish.availability.is_orderable} onClick={() => add(dish.id)}><Plus size={17} /></button></div>)}</div>
}

export function CartPanel({ checkout, mobile = false, onNavigate }: { checkout: () => void; mobile?: boolean; onNavigate?: () => void }) {
  const { cart, change, mutating, address } = useCart()
  const [clear, setClear] = useState(false)
  const data = cart.data
  return <section className="cart-panel" aria-label="Your cart">
    {!mobile && <header className="cart-heading glass"><span className="surface-icon"><ShoppingBag size={19} /></span><h2>Your cart</h2>{data?.items.length ? <span className="count-pill">{data.items.reduce((count, item) => count + item.quantity, 0)}</span> : null}</header>}
    <div className="cart-scroll">
      {cart.isPending && <Loading label="Loading your cart…" />}
      {cart.isError && <ErrorState message={errorMessage(cart.error)} retry={() => void cart.refetch()} />}
      {change.isError && <ErrorState message={errorMessage(change.error)} />}
      {data && data.items.length === 0 && <EmptyState title="Your cart is empty" detail="Add a dish from chat or explore the menus." link={{ to: '/explore', label: 'Explore restaurants' }} />}
      {data?.items.length ? <>
        <div className="cart-subhead"><strong>{data.restaurant?.name}</strong><button type="button" className="text-action" disabled={mutating} onClick={() => setClear(true)}>Clear</button></div>
        <AnimatePresence key={data.restaurant?.id} initial={false}>{data.items.map(line => <motion.article layout key={line.id} className="cart-line"
          initial={{ opacity: 0, y: 5 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
          <FoodPhoto name={line.name} className="cart-thumb" labelled={false} />
          <div className="cart-line-body"><strong>{line.name}</strong><span>{money(line.line_total_paise)}</span>
            <Quantity line={line} busy={mutating} onChange={quantity => change.mutate({ type: 'quantity', id: line.id, quantity })} onRemove={() => change.mutate({ type: 'remove', id: line.id })} /></div>
          <button type="button" className="icon-button remove-line" disabled={mutating} aria-label={'Remove ' + line.name} onClick={() => change.mutate({ type: 'remove', id: line.id })}><Trash2 size={15} /></button>
        </motion.article>)}</AnimatePresence>
        <div className="cart-destination"><MapPin size={17} /><div><strong>{address ? address.label + ' · ' + address.city : 'Delivery address required'}</strong>
          {data.eta_minutes !== null ? <p>{data.eta_minutes} min estimated delivery</p>
            : address && (address.latitude === null || address.longitude === null)
              ? <Link className="text-action" to={'/addresses?edit=' + encodeURIComponent(address.id)} onClick={onNavigate}>Add location for an estimate</Link>
              : <p>{data.restaurant?.availability === 'open' ? 'Delivery estimate unavailable for this address' : 'Estimate available when the restaurant opens'}</p>}
        </div></div>
        <BudgetLine budget={data.budget} total={data.pricing.total_paise} />
        {data.restaurant?.availability !== 'open' && <ErrorState message="The restaurant is currently unavailable. Review the cart before checkout." />}
        <CartSuggestions addressId={address?.id} version={data.version} busy={mutating} add={id => change.mutate({ type: 'add', id })} />
      </> : null}
    </div>
    {data?.items.length ? <footer className="cart-footer"><Prices pricing={data.pricing} /><button className="account-button primary" type="button" onClick={checkout} disabled={mutating || data.restaurant?.availability !== 'open'}>Checkout <ArrowRight size={17} /></button></footer> : null}
    {clear && <Modal title="Clear your cart?" onClose={() => setClear(false)}>
      <p className="muted">This removes all dishes from your current cart.</p>
      <div className="dialog-actions"><button className="account-button secondary" onClick={() => setClear(false)}>Keep cart</button>
        <button className="account-button primary" onClick={() => { setClear(false); change.mutate({ type: 'clear' }) }}>Clear cart</button></div>
    </Modal>}
  </section>
}

export function Checkout({ close }: { close: () => void }) {
  const { user, csrf_token } = useAccountSession()
  const client = useQueryClient()
  const { cart, address } = useCart()
  const [quote, setQuote] = useState<PrivatePreview>()
  const [warning, setWarning] = useState<{ warning_id: string; expires_at: string }>()
  const [order, setOrder] = useState<Order>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const running = useRef(false)
  const [terminal, setTerminal] = useState(false)
  const [loading, setLoading] = useState(true)
  const [expired, setExpired] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      api.preview(address?.id, csrf_token, controller.signal).then(setQuote, err => {
        if (!controller.signal.aborted) setError(errorMessage(err))
      }).finally(() => { if (!controller.signal.aborted) setLoading(false) })
    }, 0)
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [address?.id, csrf_token, attempt])

  const expiry = warning?.expires_at ?? quote?.expires_at
  useEffect(() => {
    if (!expiry) return
    const timeout = window.setTimeout(() => setExpired(true), Math.max(0, Date.parse(expiry) - Date.now()))
    return () => window.clearTimeout(timeout)
  }, [expiry])

  const stale = Boolean(quote && cart.data && (cart.data.version !== quote.cart_version || cart.data.restaurant?.id !== quote.restaurant.id))
  function refresh() {
    setQuote(undefined); setWarning(undefined); setError(''); setLoading(true); setExpired(false)
    setAttempt(value => value + 1)
  }

  async function approve() {
    if (!quote || running.current || terminal || stale || expired || (expiry && Date.parse(expiry) <= Date.now())) return
    running.current = true
    setBusy(true)
    setError('')
    try {
      if (quote.additional_confirmation_required && !warning) {
        setWarning(await api.confirm(quote.confirmation_id, quote.pricing.total_paise, csrf_token))
        return
      }
      const extra = warning && await api.highValue(quote.confirmation_id, quote.pricing.total_paise, warning.warning_id, csrf_token)
      const placed = await api.placeOrder(quote.confirmation_id, extra?.approval_id, csrf_token)
      setTerminal(true)
      setOrder(placed)
      void client.invalidateQueries({ queryKey: ['orders', user.id] })
    } catch (err) {
      setTerminal(true)
      setError(errorMessage(err))
    } finally {
      running.current = false
      setBusy(false)
      void client.invalidateQueries({ queryKey: ['cart', user.id] })
    }
  }

  return <Modal title={order ? 'Order confirmed' : warning ? 'Review high-value order' : 'Review your order'} onClose={close} sheet busy={busy}>
    {order ? <OrderSuccess order={order} onNavigate={close} /> : <>
      {loading && <Loading label="Preparing your order preview…" />}
      {error && <ErrorState message={error} />}
      {quote && <QuoteDetails quote={quote} />}
      {warning && <ErrorState message="This order exceeds ₹2,000. Confirm the displayed amount again to place it." />}
      {(expired || stale) && <ErrorState message={expired ? 'This quote has expired.' : 'Your cart changed. Review an updated quote.'} />}
      <div className="dialog-actions">
        <button className="account-button secondary" type="button" onClick={close} disabled={busy}>Edit cart</button>
        {!loading && ((!quote || expired || stale || error) ? (terminal
          ? <Link className="account-button primary" to="/orders" onClick={close}>Check orders</Link>
          : <button className="account-button primary" onClick={refresh}>Refresh preview</button>)
          : <button className="account-button primary" type="button" disabled={busy} onClick={() => void approve()}>
            {busy ? 'Checking…' : warning ? 'Approve and place order' : 'Confirm order'}
          </button>)}
      </div>
    </>}
  </Modal>
}
