import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, ArrowRight, ChevronLeft, ChevronRight, Search, SlidersHorizontal, Star } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router'
import { useDelivery } from '@/components/layout/sessionData'
import { EmptyState, ErrorState } from '@/components/ui/Shared'
import { errorMessage, useAccountSession } from '@/features/auth/session'
import { FoodPhoto } from '@/features/cart/CartUI'
import { DishCard, RestaurantCard } from '@/features/catalog/FoodCards'
import { api } from '@/services/api'
import { cuisines, type Cuisine, type Diet } from '@/types/api'
import type { CatalogueFilters } from '@/types/commerce'

const dietLabels: Record<Diet, string> = { veg: 'Vegetarian', jain: 'Jain', eggetarian: 'Eggetarian', nonveg: 'Non-vegetarian' }

function useDebounced(value: string) {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value.trim()), 260)
    return () => window.clearTimeout(timer)
  }, [value])
  return debounced
}

export function PageButtons({ page, total, change }: { page: number; total: number; change: (next: number) => void }) {
  if (total <= 1) return null
  return <nav className="pagination" aria-label="Pagination">
    <button className="icon-button" disabled={page <= 1} onClick={() => change(page - 1)} aria-label="Previous page"><ChevronLeft size={19} /></button>
    <span>{page} of {total}</span>
    <button className="icon-button" disabled={page >= total} onClick={() => change(page + 1)} aria-label="Next page"><ChevronRight size={19} /></button>
  </nav>
}

function Skeletons() {
  return <div className="food-grid" role="status" aria-label="Loading catalogue">{[1, 2, 3, 4].map(i => <div className="food-skeleton" key={i} />)}</div>
}

export function ExplorePage() {
  const { user } = useAccountSession()
  const address = useDelivery()
  const [search, setSearch] = useState('')
  const [editing, setEditing] = useState(false)
  const [mode, setMode] = useState<'restaurants' | 'dishes'>('restaurants')
  const [filters, setFilters] = useState<CatalogueFilters>({})
  const [showFilters, setShowFilters] = useState(false)
  const q = useDebounced(search)
  const page = filters.page ?? 1
  const params: CatalogueFilters = { ...filters, q: q || undefined, page_size: 12, address_id: address?.id }
  const restaurants = useQuery({
    queryKey: ['restaurants', user.id, params],
    queryFn: ({ signal }) => api.restaurants(params, signal), enabled: mode === 'restaurants',
  })
  const dishes = useQuery({
    queryKey: ['dishes', user.id, params],
    queryFn: ({ signal }) => params.open_now === false || !params.open_now && !q
      ? api.dishes(params, signal) : params.open_now === undefined
        ? api.dishes({ sort_by: 'relevance', ...params }, signal)
        : api.search({ sort_by: 'relevance', ...params }, signal),
    enabled: mode === 'dishes',
  })
  const suggestions = useQuery({
    queryKey: ['suggestions', user.id, q, address?.id],
    queryFn: ({ signal }) => api.suggestions({ q, address_id: address?.id, page_size: 5 }, signal),
    enabled: editing && q.length >= 2,
  })
  const active = mode === 'restaurants' ? restaurants : dishes

  function filter<K extends keyof CatalogueFilters>(key: K, value: CatalogueFilters[K]) {
    setFilters(prev => ({ ...prev, [key]: value, ...(key === 'page' ? {} : { page: 1 }) }))
  }

  function searchFor(value: string) {
    setSearch(value); filter('page', 1)
    if (value.trim()) setMode('dishes')
  }

  return <section className="content-page explore-page">
    <header className="page-title"><h1>Explore nearby</h1><p>Find restaurants and dishes around {address?.city || 'your delivery address'}.</p></header>
    <div className="search-row">
      <div className="catalog-search" onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setEditing(false) }}>
        <Search size={21} /><input aria-label="Search restaurants and dishes" placeholder="Search for a dish, restaurant or cuisine" maxLength={100} value={search} onFocus={() => setEditing(true)}
          onChange={event => searchFor(event.target.value)} onKeyDown={event => { if (event.key === 'Escape' || event.key === 'Enter') setEditing(false) }} />
        {editing && q.length >= 2 && suggestions.data?.items.length ? <ul className="search-suggestions glass" aria-label="Suggested dishes">
          {suggestions.data.items.map(dish => <li key={dish.id}><button type="button" onClick={() => { searchFor(dish.name); setEditing(false) }}><Search size={15} />{dish.name}</button></li>)}
        </ul> : null}
      </div>
      <button className="account-button secondary filter-toggle" type="button" aria-expanded={showFilters} onClick={() => setShowFilters(!showFilters)}><SlidersHorizontal size={17} /> Filters</button>
    </div>
    <div className="category-row" aria-label="Cuisines"><button className="chip" aria-pressed={!filters.cuisine} onClick={() => filter('cuisine', undefined)}>All cuisines</button>
      {cuisines.map(cuisine => <button key={cuisine} className="chip" aria-pressed={filters.cuisine === cuisine} onClick={() => filter('cuisine', cuisine as Cuisine)}>{cuisine}</button>)}</div>
    {showFilters && <div className="filter-panel account-card">
      <label className="account-field">Diet<select value={filters.diet ?? ''} onChange={event => filter('diet', (event.target.value || undefined) as Diet | undefined)}><option value="">Profile preference</option>{Object.entries(dietLabels).map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label>
      <label className="account-field">Max price (₹)<input type="number" min="0" value={filters.max_price ?? ''} onChange={event => filter('max_price', event.target.value ? Math.max(0, Number(event.target.value)) : undefined)} placeholder="Any" /></label>
      <label className="account-field">Min rating<select value={filters.min_rating ?? ''} onChange={event => filter('min_rating', event.target.value ? Number(event.target.value) : undefined)}><option value="">Any rating</option><option value="3">3+</option><option value="4">4+</option><option value="4.5">4.5+</option></select></label>
      <label className="account-field">Delivery time<select value={filters.max_eta_minutes ?? ''} onChange={event => filter('max_eta_minutes', event.target.value ? Number(event.target.value) : undefined)}><option value="">Any time</option><option value="20">Within 20 min</option><option value="30">Within 30 min</option><option value="45">Within 45 min</option></select></label>
      <label className="account-field">Max spice<select value={filters.max_spice ?? ''} onChange={event => filter('max_spice', event.target.value ? Number(event.target.value) : undefined)}><option value="">Any spice level</option>{[0, 1, 2, 3, 4, 5].map(level => <option key={level} value={level}>{level}/5</option>)}</select></label>
      <label className="account-field">Availability<select value={String(filters.open_now ?? '')} onChange={event => filter('open_now', event.target.value ? event.target.value === 'true' : undefined)}><option value="">All restaurants</option><option value="true">Open now</option><option value="false">Unavailable</option></select></label>
      <button className="text-action" onClick={() => { setFilters({}); setSearch('') }}>Clear filters</button>
    </div>}
    <div className="catalog-toolbar"><div className="segmented" aria-label="Result type">
      <button aria-pressed={mode === 'restaurants'} onClick={() => { setMode('restaurants'); filter('page', 1) }}>Restaurants</button>
      <button aria-pressed={mode === 'dishes'} onClick={() => { setMode('dishes'); filter('page', 1) }}>Dishes</button>
    </div><label className="sort-label">Sort by<select className="account-input" value={filters.sort_by ?? ''} onChange={event => filter('sort_by', (event.target.value || undefined) as CatalogueFilters['sort_by'])}>
      <option value="">Recommended</option><option value="rating_desc">Top rated</option><option value="price_asc">Lowest price</option><option value="eta_asc">Fastest delivery</option>
    </select></label></div>
    {active.isPending && <Skeletons />}
    {active.isError && <ErrorState message={errorMessage(active.error)} retry={() => void active.refetch()} />}
    {active.data?.total === 0 && <EmptyState title="No matches found" detail="Try a different search or broaden your filters." />}
    {active.data?.items.length ? <>
      <p className="result-count">{active.data.total} {mode === 'restaurants' ? 'restaurants' : 'dishes'}</p>
      <div className="food-grid">{mode === 'restaurants'
        ? restaurants.data?.items.map(restaurant => <RestaurantCard key={restaurant.id} restaurant={restaurant} />)
        : dishes.data?.items.map(dish => <DishCard key={dish.id} dish={dish} />)}</div>
      <PageButtons page={page} total={active.data.total_pages} change={next => filter('page', next)} />
    </> : null}
  </section>
}

