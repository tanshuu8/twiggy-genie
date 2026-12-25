import { useIsMutating, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useDelivery } from '@/components/layout/sessionData'
import { sessionKey, useAccountSession } from '@/features/auth/session'
import { api } from '@/services/api'
import type { BrowserSession } from '@/types/api'
import type { RestaurantSwitch } from '@/types/commerce'
import { useUI } from '@/lib/ui'

type Change = { type: 'add'; id: string } | { type: 'quantity'; id: string; quantity: number }
  | { type: 'remove'; id: string } | { type: 'clear' }
  | { type: 'switch'; review: RestaurantSwitch }

export function useCart() {
  const { user, csrf_token } = useAccountSession()
  const address = useDelivery()
  const client = useQueryClient()
  const key = ['cart', user.id, address?.id]
  const mutationKey = ['change-cart', user.id]
  const cart = useQuery({
    queryKey: key, queryFn: ({ signal }) => api.cart(address?.id, signal), staleTime: 8_000,
  })
  const mutating = useIsMutating({ mutationKey }) > 0
  const change = useMutation({
    mutationKey, scope: { id: 'cart-' + user.id },
    mutationFn: (action: Change) => {
      if (action.type === 'add') return api.addItem(action.id, address?.id, csrf_token)
      if (action.type === 'switch') return api.switchRestaurant(action.review, action.review.address_id ?? address?.id, csrf_token)
      if (action.type === 'quantity') return api.quantity(action.id, action.quantity, address?.id, csrf_token)
      if (action.type === 'remove') return api.removeItem(action.id, csrf_token)
      return api.clearCart(csrf_token)
    },
    onMutate: () => client.cancelQueries({ queryKey: key }),
    onSuccess: (next, action) => {
      if (client.getQueryData<BrowserSession>(sessionKey)?.user.id !== user.id) return
      if (action.type === 'add' || action.type === 'quantity' || action.type === 'switch') client.setQueryData(key, next)
      const added = action.type === 'add' || action.type === 'switch'
      useUI.getState().notify(added ? 'Added to your cart' : action.type === 'clear' ? 'Cart cleared' : 'Cart updated')
    },
    onSettled: () => client.invalidateQueries({ queryKey: ['cart', user.id] }),
  })
  return { cart, change, mutating, address, key }
}
