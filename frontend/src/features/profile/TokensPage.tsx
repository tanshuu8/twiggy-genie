import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Copy, KeyRound, X } from 'lucide-react'
import { useState, type FormEvent } from 'react'

import { errorMessage, useAccountSession } from '@/features/auth/session'
import { api, apiUrl } from '@/services/api'
import type { TokenMetadata } from '@/types/api'

function tokenStatus(token: TokenMetadata) {
  if (token.revoked_at) return 'Revoked'
  return Date.parse(token.expires_at) <= Date.now() ? 'Expired' : 'Active'
}

export function TokensPage() {
  const identity = useAccountSession()
  const client = useQueryClient()
  const key = ['mcp-tokens', identity.user.id]
  const query = useQuery({ queryKey: key, queryFn: ({ signal }) => api.tokens(signal) })
  // Keep the one-time value inside this page. Never put it in the query cache.
  const [oneTimeToken, setOneTimeToken] = useState<string | null>(null)
  const [copyStatus, setCopyStatus] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [revoking, setRevoking] = useState<string | null>(null)

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const label = String(new FormData(form).get('label') ?? '').trim()
    if (!label) {
      setError('Enter a name for this token.')
      return
    }
    setError('')
    setCopyStatus('')
    setOneTimeToken(null)
    setBusy(true)
    try {
      const created = await api.createToken(label, identity.csrf_token)
      setOneTimeToken(created.token)
      form.reset()
      await client.invalidateQueries({ queryKey: key })
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  async function copy() {
    if (!oneTimeToken) return
    try {
      await navigator.clipboard.writeText(oneTimeToken)
      setCopyStatus('Token copied.')
    } catch {
      setCopyStatus('Clipboard access is unavailable. Select and copy the token manually.')
    }
  }

  async function revoke(token: TokenMetadata) {
    if (!window.confirm(`Revoke “${token.label}”? Clients using this token will lose access.`)) return
    setError('')
    setRevoking(token.id)
    try {
      await api.revokeToken(token.id, identity.csrf_token)
      if (oneTimeToken?.startsWith(token.prefix)) {
        setOneTimeToken(null)
        setCopyStatus('')
      }
      await client.invalidateQueries({ queryKey: key })
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setRevoking(null)
    }
  }

  return (
    <section>
      <h1 className="account-title">MCP integration</h1>
      <p className="mt-2 text-muted">Connect an MCP client using Streamable HTTP.</p>
      <div className="account-card mt-6">
        <h2>Connection settings</h2>
        <p className="mt-2 break-all font-mono text-sm">{apiUrl}/mcp</p>
        <p className="mt-2 text-sm text-muted">Create a token, then set your client's Authorization header to Bearer followed by your token.</p>
      </div>
      <form className="account-card mt-6" onSubmit={create} aria-label="Create token">
        <fieldset className="flex flex-wrap items-end gap-3" disabled={busy}>
          <label className="account-field min-w-44 flex-1">
            Token name
            <input name="label" placeholder="Desktop client" maxLength={80} required />
          </label>
          <button type="submit" className="account-button primary">
            <KeyRound size={16} aria-hidden="true" /> {busy ? 'Creating…' : 'Create token'}
          </button>
        </fieldset>
      </form>
      {oneTimeToken && (
        <div className="account-card mt-4 border-orange-300 bg-orange-50">
          <div className="flex items-center justify-between gap-3">
            <h2 className="font-semibold">Copy your token now</h2>
            <button className="account-button secondary" type="button" aria-label="Dismiss token" onClick={() => { setOneTimeToken(null); setCopyStatus('') }}>
              <X size={16} aria-hidden="true" />
            </button>
          </div>
          <p className="mt-2 text-sm text-muted">The full token is shown only once. Keep it private.</p>
          <input
            className="account-input mt-3 w-full font-mono text-sm"
            aria-label="One-time bearer token"
            autoComplete="off"
            spellCheck={false}
            readOnly
            value={oneTimeToken}
          />
          <button className="account-button secondary mt-3" type="button" onClick={() => void copy()}>
            <Copy size={16} aria-hidden="true" /> Copy token
          </button>
          {copyStatus && <p role="status" className="mt-2 text-sm text-muted">{copyStatus}</p>}
        </div>
      )}
      <div className="mt-6 grid gap-3">
        {(error || query.isError) && <p className="account-error" role="alert">{error || errorMessage(query.error)}</p>}
        {query.isPending && <p role="status">Loading tokens…</p>}
        {query.data?.length === 0 && <p className="account-card text-muted">You haven’t created a token yet.</p>}
        {query.data?.map(token => {
          const status = tokenStatus(token)
          return (
            <article className="account-card flex flex-wrap items-center justify-between gap-4" key={token.id}>
              <div>
                <h2 className="break-words font-semibold">{token.label}</h2>
                <p className="mt-1 font-mono text-sm text-muted">{token.prefix}••••••</p>
                <p className="mt-1 text-sm text-muted">{status} · Expires {new Date(token.expires_at).toLocaleDateString()}</p>
              </div>
              {status === 'Active' && (
                <button className="account-button secondary" type="button" disabled={revoking !== null} onClick={() => void revoke(token)} aria-label={`Revoke ${token.label}`}>
                  {revoking === token.id ? 'Revoking…' : 'Revoke'}
                </button>
              )}
            </article>
          )
        })}
      </div>
    </section>
  )
}
