import { Suspense, lazy, useEffect } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router'
import { SessionGate } from '@/components/layout/Guards'
import { EmptyState, Loading } from '@/components/ui/Shared'
import { AccessPage } from '@/features/auth/AccessPage'
import { useUI } from '@/lib/ui'

const Workspace = lazy(() => import('@/components/layout/Workspace').then(module => ({ default: module.Workspace })))
const OnboardingPage = lazy(() => import('@/features/auth/OnboardingPage').then(module => ({ default: module.OnboardingPage })))
const ChatPage = lazy(() => import('@/features/chat/ChatPage').then(module => ({ default: module.ChatPage })))
const ExplorePage = lazy(() => import('@/features/catalog/ExplorePages').then(module => ({ default: module.ExplorePage })))
const RestaurantPage = lazy(() => import('@/features/catalog/ExplorePages').then(module => ({ default: module.RestaurantPage })))
const OrderPage = lazy(() => import('@/features/orders/OrdersPages').then(module => ({ default: module.OrderPage })))
const OrdersPage = lazy(() => import('@/features/orders/OrdersPages').then(module => ({ default: module.OrdersPage })))
const AddressesPage = lazy(() => import('@/features/profile/AddressesPage').then(module => ({ default: module.AddressesPage })))
const ProfilePage = lazy(() => import('@/features/profile/ProfilePage').then(module => ({ default: module.ProfilePage })))
const SettingsPage = lazy(() => import('@/features/profile/SettingsPage').then(module => ({ default: module.SettingsPage })))
const TokensPage = lazy(() => import('@/features/profile/TokensPage').then(module => ({ default: module.TokensPage })))
function PageMetadata() {
  const { pathname } = useLocation()
  const theme = useUI(state => state.theme)
  useEffect(() => {
    const media = matchMedia('(prefers-color-scheme: dark)')
    const apply = () => {
      const active = theme === 'system' ? media.matches ? 'dark' : 'light' : theme
      document.documentElement.dataset.theme = active
      document.querySelector('meta[name="theme-color"]')?.setAttribute('content', active === 'dark' ? '#101114' : '#faf9f6')
    }
    apply()
    media.addEventListener('change', apply)
    return () => media.removeEventListener('change', apply)
  }, [theme])
  useEffect(() => {
    const names: Record<string, string> = { login: 'Sign in', signup: 'Create account', onboarding: 'Set up your profile', chat: 'Genie chat', explore: 'Explore restaurants', restaurants: 'Restaurant menu', orders: 'Your orders', profile: 'Your profile', addresses: 'Delivery addresses', settings: 'Settings' }
    const title = pathname === '/settings/mcp' ? 'MCP integration' : names[pathname.split('/')[1] ?? '']
    document.title = title ? title + ' | Twiggy Genie' : 'Twiggy Genie'
  }, [pathname])
  return null
}

export function App() {
  return <>
    <PageMetadata />
    <Suspense fallback={<Loading />}>
      <Routes>
            <Route index element={<Navigate to="/chat" replace />} />
            <Route path="login" element={<AccessPage key="login" mode="login" />} />
            <Route path="signup" element={<AccessPage key="signup" mode="signup" />} />
            <Route element={<SessionGate onboarding />}>
              <Route path="onboarding" element={<OnboardingPage />} />
            </Route>
            <Route element={<SessionGate />}>
              <Route element={<Workspace />}>
                <Route path="chat/:conversationId?" element={<ChatPage />} />
                <Route path="explore" element={<ExplorePage />} />
                <Route path="restaurants/:restaurantId" element={<RestaurantPage />} />
                <Route path="orders" element={<OrdersPage />} />
                <Route path="orders/:orderId" element={<OrderPage />} />
                <Route path="profile" element={<div className="content-page settings-page"><ProfilePage /></div>} />
                <Route path="addresses" element={<div className="content-page settings-page"><AddressesPage /></div>} />
                <Route path="settings" element={<SettingsPage />} />
                <Route path="settings/mcp" element={<div className="content-page settings-page"><TokensPage /></div>} />
                <Route path="mcp-tokens" element={<Navigate to="/settings/mcp" replace />} />
                <Route path="*" element={<EmptyState title="Page not found" link={{ to: '/chat', label: 'Go to Genie chat' }} />} />
              </Route>
            </Route>
      </Routes>
    </Suspense>
  </>
}
