import type { Cuisine, Diet } from '@/types/api'

export interface Page<T> {
  items: T[]
  page: number
  page_size: number
  total: number
  total_pages: number
}

export type AvailabilityStatus = 'open' | 'closed' | 'unknown'
export interface Availability {
  status: AvailabilityStatus
  is_orderable: boolean
  opens_at: string | null
  closes_at: string | null
}

export interface Dish {
  id: string
  restaurant_id: string
  name: string
  veg_type: 'veg' | 'egg' | 'nonveg'
  jain_friendly: boolean
  spice_level: number
  price_paise: number
  rating: number
  declared_allergens: string[] | null
  eta_minutes: number | null
  availability: Availability
}

export interface Restaurant {
  id: string
  name: string
  city: string
  cuisine: Cuisine
  rating: number
  availability: Availability
  eligible_dish_count: number
  min_eligible_price: string | null
  matching_dish: Dish | null
}

export interface CatalogueFilters {
  q?: string
  cuisine?: Cuisine
  diet?: Diet
  max_price?: number
  min_rating?: number
  max_spice?: number
  max_eta_minutes?: number
  open_now?: boolean
  sort_by?: 'rating_desc' | 'price_asc' | 'eta_asc' | 'relevance'
  page?: number
  page_size?: number
  address_id?: string
}

export interface Recommendation {
  dish: Dish
  restaurant_name: string
  cuisine: Cuisine
  reasons: string[]
}

export type MealPeriod = 'breakfast' | 'lunch' | 'evening_snacks' | 'dinner' | 'late_night'
export interface RecommendationPage extends Page<Recommendation> {
  period: MealPeriod
}

export interface Pricing {
  subtotal_paise: number
  delivery_paise: number
  additional_paise: number
  total_paise: number
}

export interface Budget {
  status: 'within_budget' | 'over_budget' | 'not_set'
  budget_paise: number | null
  remaining_paise: number | null
}

export interface Constraints {
  diet?: Diet | null
  exclude_allergens?: string[]
  item_budget?: SpendingLimit | null
  order_budget?: SpendingLimit | null
}

interface SpendingLimit {
  limit_paise: number
  comparison: 'under' | 'up_to'
}

export interface RestaurantSwitch {
  dish_id: string
  dish_name: string
  cart_id: string
  cart_version: number
  restaurant_name: string
  item_count: number
  quantity?: number
  constraints?: Constraints
  address_id?: string
}

export interface CartLine {
  id: string
  dish_id: string
  name: string
  quantity: number
  unit_price_paise: number
  line_total_paise: number
}

export interface Destination {
  id?: string
  label?: string
  details?: string
  city: string
  postal_code?: string | null
}

export interface Cart {
  id: string | null
  version: number
  restaurant: { id: string; name: string; city: string; availability: AvailabilityStatus } | null
  items: CartLine[]
  pricing: Pricing
  budget: Budget
  eta_minutes: number | null
  constraints: Constraints
}

export interface Preview {
  cart_version: number
  restaurant: NonNullable<Cart['restaurant']>
  items: CartLine[]
  pricing: Pricing
  budget: Budget
  delivery_address: Destination
  eta_minutes: number | null
  expires_at: string
  additional_confirmation_required: boolean
  constraints: Constraints
}

export interface PrivatePreview extends Preview {
  confirmation_id: string
}

export type OrderStatus = 'PLACED' | 'ACCEPTED' | 'PREPARING' | 'OUT_FOR_DELIVERY' | 'DELIVERED' | 'CANCELLED'
export interface Order {
  id: string
  status: OrderStatus
  placed_at: string
  restaurant: { id: string; name: string }
  items: CartLine[]
  delivery_address: Destination
  pricing: Pricing
  budget: Budget
  eta_minutes: number | null
}

export interface Tracking {
  order_id: string
  status: OrderStatus
  simulated: true
  next_transition_at: string | null
  events: { id: number; status: OrderStatus; occurred_at: string }[]
}
