import { useQuery, useQueryClient } from '@tanstack/react-query'
import { motion, useReducedMotion } from 'framer-motion'
import { ArrowLeft, ArrowRight, Check, Clock3, CookingPot, MapPin, PackageCheck, RotateCw, ShoppingBag, Truck, X } from 'lucide-react'
import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { EmptyState, ErrorState, Loading, Modal } from '@/components/ui/Shared'
import { errorMessage, useAccountSession } from '@/features/auth/session'
import { Prices } from '@/features/cart/CartUI'
import { PageButtons } from '@/features/catalog/ExplorePages'
import { terminal, useOrderTracking } from './useOrderTracking'
import { dateTime, money, titleCase } from '@/lib/presentation'
import { api } from '@/services/api'
import type { Order, OrderStatus, Tracking } from '@/types/commerce'

const stages: OrderStatus[] = ['PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED']
const stageIcons = { PLACED: ShoppingBag, ACCEPTED: Check, PREPARING: CookingPot, OUT_FOR_DELIVERY: Truck, DELIVERED: PackageCheck, CANCELLED: X }
const cancellable = (status?: OrderStatus) => status === 'PLACED' || status === 'ACCEPTED'

function OrderCard({ order, live }: { order: Order; live: boolean }) {
  const feed = useOrderTracking(order.id, order.status, live)
  const status = feed.data?.status ?? order.status
  return <Link className="order-list-card account-card" to={'/orders/' + order.id}>
    <span className="surface-icon"><PackageCheck size={19} /></span><div><h3>{order.restaurant.name}</h3><p className="muted">{dateTime(order.placed_at)} · {order.items.length} dishes</p></div>
    <div className="order-list-meta"><strong>{money(order.pricing.total_paise)}</strong><span className={'status-label ' + (status === 'CANCELLED' ? 'closed' : 'open')}>{titleCase(status)}</span></div><ArrowRight size={17} className="order-card-arrow" />
  </Link>
}

export function OrdersPage() {
  const { user } = useAccountSession()
  const [page, setPage] = useState(1)
  const query = useQuery({ queryKey: ['orders', user.id, page], queryFn: ({ signal }) => api.orders(page, signal), refetchInterval: 12_000 })
  const list = query.data?.items ?? []
  const groups = [
    { title: 'Active orders', items: list.filter(order => !terminal(order.status)) },
    { title: 'Past orders', items: list.filter(order => order.status === 'DELIVERED') },
    { title: 'Cancelled orders', items: list.filter(order => order.status === 'CANCELLED') },
  ]
  return <section className="content-page orders-page"><header className="page-title"><h1>My orders</h1><p>Follow an active order or revisit a past meal.</p></header>
    {query.isPending && <Loading label="Loading orders…" />}
    {query.isError && <ErrorState message={errorMessage(query.error)} retry={() => void query.refetch()} />}
    {query.data?.total === 0 && <EmptyState title="No orders yet" detail="Your confirmed orders will appear here." link={{ to: '/explore', label: 'Find something to order' }} />}
    {list.length > 0 && groups.map(group => <section className="order-group" key={group.title}><h2>{group.title}</h2>
      {group.items.length ? group.items.map((order, index) => <OrderCard order={order} key={order.id} live={!terminal(order.status) && index < 4} />) : <p className="muted">No {group.title.toLowerCase()} on this page.</p>}
    </section>)}
    <PageButtons page={page} total={query.data?.total_pages ?? 0} change={setPage} />
  </section>
}

function Timeline({ tracking }: { tracking: Tracking }) {
  const reduced = useReducedMotion()
  const done = new Map(tracking.events.map(event => [event.status, event.occurred_at]))
  const displayed = tracking.status === 'CANCELLED' ? [...stages.filter(stage => done.has(stage)), 'CANCELLED' as const] : stages
  return <ol className="tracking-timeline">{displayed.map(stage => {
    const Icon = stageIcons[stage]
    return <motion.li key={stage} layout={!reduced} className={done.has(stage) ? 'reached' : ''} aria-current={tracking.status === stage ? 'step' : undefined}>
      <span className="timeline-marker">{done.has(stage) ? <Icon size={15} /> : <span />}</span>
      <div><strong>{titleCase(stage)}</strong><p>{done.has(stage) ? dateTime(done.get(stage)!) : 'Pending'}</p></div>
    </motion.li>
  })}</ol>
}

