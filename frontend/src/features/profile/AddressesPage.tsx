import { useQuery, useQueryClient } from '@tanstack/react-query'
import { LocateFixed, MapPin, Plus } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router'

import { refreshFoodQueries } from '@/components/layout/sessionData'
import { errorMessage, useAccountSession } from '@/features/auth/session'
import { api } from '@/services/api'
import { cities, type Address, type AddressInput, type City } from '@/types/api'

function AddressForm({ address, first, onSave, onCancel }: {
  address: Address | null
  first: boolean
  onSave: (data: AddressInput) => Promise<void>
  onCancel: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [coordinates, setCoordinates] = useState({
    latitude: String(address?.latitude ?? ''), longitude: String(address?.longitude ?? ''),
  })
  const [locating, setLocating] = useState(false)
  const [locationNote, setLocationNote] = useState('')

  function locate() {
    if (!navigator.geolocation) {
      setLocationNote('Location access is unavailable. Enter coordinates manually if you have them.')
      return
    }
    setLocating(true)
    setLocationNote('')
    navigator.geolocation.getCurrentPosition(({ coords }) => {
      setCoordinates({ latitude: String(coords.latitude), longitude: String(coords.longitude) })
      setLocating(false)
      setLocationNote('Location added. Save the address to update your delivery estimate.')
    }, () => {
      setLocating(false)
      setLocationNote('Location access failed. Check browser permissions or enter coordinates manually.')
    }, { timeout: 7000 })
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    const read = (name: string) => String(fields.get(name) ?? '').trim()
    const latitude = read('latitude')
    const longitude = read('longitude')
    if (Boolean(latitude) !== Boolean(longitude)) {
      setError('Enter both coordinates or leave both blank.')
      return
    }
    setError('')
    setBusy(true)
    try {
      await onSave({
        label: read('label'),
        details: read('details'),
        city: read('city') as City,
        postal_code: read('postalCode') || null,
        latitude: latitude ? Number(latitude) : null,
        longitude: longitude ? Number(longitude) : null,
        is_default: fields.has('default'),
      })
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="account-card" onSubmit={submit} aria-label={address ? 'Edit address' : 'New address'}>
      <h2 className="mb-4 text-lg font-semibold">{address ? 'Edit address' : 'New address'}</h2>
      <fieldset className="grid gap-4" disabled={busy}>
        <label className="account-field">
          Address label
          <input name="label" defaultValue={address?.label} placeholder="Home" maxLength={60} required />
        </label>
        <label className="account-field">
          Address details
          <textarea name="details" defaultValue={address?.details} autoComplete="street-address" maxLength={500} rows={3} required />
        </label>
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="account-field">
            City
            <select name="city" aria-label="City" required defaultValue={address?.city ?? ''} disabled={locating}
              onChange={() => { setCoordinates({ latitude: '', longitude: '' }); setLocationNote('') }}>
              <option value="">Choose a city</option>
              {cities.map(city => <option key={city}>{city}</option>)}
            </select>
          </label>
          <label className="account-field">
            Postal code (optional)
            <input name="postalCode" defaultValue={address?.postal_code ?? ''} inputMode="numeric" pattern="[0-9]{6}" maxLength={6} autoComplete="postal-code" />
          </label>
        </div>
        <div className="location-editor">
          <p className="text-sm text-muted">At this delivery address, use your current location to enable an estimate.</p>
          <button className="account-button secondary" type="button" disabled={locating} onClick={locate}>
            <LocateFixed size={17} /> {locating ? 'Finding location…' : 'Use current location'}
          </button>
          {locationNote && <p role="status" className="text-sm text-muted">{locationNote}</p>}
          <details>
            <summary>Enter coordinates manually</summary>
            <div className="grid gap-4 sm:grid-cols-2">
              <label className="account-field">Latitude<input name="latitude" type="number" min="-90" max="90" step="any" value={coordinates.latitude} onChange={event => setCoordinates(previous => ({ ...previous, latitude: event.target.value }))} /></label>
              <label className="account-field">Longitude<input name="longitude" type="number" min="-180" max="180" step="any" value={coordinates.longitude} onChange={event => setCoordinates(previous => ({ ...previous, longitude: event.target.value }))} /></label>
            </div>
          </details>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" className="accent-accent" name="default" defaultChecked={address?.is_default ?? first} />
          Set as default address
        </label>
        {error && <p role="alert" className="account-error">{error}</p>}
        <div className="flex flex-wrap gap-2">
          <button className="account-button primary" type="submit" disabled={locating}>{busy ? 'Saving…' : 'Save address'}</button>
          <button className="account-button secondary" type="button" onClick={onCancel}>Cancel</button>
        </div>
      </fieldset>
    </form>
  )
}

export function AddressesPage() {
  const identity = useAccountSession()
  const client = useQueryClient()
  const key = ['addresses', identity.user.id]
  const query = useQuery({ queryKey: key, queryFn: ({ signal }) => api.addresses(signal) })
  const [params, setParams] = useSearchParams()
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [removing, setRemoving] = useState<string | null>(null)
  const list = query.data ?? []
  const selected = params.has('new') ? null : list.find(address => address.id === params.get('edit'))

  async function save(data: AddressInput) {
    if (selected) await api.updateAddress(selected.id, data, identity.csrf_token)
    else await api.createAddress(data, identity.csrf_token)
    setParams({})
    setNotice('Address saved.')
    await Promise.all([
      client.invalidateQueries({ queryKey: key }),
      refreshFoodQueries(client, identity.user.id),
    ])
  }

  async function remove(address: Address) {
    if (!window.confirm(`Delete the address “${address.label}”?`)) return
    setRemoving(address.id)
    setError('')
    setNotice('')
    try {
      await api.deleteAddress(address.id, identity.csrf_token)
      await client.invalidateQueries({ queryKey: key })
      await refreshFoodQueries(client, identity.user.id)
      setNotice('Address deleted.')
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setRemoving(null)
    }
  }

  return (
    <section>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="account-title">Delivery addresses</h1>
        <button className="account-button primary" type="button" onClick={() => { setNotice(''); setParams({ new: '1' }) }}>
          <Plus size={16} aria-hidden="true" /> Add address
        </button>
      </div>
      <div className="mt-6 grid gap-4">
        {query.isPending && <p role="status">Loading addresses…</p>}
        {(error || query.isError) && <p role="alert" className="account-error">{error || errorMessage(query.error)}</p>}
        {notice && <p role="status" className="text-sm text-green-800">{notice}</p>}
        {selected !== undefined ? (
          <AddressForm key={selected?.id ?? 'new'} first={!list.length} address={selected} onSave={save} onCancel={() => setParams({})} />
        ) : query.data?.length === 0 ? (
          <p className="account-card text-muted">You haven’t saved an address yet.</p>
        ) : null}
        {list.map(address => (
          <article className="account-card" key={address.id}>
            <div className="flex items-center gap-2 break-words">
              <MapPin aria-hidden="true" className="shrink-0 text-accent" size={18} />
              <h2 className="font-semibold">{address.label}</h2>
              {address.is_default && <span className="rounded-full bg-orange-50 px-2.5 py-1 text-xs font-semibold text-accent">Default</span>}
            </div>
            <p className="mt-2 whitespace-pre-wrap break-words text-muted">{address.details}</p>
            <p className="mt-1 text-sm text-muted">{address.city}{address.postal_code && ` · ${address.postal_code}`}</p>
            <div className="mt-4 flex items-center gap-2">
              <button className="account-button secondary" type="button" onClick={() => { setNotice(''); setParams({ edit: address.id }) }} aria-label={`Edit ${address.label}`}>Edit</button>
              <button className="account-button secondary" type="button" onClick={() => void remove(address)} disabled={removing !== null} aria-label={`Delete ${address.label}`}>
                {removing === address.id ? 'Deleting…' : 'Delete'}
              </button>
            </div>
          </article>
        ))}
      </div>
    </section>
  )
}
