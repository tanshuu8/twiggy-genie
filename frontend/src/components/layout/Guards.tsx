import { Navigate, Outlet, useLocation } from 'react-router'
import { ErrorState, Loading } from '@/components/ui/Shared'
import { errorMessage, useBrowserSession } from '@/features/auth/session'
import { safeDestination, useAddressesData, useProfileData } from '@/components/layout/sessionData'

export function SessionGate({ onboarding = false }: { onboarding?: boolean }) {
  const session = useBrowserSession()
  const location = useLocation()
  const profile = useProfileData(session.data?.user.id)
  const addresses = useAddressesData(session.data?.user.id)
  if (session.isPending) return <Loading label="Restoring your session…" />
  if (session.isError) return <ErrorState message={errorMessage(session.error)} retry={() => void session.refetch()} />
  if (!session.data) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  if (profile.isPending || addresses.isPending) return <Loading label="Loading your preferences…" />
  if (profile.isError || addresses.isError) return <ErrorState message={errorMessage(profile.error ?? addresses.error)} retry={() => { void profile.refetch(); void addresses.refetch() }} />
  const complete = Boolean(profile.data?.diet && profile.data.city && addresses.data?.length)
  if (!complete && !onboarding) return <Navigate to="/onboarding" replace state={location.state ?? { from: location.pathname === '/' ? '/chat' : location.pathname + location.search }} />
  if (complete && onboarding) return <Navigate to={safeDestination((location.state as { from?: unknown } | null)?.from)} replace />
  return <Outlet key={session.data.user.id} context={session.data} />
}
