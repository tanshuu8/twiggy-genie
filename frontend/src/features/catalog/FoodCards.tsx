import { motion } from 'framer-motion'
import { ArrowUpRight, Clock3, Flame, Plus, Star } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { FoodPhoto, Quantity } from '@/features/cart/CartUI'
import { CartSwitchDialog } from '@/features/cart/CartSwitchDialog'
import { useCart } from '@/features/cart/useCart'
import { errorMessage } from '@/features/auth/session'
import { money } from '@/lib/presentation'
import { ApiError } from '@/services/api'
import type { Cart, Dish, Restaurant, RestaurantSwitch } from '@/types/commerce'

function reviewCart(cart: Cart | undefined, dish: Dish): RestaurantSwitch | undefined {
  if (!cart?.id || !cart.restaurant || cart.restaurant.id === dish.restaurant_id || !cart.items.length) return
  return {
    cart_id: cart.id, cart_version: cart.version, restaurant_name: cart.restaurant.name,
    item_count: cart.items.reduce((total, item) => total + item.quantity, 0),
    dish_id: dish.id, dish_name: dish.name,
  }
}

export function DishCard({ dish, restaurant, cuisine }: { dish: Dish; restaurant?: string; cuisine?: string }) {
  const { cart, change, mutating } = useCart()
  const [review, setReview] = useState<RestaurantSwitch>()
  const line = cart.data?.items.find(item => item.dish_id === dish.id)
  const orderable = dish.availability.is_orderable

  async function add() {
    change.reset()
    const current = reviewCart(cart.data, dish)
    if (current) { setReview(current); return }
    try {
      await change.mutateAsync({ type: 'add', id: dish.id })
    } catch (err) {
      if (err instanceof ApiError && err.code === 'different_restaurant') {
        const current = reviewCart((await cart.refetch()).data, dish)
        if (current) { change.reset(); setReview(current) }
      }
    }
  }

  return <motion.article className="food-card" layout>
    <FoodPhoto name={dish.name} cuisine={cuisine} diet={dish.veg_type} />
    <div className="food-card-body">
      <div className="food-tags"><span className={'diet-tag ' + dish.veg_type}>{dish.veg_type === 'veg' ? 'Veg' : dish.veg_type === 'egg' ? 'Egg' : 'Non-veg'}</span>{dish.jain_friendly && <span className="diet-tag veg">Jain</span>}</div>
      <h3>{dish.name}</h3>
      <Link className="muted venue-link" to={'/restaurants/' + dish.restaurant_id}>{restaurant || 'View restaurant'}<ArrowUpRight size={14} /></Link>
      <div className="food-meta"><span><Star size={14} />{dish.rating.toFixed(1)}</span>{dish.eta_minutes !== null && <span><Clock3 size={14} />{dish.eta_minutes} min</span>}<span><Flame size={14} />{dish.spice_level}/5</span></div>
      <p className="allergens">{dish.declared_allergens === null ? 'Allergen information unavailable' : dish.declared_allergens.length ? 'Declares ' + dish.declared_allergens.map(a => a.replaceAll('_', ' ')).join(', ') : 'No allergens declared'}</p>
      <div className="food-buy"><strong>{money(dish.price_paise)}</strong>
        {!orderable ? <span className="muted">Unavailable</span> : line
          ? <Quantity line={line} busy={mutating} onChange={quantity => change.mutate({ type: 'quantity', id: line.id, quantity })} onRemove={() => change.mutate({ type: 'remove', id: line.id })} />
          : <button className="account-button add-button" type="button" disabled={mutating} aria-label={'Add ' + dish.name} onClick={() => void add()}><Plus size={15} /> Add</button>}
      </div>
      {!review && change.isError && <p role="alert" className="inline-error">{errorMessage(change.error)}</p>}
    </div>
    {review && <CartSwitchDialog review={review} restaurant={restaurant} close={() => setReview(undefined)} />}
  </motion.article>
}

export function RestaurantCard({ restaurant }: { restaurant: Restaurant }) {
  return <Link className="food-card restaurant-card" to={'/restaurants/' + restaurant.id}>
    <FoodPhoto name="" cuisine={restaurant.cuisine} venue />
    <div className="food-card-body">
      <div className="food-tags"><span className={'status-label ' + restaurant.availability.status}>{restaurant.availability.status === 'open' ? 'Open now' : restaurant.availability.status === 'closed' ? 'Closed' : 'Hours unavailable'}</span><span className="food-rating"><Star size={14} />{restaurant.rating.toFixed(1)}</span></div>
      <h3>{restaurant.name}</h3><p className="muted">{restaurant.cuisine} · {restaurant.city}</p>
      <div className="food-buy"><span>{restaurant.min_eligible_price ? 'From ' + money(Number(restaurant.min_eligible_price) * 100) : restaurant.eligible_dish_count + ' matching dishes'}</span><ArrowUpRight size={18} /></div>
    </div>
  </Link>
}
