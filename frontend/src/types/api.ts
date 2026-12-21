export interface HealthResponse {
  status: 'ok'
}

export const cities = ['Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune'] as const
export const diets = ['veg', 'jain', 'eggetarian', 'nonveg'] as const
export const cuisines = [
  'Biryani', 'Chinese', 'Desserts', 'Healthy', 'North Indian', 'Seafood', 'South Indian', 'Street Food',
] as const
export const catalogueAllergens = ['dairy', 'egg', 'gluten', 'peanut', 'shellfish', 'soy', 'tree_nut'] as const

export type City = typeof cities[number]
export type Diet = typeof diets[number]
export type Cuisine = typeof cuisines[number]

export interface PublicUser {
  id: string
  email: string | null
  full_name: string
  account_type: 'regular' | 'evaluation'
}

export interface BrowserSession {
  user: PublicUser
  csrf_token: string
}

export interface Credentials {
  email: string
  password: string
}

export interface Profile {
  full_name: string
  city: City | null
  diet: Diet | null
  allergens: string[]
  budget: string | null
  preferred_spice_level: number | null
  preferred_cuisines: Cuisine[]
}

export interface AddressInput {
  label: string
  details: string
  city: City
  postal_code: string | null
  latitude: number | null
  longitude: number | null
  is_default: boolean
}

export interface Address extends AddressInput {
  id: string
  coordinate_source: 'manual' | 'evaluation_city_reference' | null
  created_at: string
  updated_at: string
}

export interface TokenMetadata {
  id: string
  prefix: string
  label: string
  purpose: 'mcp' | 'evaluation'
  created_at: string
  expires_at: string
  revoked_at: string | null
  last_used_at: string | null
}

export interface CreatedToken {
  token: string
  metadata: TokenMetadata
}
