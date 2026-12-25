import assert from 'node:assert/strict'
import test from 'node:test'
import { englishVoices, recognitionConstructor, speakable, transcription } from '../src/features/chat/speech.ts'

test('detects supported browser speech constructors', () => {
  const vendor = class {}
  const standard = class {}
  assert.equal(recognitionConstructor({}), undefined)
  assert.equal(recognitionConstructor({ webkitSpeechRecognition: vendor }), vendor)
  assert.equal(recognitionConstructor({ SpeechRecognition: standard, webkitSpeechRecognition: vendor }), standard)
})

test('repeated result arrays preserve one final transcript and exclude interim text', () => {
  const results = [{ 0: { transcript: 'Yes', confidence: .82 }, isFinal: true },
    { 0: { transcript: 'maybe', confidence: .8 }, isFinal: false }]
  assert.deepEqual(transcription(results), { final: 'Yes', interim: 'maybe', confident: true })
  assert.deepEqual(transcription(results), transcription(results))
  assert.equal(transcription([{ 0: { transcript: 'Yes', confidence: .2 }, isFinal: true }]).confident, false)
})

test('prefers an installed English India voice and speaks authoritative currency naturally', () => {
  const india = { lang: 'en-IN', localService: true }
  const usa = { lang: 'en-US', default: true }
  assert.deepEqual(englishVoices([usa, { lang: 'hi-IN' }, india]), [india, usa])
  assert.deepEqual(englishVoices([{ lang: 'fr-FR' }]), [])
  assert.equal(speakable('**Total** ₹1,249.50. [Details](https://example.test)\n```json\n{}\n```'),
    'Total 1249 rupees and 50 paise. Details')
})
