import { motion, useReducedMotion } from 'framer-motion'
import { Mic, Square } from 'lucide-react'
import { useEffect, useState } from 'react'
import { ErrorState, Modal } from '@/components/ui/Shared'
import { useCart } from '@/features/cart/useCart'
import { money } from '@/lib/presentation'
import type { Preview } from '@/types/commerce'
import type { useVoice } from './useVoice'

const labels = { idle: 'Ready to listen', requesting: 'Waiting for microphone access…',
  listening: 'Listening…', transcribing: 'Finishing transcription…', error: 'Voice input needs attention' }

export function VoicePanel({ voice, close, send, pending, preview, busy, readQuote }: {
  voice: ReturnType<typeof useVoice>; close: () => void; send: (message: string) => void
  pending: boolean; preview?: Preview; busy: boolean; readQuote: () => void
}) {
  const reduceMotion = useReducedMotion()
  const { cart } = useCart()
  const [clock, setClock] = useState(Date.now)
  const deadline = preview ? Date.parse(preview.expires_at) : 0
  useEffect(() => {
    if (!pending || !deadline) return
    const timer = window.setTimeout(() => setClock(Date.now()), Math.max(0, deadline - Date.now()) + 1)
    return () => window.clearTimeout(timer)
  }, [pending, deadline])
  const stale = pending && (!preview || deadline <= clock || Boolean(cart.data && (
    cart.data.version !== preview.cart_version || cart.data.restaurant?.id !== preview.restaurant.id
  )))
  const recording = voice.state === 'requesting' || voice.state === 'listening' || voice.state === 'transcribing'
  return <Modal title="Voice with Genie" onClose={close} sheet>
    <div className="voice-panel">
      <p className="muted">English (India), with English (US) fallback. Your browser may send audio to its speech recognition service. Twiggy Genie receives the transcript you submit.</p>
      {voice.supported ? <>
        <div className="voice-capture">
          <motion.button type="button" className="account-button primary voice-mic" disabled={busy || voice.state === 'transcribing'}
            aria-label={recording ? 'Stop listening' : 'Start listening'}
            animate={voice.state === 'listening' && !reduceMotion ? { scale: [1, 1.08, 1] } : { scale: 1 }}
            transition={{ duration: 1.5, repeat: voice.state === 'listening' && !reduceMotion ? Infinity : 0 }}
            onClick={() => recording ? voice.stopCapture() : voice.start()}>
            {recording ? <Square size={23} /> : <Mic size={25} />}
          </motion.button>
          <div role="status">{pending && voice.state === 'idle' ? 'Awaiting order approval' : labels[voice.state]}</div>
        </div>
        {voice.interim && <p className="muted" aria-live="polite">{voice.interim}</p>}
        <label className="account-field">Review transcript
          <textarea rows={3} maxLength={2000} disabled={recording} value={voice.transcript}
            onChange={event => voice.setTranscript(event.target.value)} />
        </label>
        {voice.captureError && <ErrorState message={voice.captureError} />}
        {pending && preview && <section className="voice-quote" aria-label="Order preview">
          <strong>{preview.restaurant.name}</strong>
          <ul className="quote-lines">{preview.items.map(item => <li key={item.id}>
            <span>{item.quantity} × {item.name}</span><strong>{money(item.line_total_paise)}</strong>
          </li>)}</ul>
          <div><strong>Total</strong><strong>{money(preview.pricing.total_paise)}</strong></div>
        </section>}
        {pending && preview && !stale && voice.voice && !voice.muted &&
          <button className="account-button secondary" type="button" disabled={recording} onClick={readQuote}>Read order summary</button>}
        {stale && <ErrorState message="This order preview is no longer current. Return to chat and refresh it before approving." />}
        {pending && !voice.confident && voice.transcript.trim() &&
          <ErrorState message="For checkout, try speaking again or use the visual order review. This transcript cannot approve an order." />}
      </> : <ErrorState message="Speech recognition is unavailable in this browser. You can still order by typing." />}
      {voice.voices.length > 1 && <label className="account-field">Playback voice
        <select value={voice.voice?.voiceURI ?? ''} onChange={event => voice.setSelected(event.target.value)}>
          {voice.voices.map(option => <option key={option.voiceURI} value={option.voiceURI}>{option.name} ({option.lang})</option>)}
        </select>
      </label>}
      {voice.voice && <label className="voice-setting"><input type="checkbox" checked={voice.automatic}
        onChange={event => voice.setAutomatic(event.target.checked)} /> Speak responses to voice messages</label>}
      {!voice.voice && <p className="muted">English speech playback is unavailable in this browser.</p>}
      <div className="dialog-actions">
        <button className="account-button secondary" type="button" onClick={close}>Cancel</button>
        {voice.supported && <button type="button" className="account-button primary"
          disabled={recording || busy || stale || !voice.transcript.trim() || Boolean(pending && !voice.confident)}
          onClick={() => send(voice.transcript)}>Send transcript</button>}
      </div>
    </div>
  </Modal>
}
