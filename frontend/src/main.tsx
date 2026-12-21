import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Route, Routes } from 'react-router'

import { AccountLayout } from '@/components/layout/AccountLayout'
import { AppShell } from '@/components/layout/AppShell'
import { AccessPage } from '@/features/auth/AccessPage'
import { AddressesPage } from '@/features/profile/AddressesPage'
import { ProfilePage } from '@/features/profile/ProfilePage'
import { TokensPage } from '@/features/profile/TokensPage'
import { LandingPage } from '@/pages/LandingPage'
import { NotFoundPage } from '@/pages/NotFoundPage'
import '@/styles/index.css'

const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
const root = document.getElementById('root')

if (root === null) {
  throw new Error('Application root is missing')
}

createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route element={<AppShell />}>
            <Route index element={<LandingPage />} />
            <Route path="signup" element={<AccessPage key="signup" mode="signup" />} />
            <Route path="login" element={<AccessPage key="login" mode="login" />} />
            <Route element={<AccountLayout />}>
              <Route path="onboarding" element={<ProfilePage key="onboarding" onboarding />} />
              <Route path="profile" element={<ProfilePage key="profile" />} />
              <Route path="addresses" element={<AddressesPage />} />
              <Route path="mcp-tokens" element={<TokensPage />} />
            </Route>
            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
)