export function RestaurantPage() {
  const { restaurantId = '' } = useParams()
  const { user } = useAccountSession()
  const address = useDelivery()
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const q = useDebounced(search)
  const venue = useQuery({
    queryKey: ['restaurant', user.id, restaurantId, address?.id],
    queryFn: ({ signal }) => api.restaurant(restaurantId, { address_id: address?.id }, signal),
  })
  const menu = useQuery({
    queryKey: ['menu', user.id, restaurantId, address?.id, q, page],
    queryFn: ({ signal }) => api.menu(restaurantId, { address_id: address?.id, q: q || undefined, page, page_size: 12 }, signal),
    enabled: Boolean(venue.data),
  })
  const data = venue.data
  return <section className="content-page">
    <Link className="back-link" to="/explore"><ArrowLeft size={17} /> Explore</Link>
    {venue.isPending && <Skeletons />}{venue.isError && <ErrorState message={errorMessage(venue.error)} retry={() => void venue.refetch()} />}
    {data && <>
      <div className="restaurant-hero">
        <FoodPhoto cuisine={data.cuisine} name={data.matching_dish?.name ?? ''} diet={data.matching_dish?.veg_type} venue />
        <div><div className="food-tags"><span className={'status-label ' + data.availability.status}>{data.availability.is_orderable ? 'Open now' : data.availability.status === 'closed' ? 'Closed' : 'Hours unavailable'}</span><span className="food-rating"><Star size={15} />{data.rating.toFixed(1)}</span></div>
          <h1>{data.name}</h1><p>{data.cuisine} · {data.city}{data.matching_dish?.eta_minutes != null ? ' · ' + data.matching_dish.eta_minutes + ' min' : ''}</p></div>
      </div>
      {!data.availability.is_orderable && <ErrorState message="This restaurant is currently unavailable for orders. You can still browse its menu." />}
      <div className="menu-heading"><h2>Menu</h2><div className="catalog-search"><Search size={19} /><input aria-label="Search this menu" placeholder="Find a dish" maxLength={100} value={search} onChange={event => { setSearch(event.target.value); setPage(1) }} /></div></div>
      {menu.isPending && <Skeletons />}{menu.isError && <ErrorState message={errorMessage(menu.error)} retry={() => void menu.refetch()} />}
      {menu.data?.total === 0 && <EmptyState title="No matching dishes" detail="Try different search terms." />}
      <div className="food-grid">{menu.data?.items.map(dish => <DishCard key={dish.id} dish={dish} restaurant={data.name} cuisine={data.cuisine} />)}</div>
      <PageButtons page={page} total={menu.data?.total_pages ?? 0} change={setPage} />
      <Link className="text-action browse-link" to="/explore">Browse more restaurants<ArrowRight size={16} /></Link>
    </>}
  </section>
}
