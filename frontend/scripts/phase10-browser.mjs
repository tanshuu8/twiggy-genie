import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { mkdir } from 'node:fs/promises'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

const base = 'http://127.0.0.1:5174'
const api = 'http://127.0.0.1:8001'
if (process.env.TWIGGY_BROWSER_QA !== 'isolated' || !process.env.TWIGGY_PLAYWRIGHT_MODULE)
  throw new Error('Use the disposable QA services and set TWIGGY_PLAYWRIGHT_MODULE.')
const { chromium } = await import(pathToFileURL(process.env.TWIGGY_PLAYWRIGHT_MODULE).href)
const browser = await chromium.launch({
  channel: 'chrome', headless: true, args: ['--use-fake-device-for-media-stream'],
})
const out = resolve(process.env.TWIGGY_BROWSER_SCREENSHOTS ?? '../.runtime/phase10-screenshots')
await mkdir(out, { recursive: true })

try {
  const native = await browser.newPage({ permissions: ['microphone'] })
  await native.goto(base)
  const capabilities = await native.evaluate(() => ({
    recognition: Boolean(window.SpeechRecognition || window.webkitSpeechRecognition),
    voices: window.speechSynthesis?.getVoices().filter(voice => /^en/i.test(voice.lang)).length ?? 0,
  }))
  const nativeProbe = await native.evaluate(() => new Promise(resolveProbe => {
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition
    if (!Recognition) { resolveProbe('unsupported'); return }
    const recognizer = new Recognition()
    recognizer.lang = 'en-IN'
    const finish = result => { clearTimeout(deadline); resolveProbe(result) }
    const deadline = setTimeout(() => { finish('timeout'); recognizer.abort() }, 6500)
    recognizer.onerror = event => finish(event.error)
    recognizer.onend = () => finish('ended without a transcript')
    recognizer.onresult = () => { finish('received a result'); recognizer.abort() }
    try { recognizer.start() } catch { finish('could not start') }
  }))
  await native.close()
  console.log('Native Chrome probe with a fake audio device:', capabilities, nativeProbe)

  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce' })
  await context.addInitScript(() => {
    const hooks = window.voiceAudit = { denied: false, speak: [], cancelled: 0, mode: '', started: undefined }
    class RecognitionDouble {
      start() {
        hooks.started = this
        hooks.mode = this.lang
        queueMicrotask(() => hooks.denied ? this.onerror({ error: 'not-allowed' }) : this.onstart())
      }
      stop() { this.onend() }
      abort() { hooks.cancelled++; this.onend() }
    }
    window.SpeechRecognition = RecognitionDouble
    const synth = window.speechSynthesis
    synth.getVoices = () => [
      { voiceURI: 'english-us', name: 'Test English US', lang: 'en-US', localService: true },
      { voiceURI: 'english-in', name: 'Test English India', lang: 'en-IN', localService: true },
    ]
    // Keep the real recognition and playback services out of this deterministic browser run.
    synth.speak = utterance => { hooks.speak.push({ text: utterance.text, lang: utterance.lang }) }
    synth.cancel = () => { hooks.cancelled++ }
    synth.pause = () => undefined
    synth.resume = () => undefined
    window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text } }
    if (sessionStorage.getItem('phase10-fallback')) window.EventSource = undefined
    if (sessionStorage.getItem('phase10-unsupported')) {
      window.SpeechRecognition = undefined
      window.webkitSpeechRecognition = undefined
    }
  })
  const signUp = await context.request.post(api + '/api/auth/signup', {
    headers: { Origin: base }, data: { email: randomUUID() + '@example.com', full_name: 'Voice Audit', password: randomUUID() + '!QA' },
  })
  assert.equal(signUp.status(), 201)
  const headers = { Origin: base, 'X-CSRF-Token': (await signUp.json()).csrf_token }
  assert.equal((await context.request.patch(api + '/api/profile', {
    headers, data: { city: 'Hyderabad', diet: 'veg', budget: 5000 },
  })).status(), 200)
  assert.equal((await context.request.post(api + '/api/addresses', {
    headers, data: { city: 'Hyderabad', label: 'Home', details: 'Synthetic QA address', latitude: 17.39, longitude: 78.48 },
  })).status(), 201)
  const page = await context.newPage()
  const errors = []
  const inputs = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('request', request => {
    if (request.url() === api + '/api/chat/stream' && request.method() === 'POST') inputs.push(request.postDataJSON())
  })
  const button = name => page.getByRole('button', { name, exact: true })
  const screenshot = name => page.screenshot({ path: resolve(out, name + '.png'), animations: 'disabled' })
  const dialog = page.getByRole('dialog', { name: 'Voice with Genie' })
  const start = async () => { await button('Open voice input').click(); await button('Start listening').click() }
  const capture = async (value, confidence = .9) => {
    await page.getByText('Listening…', { exact: true }).waitFor()
    await page.evaluate(({ value, confidence }) => {
      const recognition = window.voiceAudit.started
      recognition.onresult({ results: [{ 0: { transcript: 'Interim example', confidence: .5 }, isFinal: false }] })
      const results = [{ 0: { transcript: value, confidence }, isFinal: true }]
      recognition.onresult({ results })
      recognition.onresult({ results })
    }, { value, confidence })
    await button('Stop listening').click()
    assert.equal(await dialog.getByRole('textbox', { name: 'Review transcript' }).inputValue(), value)
  }
  const text = async value => {
    await page.getByRole('textbox', { name: 'Message Genie' }).fill(value)
    await button('Send message').click()
  }
  await page.goto(base + '/chat')
  await page.waitForURL('**/chat')
  await page.evaluate(() => { window.voiceAudit.denied = true })
  await start()
  await page.getByText(/Microphone access was blocked/).waitFor()
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await page.evaluate(() => { window.voiceAudit.denied = false })
  await start()
  await capture('Show menu for R981')
  await screenshot('01-voice-review-desktop')
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  assert.equal(inputs.length, 0)

  await start()
  await capture('Show menu for R981')
  assert.equal(await page.evaluate(() => window.voiceAudit.mode), 'en-IN')
  await button('Send transcript').click()
  await page.getByRole('heading', { name: 'Mysore Masala Dosa', exact: true }).last().waitFor()
  await button('Read aloud').last().click()
  assert.equal(await page.evaluate(() => window.voiceAudit.speak.at(-1).lang), 'en-IN')
  await button('Pause speech').click()
  await button('Resume speech').click()
  const before = await page.evaluate(() => window.voiceAudit.cancelled)
  await button('Open voice input').click()
  assert(await page.evaluate(() => window.voiceAudit.cancelled) > before)
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await text('Add the first one')
  await page.locator('.cart-panel .cart-line').waitFor()
  await start()
  await capture('Make it five')
  await dialog.getByRole('checkbox', { name: 'Speak responses to voice messages' }).check()
  await button('Send transcript').click()
  await page.locator('.cart-panel').getByLabel('Quantity 5', { exact: true }).waitFor()
  await text('Checkout')
  await button('Review order').waitFor()
  await page.waitForFunction(() => window.voiceAudit.speak.some(item =>
    item.text.includes('2500 rupees') && item.text.includes('Would you like')))
  await page.setViewportSize({ width: 390, height: 844 })
  await start()
  await capture('Yes', .15)
  assert(await button('Send transcript').isDisabled())
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
  await screenshot('02-voice-approval-mobile')
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  assert.equal(inputs.length, 4)
  await page.setViewportSize({ width: 1440, height: 1000 })

  await start()
  await capture('Yes, place the order')
  await button('Send transcript').click()
  await page.getByText('Separate approval required', { exact: true }).waitFor()
  await page.waitForFunction(() => window.voiceAudit.speak.some(item => item.text.includes('high-value')))
  assert.equal((await (await context.request.get(api + '/api/orders')).json()).total, 0)
  await start()
  await capture('Yes')
  await button('Send transcript').click()
  await page.getByRole('heading', { name: 'Order placed', exact: true }).waitFor()
  assert.equal(inputs.length, 6)
  assert.equal(new Set(inputs.map(input => input.conversation_id)).size, 1)
  assert.deepEqual(inputs.map(input => input.input_mode), ['voice', 'text', 'voice', 'text', 'voice', 'voice'])
  await page.getByRole('link', { name: 'Track order', exact: true }).click()
  await page.getByText('Live updates from the order simulator.', { exact: true }).waitFor()
  await page.waitForFunction(() => document.querySelectorAll('.tracking-timeline .reached').length > 1)
  await screenshot('03-live-tracking')
  await page.evaluate(() => sessionStorage.setItem('phase10-fallback', '1'))
  await page.reload()
  await page.getByText('Tracking updates from the order simulator.', { exact: true }).waitFor()
  await page.getByRole('heading', { name: 'Delivered', exact: true }).waitFor({ timeout: 36000 })
  await page.evaluate(() => sessionStorage.setItem('phase10-unsupported', '1'))
  await page.goto(base + '/chat')
  await button('Open voice input').click()
  await page.getByText(/Speech recognition is unavailable/).waitFor()
  assert.deepEqual(errors, [])
  console.log('Verified mocked speech capture, permission denial, review, cancellation, voice preference, playback controls, mobile layout and mixed checkout. Actual simulator SSE and polling fallback passed.')
} finally {
  await browser.close()
}
