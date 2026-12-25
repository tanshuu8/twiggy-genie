import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'framer-motion'
import { ChevronDown, Compass, History, LogOut, MapPin, Menu, MessageCircle, PanelLeftClose, PanelLeftOpen, Plus, Settings, ShoppingBag, Trash2, UserRound } from 'lucide-react'
import { useState } from 'react'
import { Link, NavLink, Outlet, useLocation, useMatch, useNavigate } from 'react-router'
import { Brand, ErrorState, Modal, ThemeButton, Toast } from '@/components/ui/Shared'
import { useDelivery, useProfileData } from '@/components/layout/sessionData'
import { errorMessage, setBrowserSession, useAccountSession } from '@/features/auth/session'
import { CartPanel, Checkout } from '@/features/cart/CartUI'
import { useCart } from '@/features/cart/useCart'
import { money } from '@/lib/presentation'
import { useUI } from '@/lib/ui'
import { ApiError, api } from '@/services/api'

const sections = [
  { to: '/chat', label: 'Genie chat', icon: MessageCircle },
  { to: '/explore', label: 'Explore', icon: Compass },
  { to: '/orders', label: 'My orders', icon: History },
  { to: '/settings', label: 'Settings', icon: Settings },
]

function Navigation({ compact, dismiss }: { compact: boolean; dismiss?: () => void }) {
  const { user, csrf_token } = useAccountSession()
  const profile = useProfileData(user.id)
  const client = useQueryClient()
  const navigate = useNavigate()
  const conversationId = useMatch('/chat/:conversationId')?.params.conversationId
  const [deleting, setDeleting] = useState<{ id: string; title: string }>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const showCart = useUI(state => state.showCart)
  const query = useQuery({ queryKey: ['conversations', user.id], queryFn: ({ signal }) => api.conversations(signal), staleTime: 8_000 })
  const displayName = profile.data?.full_name || user.full_name

  async function logout() {
    setBusy(true); setError('')
    try {
      await api.logout(csrf_token)
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 401)) { setError(errorMessage(err)); setBusy(false); return }
    }
    showCart(false)
    useUI.getState().notify('')
    await setBrowserSession(client, null)
    navigate('/login', { replace: true })
  }

  async function remove() {
    if (!deleting || busy) return
    setBusy(true); setError('')
    try {
      await api.deleteConversation(deleting.id, csrf_token)
      client.removeQueries({ queryKey: ['conversation', user.id, deleting.id] })
      await client.invalidateQueries({ queryKey: ['conversations', user.id] })
      if (conversationId === deleting.id) navigate('/chat')
      setDeleting(undefined)
    } catch (err) { setError(errorMessage(err)) }
    finally { setBusy(false) }
  }

  return <div className={'navigation-content' + (compact ? ' compact-nav' : '')}>
    <div className="nav-brand"><Link to="/chat" aria-label="Twiggy Genie" onClick={dismiss}><Brand label={!compact} /></Link></div>
    <Link className="nav-new" to="/chat" aria-label="New conversation" title="New conversation" onClick={dismiss}><Plus size={18} />{!compact && 'New conversation'}</Link>
    <nav aria-label="Main navigation" className="nav-links">{sections.map(({ to, label, icon: Icon }) =>
      <NavLink key={to} to={to} title={label} aria-label={label} onClick={dismiss}><Icon size={19} />{!compact && <span>{label}</span>}</NavLink>)}</nav>
    {!compact && <div className="recent-nav"><h2>Recent conversations</h2>
      {query.data?.length === 0 && <p>No conversations yet</p>}
      {query.isError && <button className="text-action" onClick={() => void query.refetch()}>Reload conversations</button>}
      <ul>{query.data?.slice(0, 20).map(thread => <li key={thread.id}>
        <NavLink to={'/chat/' + thread.id} onClick={dismiss}>{thread.title}</NavLink>
        <button type="button" className="icon-button" aria-label={'Delete ' + thread.title} onClick={() => { setError(''); setDeleting(thread) }}><Trash2 size={14} /></button>
      </li>)}</ul></div>}
    <div className="nav-footer">
      <details className="account-menu"><summary title="Account menu" aria-label="Account menu"><span className="avatar">{displayName.trim().slice(0, 1).toUpperCase()}</span>{!compact && <><span>{displayName}</span><ChevronDown size={15} /></>}</summary>
        <div className="account-options glass"><Link to="/profile" onClick={dismiss}><UserRound size={17} /> My profile</Link>
          <Link to="/addresses" onClick={dismiss}><MapPin size={17} /> Addresses</Link>
          <button type="button" disabled={busy} onClick={() => void logout()}><LogOut size={17} /> {busy ? 'Signing out…' : 'Sign out'}</button></div></details>
      {error && !deleting && <ErrorState message={error} />}
    </div>
    {deleting && <Modal title="Delete conversation?" onClose={() => setDeleting(undefined)} busy={busy}>
      <p className="muted">{deleting.title}</p>
      {error && <ErrorState message={error} />}
      <div className="dialog-actions"><button className="account-button secondary" disabled={busy} onClick={() => setDeleting(undefined)}>Keep conversation</button>
        <button className="account-button primary" disabled={busy} onClick={() => void remove()}>Delete conversation</button></div>
    </Modal>}
  </div>
}

