interface RecognitionResult {
  isFinal: boolean
  0: { transcript: string; confidence: number }
}

export interface Recognition {
  lang: string
  continuous: boolean
  interimResults: boolean
  onstart: (() => void) | null
  onend: (() => void) | null
  onerror: ((event: { error: string }) => void) | null
  onresult: ((event: { results: ArrayLike<RecognitionResult> }) => void) | null
  start(): void
  stop(): void
  abort(): void
}

export function recognitionConstructor(browser: Window) {
  const speech = browser as Window & {
    SpeechRecognition?: new () => Recognition
    webkitSpeechRecognition?: new () => Recognition
  }
  return speech.SpeechRecognition ?? speech.webkitSpeechRecognition
}

export function transcription(results: ArrayLike<RecognitionResult>) {
  const segments = Array.from(results)
  const final = segments.filter(result => result.isFinal)
  return {
    final: final.map(result => result[0].transcript.trim()).join(' ').trim(),
    interim: segments.filter(result => !result.isFinal).map(result => result[0].transcript.trim()).join(' '),
    confident: final.length > 0 && final.every(result => result[0].confidence >= 0.55),
  }
}

export function englishVoices(voices: SpeechSynthesisVoice[]) {
  return voices.filter(voice => /^en(?:[-_]|$)/i.test(voice.lang)).sort((a, b) => {
    const priority = (voice: SpeechSynthesisVoice) =>
      (voice.lang.replace('_', '-').toLowerCase() === 'en-in' ? 4 : 0)
      + (voice.localService ? 2 : 0) + (voice.default ? 1 : 0)
    return priority(b) - priority(a)
  })
}

export function speakable(text: string) {
  return text.replace(/```[\s\S]*?```/g, '')
    .replace(/!?\[([^\]]*)\]\([^)]+\)/g, '$1')
    .replace(/https?:\/\/\S+|\b[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}\b/gi, '')
    .replace(/₹\s*([\d,]+)(?:\.(\d{1,2}))?/g, (_, rupees: string, fraction?: string) => {
      const paise = Number((fraction ?? '').padEnd(2, '0'))
      return rupees.replaceAll(',', '') + ' rupees' + (paise ? ' and ' + paise + ' paise' : '')
    })
    .replace(/^[\s>]*[-#+]\s+/gm, '').replace(/[`*_#]/g, '')
    .replace(/\s+/g, ' ').trim().slice(0, 1200)
}
