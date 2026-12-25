import { useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'framer-motion'
import { ArrowLeft, ArrowRight, Check, Drumstick, Egg, Leaf, LocateFixed, Sprout } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useAddressesData, useProfileData } from '@/components/layout/sessionData'
import { Brand, ErrorState, Loading, ThemeButton } from '@/components/ui/Shared'
import { errorMessage, useAccountSession } from '@/features/auth/session'
import { api } from '@/services/api'
import { catalogueAllergens, cities, cuisines, type AddressInput, type City, type Cuisine, type Diet } from '@/types/api'

const diets = [
  { value: 'veg', title: 'Vegetarian', detail: 'Plant-based food and dairy', icon: Leaf },
  { value: 'jain', title: 'Jain', detail: 'Dishes marked Jain-friendly', icon: Sprout },
  { value: 'eggetarian', title: 'Eggetarian', detail: 'Vegetarian dishes and eggs', icon: Egg },
  { value: 'nonveg', title: 'Non-vegetarian', detail: 'All eligible dishes', icon: Drumstick },
] as const

const steps = [
  { label: 'Delivery', title: 'Where are we delivering?', detail: 'Save a delivery address so Genie can look for food nearby.' },
  { label: 'Diet', title: 'What do you like to eat?', detail: 'Genie uses your diet to filter menus and check your cart.' },
  { label: 'Preferences', title: 'Make it yours.', detail: 'Tell Genie what to look for and what to leave out.' },
]