const pageNames: Record<string, string> = { chat: 'Genie chat', explore: 'Explore', restaurants: 'Restaurant', orders: 'My orders', profile: 'My profile', addresses: 'Addresses', settings: 'Settings' }

export function Workspace() {
  const identity = useAccountSession()
  const location = useLocation()
  const tab = location.pathname.split('/')[1] ?? ''
  const { cart } = useCart()
  const address = useDelivery()
  const compact = useUI(state => state.compact)
  const toggleCompact = useUI(state => state.toggleCompact)
  const cartOpen = useUI(state => state.cartOpen)
  const showCart = useUI(state => state.showCart)
  const [navigation, setNavigation] = useState(false)
  const [checkout, setCheckout] = useState(false)
  const count = cart.data?.items.reduce((total, line) => total + line.quantity, 0) ?? 0
  const chat = tab === 'chat'
  const cartVisible = ['chat', 'explore', 'restaurants'].includes(tab)
  const SmallIcon = compact ? PanelLeftOpen : PanelLeftClose

  function openCheckout() { showCart(false); setCheckout(true) }

  return <div className={'workspace' + (compact ? ' compact-workspace' : '') + (cartVisible ? ' workspace-with-cart' : '')}>
    <a className="skip-link" href="#workspace-content">Skip to content</a>
    <aside className="workspace-sidebar"><Navigation compact={compact} /></aside>
    <div className={'workspace-center' + (chat ? ' workspace-chat' : '')}>
      <header className="workspace-header glass">
        <div className="header-start">
          <button className="icon-button open-mobile-nav" aria-label="Open navigation" onClick={() => setNavigation(true)}><Menu size={21} /></button>
          <button className="icon-button nav-collapse" aria-label={compact ? 'Expand sidebar' : 'Collapse sidebar'} onClick={toggleCompact}><SmallIcon size={18} /></button>
          <span className="header-title">{pageNames[tab] || 'Twiggy Genie'}</span>
        </div>
        <div className="header-tools"><Link to="/addresses" className="location-link"><MapPin size={16} /><span>{address ? <><span className="location-label">{address.label} · </span>{address.city}</> : 'Add address'}</span></Link>
          <ThemeButton /><button type="button" className="icon-button header-cart" onClick={() => showCart(true)} aria-label={count ? 'Open cart, ' + count + ' items' : 'Open cart'}><ShoppingBag size={20} />{count > 0 && <span>{count}</span>}</button></div>
      </header>
      <main id="workspace-content" className="workspace-main">{chat ? <Outlet context={identity} />
        : <motion.div key={location.pathname} className="page-transition" initial={{ opacity: 0, y: 5 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: .22 }}><Outlet context={identity} /></motion.div>}</main>
    </div>
    {cartVisible && <aside className="workspace-cart"><CartPanel checkout={openCheckout} /></aside>}
    <AnimatePresence>{count > 0 && !cartOpen && !checkout && cartVisible && <motion.button className="mobile-cart-summary" initial={{ opacity: 0, y: 5 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} type="button" onClick={() => showCart(true)}>
      <ShoppingBag size={18} /><span>{count} {count === 1 ? 'item' : 'items'}</span><strong>{money(cart.data?.pricing.total_paise ?? 0)}</strong>
    </motion.button>}</AnimatePresence>
    {navigation && <Modal title="Navigation" onClose={() => setNavigation(false)} sheet><Navigation compact={false} dismiss={() => setNavigation(false)} /></Modal>}
    {cartOpen && <Modal title="Your cart" onClose={() => showCart(false)} sheet><CartPanel checkout={openCheckout} mobile onNavigate={() => showCart(false)} /></Modal>}
    {checkout && <Checkout close={() => setCheckout(false)} />}
    <Toast />
  </div>
}
