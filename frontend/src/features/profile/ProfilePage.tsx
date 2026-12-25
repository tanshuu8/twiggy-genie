import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, X } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router'

import { errorMessage, sessionKey, useAccountSession } from '@/features/auth/session'
import { api } from '@/services/api'
import { refreshFoodQueries } from '@/components/layout/sessionData'
import { catalogueAllergens, cities, cuisines, diets, type BrowserSession, type City,
  type Cuisine, type Diet, type Profile } from '@/types/api'

const dietLabels: Record<Diet, string> = {
  veg: 'Vegetarian',
  jain: 'Jain',
  eggetarian: 'Eggetarian',
  nonveg: 'Non-vegetarian',
}

type EditorProps = { profile: Profile; identity: BrowserSession; onboarding: boolean }

function ProfileEditor({ profile, identity, onboarding }: EditorProps) {
  const client = useQueryClient()
  const navigate = useNavigate()
  const [allergens, setAllergens] = useState(profile.allergens)
  const [custom, setCustom] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)

  function toggleAllergen(value: string) {
    setAllergens(current => current.includes(value)
      ? current.filter(item => item !== value)
      : [...current, value])
    setSaved(false)
  }

  function addCustom() {
    const normalized = custom.trim().toLowerCase().replace(/\s+/g, ' ')
    if (normalized && !allergens.includes(normalized)) toggleAllergen(normalized)
    setCustom('')
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    const spice = String(fields.get('spice') ?? '')
    const additional = custom.trim()
    const payload: Profile = {
      full_name: String(fields.get('name') ?? ''),
      city: fields.get('city') as City,
      diet: fields.get('diet') as Diet,
      budget: String(fields.get('budget') ?? '') || null,
      allergens: additional ? [...allergens, additional] : allergens,
      preferred_spice_level: spice ? Number(spice) : null,
      preferred_cuisines: fields.getAll('cuisine') as Cuisine[],
    }
    setBusy(true)
    setError('')
    setSaved(false)
    try {
      const next = await api.updateProfile(payload, identity.csrf_token)
      client.setQueryData(['profile', identity.user.id], next)
      client.setQueryData<BrowserSession>(sessionKey, old =>
        old ? { ...old, user: { ...old.user, full_name: next.full_name } } : old)
      setAllergens(next.allergens)
      setCustom('')
      setSaved(true)
      void refreshFoodQueries(client, identity.user.id)
      if (onboarding) navigate('/addresses', { replace: true })
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="account-card" onSubmit={submit} aria-label="Food profile">
      <fieldset disabled={busy} className="grid gap-7">
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="account-field">
            Full name
            <input name="name" autoComplete="name" defaultValue={profile.full_name} required maxLength={100} />
          </label>
          <label className="account-field">
            City
            <select name="city" defaultValue={profile.city ?? ''} required>
              <option value="">Choose a city</option>
              {cities.map(city => <option key={city}>{city}</option>)}
            </select>
          </label>
        </div>

        <fieldset>
          <legend className="mb-3 text-sm font-semibold">Diet</legend>
          <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
            {diets.map(diet => (
              <label key={diet} className="flex cursor-pointer items-center gap-2 rounded-xl border border-border bg-background px-3 py-3 text-sm font-medium has-checked:border-orange-500 has-checked:bg-orange-50">
                <input className="accent-accent" type="radio" name="diet" value={diet} defaultChecked={profile.diet === diet} required />
                {dietLabels[diet]}
              </label>
            ))}
          </div>
        </fieldset>

        <fieldset>
          <legend className="mb-2 text-sm font-semibold">Allergens to avoid</legend>
          <div className="flex flex-wrap gap-2">
            {catalogueAllergens.map(allergen => (
              <label key={allergen} className="flex cursor-pointer items-center gap-2 rounded-full border border-border px-3 py-2 text-sm has-checked:border-orange-500 has-checked:bg-orange-50">
                <input className="accent-accent" type="checkbox" checked={allergens.includes(allergen)} onChange={() => toggleAllergen(allergen)} />
                {allergen.replace('_', ' ')}
              </label>
            ))}
            {allergens.filter(value => !catalogueAllergens.some(name => name === value)).map(value => (
              <button key={value} className="inline-flex items-center gap-2 rounded-full bg-orange-50 px-3 py-2 text-sm text-accent" type="button" onClick={() => toggleAllergen(value)} aria-label={`Remove ${value}`}>
                {value} <X size={14} aria-hidden="true" />
              </button>
            ))}
          </div>
          <div className="mt-3 flex items-end gap-2">
            <label className="account-field flex-1">
              Other allergy
              <input value={custom} onChange={event => setCustom(event.target.value)} maxLength={100} />
            </label>
            <button type="button" className="account-button secondary" onClick={addCustom} disabled={!custom.trim() || allergens.length >= 30}>
              <Plus size={16} aria-hidden="true" /> Add
            </button>
          </div>
        </fieldset>

        <div className="grid gap-4 sm:grid-cols-2">
          <label className="account-field">
            Default budget (₹)
            <input name="budget" type="number" min="0" max="9999999999.99" step="0.01" inputMode="decimal" defaultValue={profile.budget ?? ''} required />
          </label>
          <label className="account-field">
            Preferred spice level
            <select name="spice" defaultValue={profile.preferred_spice_level ?? ''}>
              <option value="">No preference</option>
              {[0, 1, 2, 3, 4, 5].map(level => <option key={level} value={level}>{level}</option>)}
            </select>
          </label>
        </div>

        <fieldset>
          <legend className="mb-2 text-sm font-semibold">Preferred cuisines</legend>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {cuisines.map(cuisine => (
              <label key={cuisine} className="flex gap-2 text-sm">
                <input className="accent-accent" type="checkbox" name="cuisine" value={cuisine} defaultChecked={profile.preferred_cuisines.includes(cuisine)} />
                {cuisine}
              </label>
            ))}
          </div>
        </fieldset>

        {error && <p role="alert" className="account-error">{error}</p>}
        {saved && <p role="status" className="text-sm text-green-800">Profile saved.</p>}
        <button type="submit" className="account-button primary justify-self-start">
          {busy ? 'Saving…' : onboarding ? 'Save and continue' : 'Save profile'}
        </button>
      </fieldset>
    </form>
  )
}

export function ProfilePage({ onboarding = false }: { onboarding?: boolean }) {
  const identity = useAccountSession()
  const query = useQuery({
    queryKey: ['profile', identity.user.id],
    queryFn: ({ signal }) => api.profile(signal),
  })

  return (
    <section>
      <h1 className="account-title">{onboarding ? 'Set up your profile' : 'Profile settings'}</h1>
      <div className="mt-6">
        {query.isPending && <p role="status">Loading profile…</p>}
        {query.isError && <p role="alert" className="account-error">{errorMessage(query.error)}</p>}
        {query.data && <ProfileEditor profile={query.data} identity={identity} onboarding={onboarding} />}
      </div>
    </section>
  )
}