export function OnboardingPage() {
  const identity = useAccountSession()
  const profile = useProfileData(identity.user.id)
  const addresses = useAddressesData(identity.user.id)
  const currentAddress = addresses.data?.find(address => address.is_default) ?? addresses.data?.[0]
  const client = useQueryClient()
  const [step, setStep] = useState(0)
  const [diet, setDiet] = useState<Diet | null>(profile.data?.diet ?? null)
  const [delivery, setDelivery] = useState<AddressInput>({
    label: currentAddress?.label ?? 'Home', details: currentAddress?.details ?? '',
    city: currentAddress?.city ?? profile.data?.city ?? 'Bengaluru', postal_code: currentAddress?.postal_code ?? null,
    latitude: currentAddress?.latitude ?? null, longitude: currentAddress?.longitude ?? null, is_default: true,
  })
  const [allergens, setAllergens] = useState(profile.data?.allergens ?? [])
  const [custom, setCustom] = useState('')
  const [budget, setBudget] = useState(profile.data?.budget ?? '')
  const [spice, setSpice] = useState<number | null>(profile.data?.preferred_spice_level ?? null)
  const [favourites, setFavourites] = useState<Cuisine[]>(profile.data?.preferred_cuisines ?? [])
  const [busy, setBusy] = useState(false)
  const [locating, setLocating] = useState(false)
  const [locationNote, setLocationNote] = useState('')
  const [error, setError] = useState('')
  const current = steps[step]!

  function address<K extends keyof AddressInput>(key: K, value: AddressInput[K]) {
    setDelivery(previous => ({ ...previous, [key]: value, ...(key === 'city' ? { latitude: null, longitude: null } : {}) }))
  }

  function locate() {
    if (!navigator.geolocation) { setLocationNote('Location access is unavailable. You can continue with your address.'); return }
    setLocating(true)
    const city = delivery.city
    navigator.geolocation.getCurrentPosition(result => {
      setDelivery(previous => previous.city === city ? { ...previous, latitude: result.coords.latitude, longitude: result.coords.longitude } : previous)
      setLocating(false); setLocationNote('Location available for delivery estimates.')
    }, () => {
      setLocating(false); setLocationNote('Location access was unavailable. You can still save the address.')
    }, { timeout: 7000 })
  }

  function toggleAllergen(value: string) {
    setAllergens(previous => previous.includes(value) ? previous.filter(item => item !== value) : previous.length < 30 ? [...previous, value] : previous)
  }

  function addCustom() {
    const normalized = custom.trim().toLowerCase()
    if (normalized && !allergens.includes(normalized)) toggleAllergen(normalized)
    setCustom('')
  }

  async function advance(event: FormEvent) {
    event.preventDefault()
    setError('')
    if (step === 0 && !delivery.details.trim()) { setError('Enter your delivery address.'); return }
    if (step === 1 && !diet) { setError('Choose a dietary preference.'); return }
    if (step < 2) { setStep(step + 1); return }
    if (!diet || busy) return
    setBusy(true)
    try {
      const saved = currentAddress
        ? await api.updateAddress(currentAddress.id, delivery, identity.csrf_token)
        : await api.createAddress(delivery, identity.csrf_token)
      client.setQueryData(['addresses', identity.user.id], (addresses.data ?? []).filter(item => item.id !== saved.id).concat(saved))
      const preferences = await api.updateProfile({
        full_name: profile.data?.full_name ?? identity.user.full_name, city: delivery.city, diet,
        allergens, budget: budget === '' ? null : budget, preferred_spice_level: spice, preferred_cuisines: favourites,
      }, identity.csrf_token)
      client.setQueryData(['profile', identity.user.id], preferences)
    } catch (err) { setError(errorMessage(err)) }
    finally { setBusy(false) }
  }

  if (!profile.data || !addresses.data) return <Loading label="Loading preferences…" />
  return <main className="onboarding">
    <aside className="onboarding-aside">
      <img src="/food/indian-table.webp" alt="" />
      <div><Brand /><h2>Good food starts with your tastes.</h2></div>
    </aside>
    <div className="onboarding-main">
      <header><Brand /><ThemeButton /></header>
      <div className="onboarding-form">
        <ol className="steps" aria-label="Onboarding progress">{steps.map(({ label }, index) =>
          <li key={label} aria-current={step === index ? 'step' : undefined}><span>{index < step ? <Check size={15} /> : index + 1}</span>{label}</li>)}</ol>
        <form onSubmit={advance}>
          <AnimatePresence mode="wait" initial={false}><motion.div className="onboarding-step" key={step} initial={{ opacity: 0, x: 7 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -7 }} transition={{ duration: .18 }}>
            <h1>{current.title}</h1><p className="muted">{current.detail}</p>
            {step === 0 && <fieldset className="form-grid" disabled={busy}>
              <label className="account-field">City<select aria-label="City" value={delivery.city} onChange={event => address('city', event.target.value as City)}>{cities.map(city => <option key={city}>{city}</option>)}</select></label>
              <label className="account-field">Delivery address<textarea value={delivery.details} onChange={event => address('details', event.target.value)} rows={3} maxLength={500} required placeholder="Street, building, apartment or landmark" /></label>
              <div className="form-pair"><label className="account-field">Address label<input value={delivery.label} maxLength={60} required onChange={event => address('label', event.target.value)} /></label>
                <label className="account-field">PIN code <span className="muted">Optional</span><input value={delivery.postal_code ?? ''} inputMode="numeric" pattern="[0-9]{6}" maxLength={6} onChange={event => address('postal_code', event.target.value || null)} /></label></div>
              <button type="button" className="account-button secondary self-start" disabled={locating} onClick={locate}><LocateFixed size={17} />{locating ? 'Finding your location…' : 'Use current location'}</button>
              {locationNote && <p className="muted" role="status">{locationNote}</p>}
            </fieldset>}
            {step === 1 && <div className="diet-grid" role="group" aria-label="Dietary preference">{diets.map(({ value, title, detail, icon: Icon }) =>
              <button type="button" className="diet-choice" aria-pressed={diet === value} key={value} onClick={() => setDiet(value)}>
                <Icon size={22} /><strong>{title}</strong><small>{detail}</small>
              </button>)}</div>}
            {step === 2 && <fieldset className="form-grid" disabled={busy}>
              <div><h2>Allergens to avoid</h2><div className="chips">{Array.from(new Set([...catalogueAllergens, ...allergens])).map(item =>
                <button type="button" className="chip" key={item} aria-pressed={allergens.includes(item)} onClick={() => toggleAllergen(item)}>{item.replaceAll('_', ' ')}</button>)}</div>
                <div className="custom-allergen"><input className="account-input" aria-label="Custom allergen" placeholder="Add an allergen" maxLength={100} value={custom} onChange={event => setCustom(event.target.value)} onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); addCustom() } }} />
                  <button className="account-button secondary" type="button" onClick={addCustom} disabled={!custom.trim()}>Add</button></div></div>
              <div><h2>Default budget</h2><div className="form-pair"><input type="range" min="0" max="5000" step="50" aria-label="Budget slider in rupees" value={Math.min(5000, Number(budget || 500))} onChange={event => setBudget(event.target.value)} />
                <label className="account-field">Budget (₹)<input type="number" min="0" max="9999999999" step="0.01" placeholder="Optional" value={budget} onChange={event => setBudget(event.target.value)} /></label></div></div>
              <label className="account-field">Spice preference<select value={spice ?? ''} onChange={event => setSpice(event.target.value ? Number(event.target.value) : null)}><option value="">No preference</option>{[0, 1, 2, 3, 4, 5].map(level => <option key={level} value={level}>{level}/5</option>)}</select></label>
              <div><h2>Favourite cuisines</h2><div className="chips">{cuisines.map(cuisine => <button type="button" key={cuisine} className="chip" aria-pressed={favourites.includes(cuisine)} onClick={() => setFavourites(previous => previous.includes(cuisine) ? previous.filter(item => item !== cuisine) : [...previous, cuisine])}>{cuisine}</button>)}</div></div>
            </fieldset>}
          </motion.div></AnimatePresence>
          {error && <ErrorState message={error} />}
          <footer className="onboarding-actions">{step > 0 && <button type="button" className="account-button secondary" disabled={busy} onClick={() => { setStep(step - 1); setError('') }}><ArrowLeft size={17} /> Back</button>}
            <button type="submit" className="account-button primary" disabled={busy || locating}>{busy ? 'Saving…' : step === 2 ? 'Finish setup' : 'Continue'}<ArrowRight size={17} /></button></footer>
        </form>
      </div>
    </div>
  </main>
}