export function OrderPage() {
  const { orderId = '' } = useParams()
  const { csrf_token, user } = useAccountSession()
  const client = useQueryClient()
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const details = useQuery({ queryKey: ['order', user.id, orderId], queryFn: ({ signal }) => api.order(orderId, signal) })
  const tracking = useOrderTracking(orderId, details.data?.status, Boolean(details.data))
  const data = details.data
  const status = tracking.data?.status ?? data?.status
  const usual = useQuery({
    queryKey: ['usual-order', user.id], queryFn: ({ signal }) => api.usual({}, signal),
    enabled: status === 'DELIVERED',
  })
  const reorderable = usual.data?.most_recent_order_reorderable && usual.data.most_recent_order_id === orderId

  async function cancel() {
    if (busy) return
    setBusy(true); setError('')
    try {
      client.setQueryData(['order', user.id, orderId], await api.cancel(orderId, csrf_token))
      await Promise.all([client.invalidateQueries({ queryKey: ['orders', user.id] }), tracking.refetch()])
      setConfirm(false)
    } catch (err) { setError(errorMessage(err)); void tracking.refetch() }
    finally { setBusy(false) }
  }

  return <section className="content-page order-detail">
    <Link className="back-link" to="/orders"><ArrowLeft size={17} /> My orders</Link>
    {details.isPending && <Loading label="Loading your order…" />}
    {details.isError && <ErrorState message={errorMessage(details.error)} retry={() => void details.refetch()} />}
    {data && <>
      <header className="page-title"><h1>{data.restaurant.name}</h1><p className="order-id">Order {data.id}</p></header>
      <div className="order-detail-grid">
        <section className="account-card"><div className="tracking-head"><span className="surface-icon"><Truck size={23} /></span><div><span className="muted">Order status</span><h2>{status && titleCase(status)}</h2></div></div>
          {data.eta_minutes !== null && !terminal(status) && <p className="order-eta"><Clock3 size={17} /> Original estimate {data.eta_minutes} min</p>}
          {tracking.isPending && <Loading label="Loading tracking…" />}
          {tracking.isError && <ErrorState message={errorMessage(tracking.error)} retry={() => void tracking.refetch()} />}
          {tracking.data && <><Timeline tracking={tracking.data} /><p className="muted tracking-note">
            {tracking.live ? 'Live updates from the order simulator.' : 'Tracking updates from the order simulator.'}</p></>}
        </section>
        <section className="account-card"><h2>Order summary</h2><ul className="quote-lines">{data.items.map(item => <li key={item.id}><span>{item.quantity} × {item.name}</span><strong>{money(item.line_total_paise)}</strong></li>)}</ul>
          <div className="quote-address"><MapPin size={19} /><div><strong>{data.delivery_address.label}</strong><p>{data.delivery_address.details}, {data.delivery_address.city}</p></div></div>
          <Prices pricing={data.pricing} />
          {cancellable(status) && <button className="account-button secondary" onClick={() => setConfirm(true)}>Cancel order</button>}
          {status === 'DELIVERED' && reorderable && <Link className="account-button secondary" to="/chat?ask=Order%20my%20last%20meal%20again"><RotateCw size={16} /> Ask Genie to reorder</Link>}
        </section>
      </div>
    </>}
    {confirm && <Modal title="Cancel this order?" onClose={() => setConfirm(false)} busy={busy}>
      <p className="muted">Cancellation is available until preparation starts.</p>
      {error && <ErrorState message={error} />}
      <div className="dialog-actions"><button className="account-button secondary" disabled={busy} onClick={() => setConfirm(false)}>Keep order</button><button className="account-button primary" disabled={busy} onClick={() => void cancel()}>{busy ? 'Cancelling…' : 'Cancel order'}</button></div>
    </Modal>}
  </section>
}
