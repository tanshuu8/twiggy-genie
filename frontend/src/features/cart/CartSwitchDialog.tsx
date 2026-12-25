import { ErrorState, Modal } from '@/components/ui/Shared'
import { errorMessage } from '@/features/auth/session'
import { useCart } from '@/features/cart/useCart'
import type { RestaurantSwitch } from '@/types/commerce'

export function CartSwitchDialog({ review, restaurant, close }: {
  review: RestaurantSwitch; restaurant?: string; close: () => void
}) {
  const { cart, address, change, mutating } = useCart()
  const stale = Boolean(cart.data && (
    cart.data.id !== review.cart_id || cart.data.version !== review.cart_version
    || (review.address_id && review.address_id !== address?.id)
  ))

  async function switchRestaurant() {
    if (stale || mutating || !cart.data) return
    try {
      await change.mutateAsync({ type: 'switch', review })
      close()
    } catch {
      // Keep the review open so the customer can see the server error.
    }
  }

  return <Modal title="Switch restaurants?" onClose={close} busy={change.isPending} sheet>
    <p>Your cart has <strong>{review.item_count} {review.item_count === 1 ? 'item' : 'items'} from {review.restaurant_name}</strong>.</p>
    <p className="cart-switch-copy">Switching will remove those items and add <strong>{(review.quantity ?? 1) > 1 ? review.quantity + ' × ' : ''}{review.dish_name}</strong>{restaurant ? ' from ' + restaurant : ''}.</p>
    {!change.isPending && (stale
      ? <ErrorState message="Your cart or delivery address changed. Select the dish again to review a new switch." />
      : change.isError && <ErrorState message={errorMessage(change.error)} />)}
    <div className="dialog-actions">
      <button className="account-button secondary" disabled={change.isPending} onClick={close}>Keep my cart</button>
      <button className="account-button primary" disabled={stale || mutating || !cart.data} onClick={() => void switchRestaurant()}>{change.isPending ? 'Switching…' : 'Switch and add'}</button>
    </div>
  </Modal>
}
