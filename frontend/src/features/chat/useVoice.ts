import { useCallback, useEffect, useRef, useState } from 'react'
import { englishVoices, recognitionConstructor, speakable, transcription, type Recognition } from './speech'

export type CaptureState = 'idle' | 'requesting' | 'listening' | 'transcribing' | 'error'
type Playback = 'idle' | 'speaking' | 'paused'

function preference(key: string) {
  try { return localStorage.getItem('twiggy.voice.' + key) } catch { return null }
}

export function useVoice() {
  const [state, setState] = useState<CaptureState>('idle')
  const [transcript, setTranscript] = useState('')
  const [interim, setInterim] = useState('')
  const [confident, setConfident] = useState(false)
  const [captureError, setCaptureError] = useState('')
  const [playError, setPlayError] = useState('')
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([])
  const [selected, setSelected] = useState(() => preference('voice') ?? '')
  const [automatic, setAutomatic] = useState(() => preference('automatic') === 'true')
  const [muted, setMuted] = useState(() => preference('muted') === 'true')
  const [playback, setPlayback] = useState<Playback>('idle')
  const attempt = useRef<Recognition | null>(null)
  const timeout = useRef<number | undefined>(undefined)
  const silence = useRef<number | undefined>(undefined)
  const utterance = useRef<SpeechSynthesisUtterance | null>(null)
  const ctor = recognitionConstructor(window)
  const synth = window.speechSynthesis
  const voice = voices.find(candidate => candidate.voiceURI === selected) ?? voices[0]

  const stopSpeech = useCallback(() => {
    const active = utterance.current
    utterance.current = null
    if (active) synth?.cancel()
    setPlayback('idle')
  }, [synth])

  const cancelCapture = useCallback(() => {
    const previous = attempt.current
    attempt.current = null
    window.clearTimeout(timeout.current)
    window.clearTimeout(silence.current)
    previous?.abort()
    setState('idle')
    setInterim('')
    setTranscript('')
    setConfident(false)
    setCaptureError('')
  }, [])

  useEffect(() => {
    if (!synth) return
    const update = () => setVoices(englishVoices(synth.getVoices()))
    update()
    synth.addEventListener('voiceschanged', update)
    return () => synth.removeEventListener('voiceschanged', update)
  }, [synth])

  useEffect(() => () => { cancelCapture(); stopSpeech() }, [cancelCapture, stopSpeech])
  useEffect(() => {
    const hide = () => { if (document.hidden) cancelCapture() }
    document.addEventListener('visibilitychange', hide)
    return () => document.removeEventListener('visibilitychange', hide)
  }, [cancelCapture])
  useEffect(() => {
    try {
      localStorage.setItem('twiggy.voice.voice', selected)
      localStorage.setItem('twiggy.voice.automatic', String(automatic))
      localStorage.setItem('twiggy.voice.muted', String(muted))
    } catch { /* Browser storage can be unavailable. */ }
  }, [selected, automatic, muted])

  function start(lang = 'en-IN') {
    if (!ctor || attempt.current) return
    stopSpeech()
    setCaptureError('')
    setTranscript('')
    setInterim('')
    setConfident(false)
    setState('requesting')
    let recognition: Recognition
    try { recognition = new ctor() } catch {
      setState('error')
      setCaptureError('Speech recognition could not start. You can still type your request.')
      return
    }
    attempt.current = recognition
    recognition.lang = lang
    recognition.continuous = false
    recognition.interimResults = true
    let heard = false
    const release = () => {
      if (attempt.current !== recognition) return false
      attempt.current = null
      window.clearTimeout(timeout.current)
      window.clearTimeout(silence.current)
      return true
    }
    const fail = (message: string) => {
      if (!release()) return
      recognition.abort()
      setState('error')
      setInterim('')
      setCaptureError(message)
    }
    recognition.onstart = () => {
      if (attempt.current !== recognition) return
      setState('listening')
      silence.current = window.setTimeout(() => fail('No speech heard. Try again when you’re ready.'), 8000)
    }
    recognition.onresult = ({ results }) => {
      if (attempt.current !== recognition) return
      window.clearTimeout(silence.current)
      const next = transcription(results)
      heard = Boolean(next.final)
      setTranscript(next.final)
      setInterim(next.interim)
      setConfident(next.confident)
    }
    recognition.onend = () => {
      if (!release()) return
      setInterim('')
      setState(heard ? 'idle' : 'error')
      if (!heard) setCaptureError('No final transcript was received. Try again or type your request.')
    }
    recognition.onerror = ({ error }) => {
      if (attempt.current !== recognition) return
      if (error === 'language-not-supported' && lang === 'en-IN') {
        release()
        recognition.abort()
        start('en-US')
        return
      }
      fail(error === 'not-allowed' || error === 'service-not-allowed'
        ? 'Microphone access was blocked. Check browser permissions or type your request.'
        : error === 'no-speech' ? 'No speech heard. Try again when you’re ready.'
          : 'Speech recognition failed. Check your microphone and connection, then try again.')
    }
    timeout.current = window.setTimeout(() => fail('Voice input timed out. Try again or type your request.'), 22000)
    try { recognition.start() } catch { fail('Speech recognition could not start. Try again or type your request.') }
  }

  function stopCapture() {
    if (!attempt.current) return
    setState('transcribing')
    try { attempt.current.stop() } catch { cancelCapture() }
  }

  function speak(text: string) {
    if (muted || attempt.current) return
    stopSpeech()
    setPlayError('')
    if (!synth || !voice) {
      setPlayError('No English playback voice is available in this browser.')
      return
    }
    const content = speakable(text)
    if (!content) return
    const next = new SpeechSynthesisUtterance(content)
    next.voice = voice
    next.lang = voice.lang
    utterance.current = next
    const finish = () => {
      if (utterance.current !== next) return
      utterance.current = null
      setPlayback('idle')
    }
    next.onend = finish
    next.onerror = () => {
      if (utterance.current !== next) return
      setPlayError('The browser could not play this response.')
      finish()
    }
    setPlayback('speaking')
    synth.speak(next)
  }

  function togglePlayback() {
    if (!utterance.current) return
    if (playback === 'paused') { synth.resume(); setPlayback('speaking') }
    else if (playback === 'speaking') { synth.pause(); setPlayback('paused') }
  }

  function mute(value: boolean) {
    if (value) stopSpeech()
    setMuted(value)
  }

  return {
    supported: Boolean(ctor), state, transcript, setTranscript, interim, confident, captureError,
    start, stopCapture, cancelCapture, speak, stopSpeech, togglePlayback, playError,
    voices, voice, selected, setSelected, automatic, setAutomatic, muted, mute, playback,
  }
}
