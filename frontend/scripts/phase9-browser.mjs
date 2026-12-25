/* Run only against the isolated Phase 9 backend and disposable test database. */
import assert from 'node:assert/strict'
import { mkdir } from 'node:fs/promises'
import { randomUUID } from 'node:crypto'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

const base = 'http://127.0.0.1:5174'
const api = 'http://127.0.0.1:8001'
const modulePath = process.env.TWIGGY_PLAYWRIGHT_MODULE
if (process.env.TWIGGY_BROWSER_QA !== 'isolated' || !modulePath) {
  throw new Error('Set TWIGGY_BROWSER_QA=isolated and TWIGGY_PLAYWRIGHT_MODULE for the disposable QA environment.')
}
const { chromium } = await import(pathToFileURL(modulePath).href)
const out = resolve(process.env.TWIGGY_BROWSER_SCREENSHOTS ?? '../.runtime/phase9-screenshots')
const captureBreakpoints = process.env.TWIGGY_CAPTURE_BREAKPOINTS === '1'
await mkdir(out, { recursive: true })
const browser = await chromium.launch({
  channel: process.env.TWIGGY_BROWSER_CHANNEL ?? 'chrome',
  headless: true,
})
const user = 'phase9-' + randomUUID() + '@example.com'
const password = randomUUID() + '!test'
const context = await browser.newContext({
  viewport: { width: 1440, height: 1000 },
  permissions: ['geolocation'],
  geolocation: { latitude: 17.38923, longitude: 78.48036 },
})
const page = await context.newPage()
const browserErrors = []
const networkErrors = []
let tokenVisible = false
let testingReconnect = false
page.on('pageerror', error => browserErrors.push(error.message))
page.on('response', response => {
  if (response.status() >= 500) networkErrors.push(response.status() + ' ' + new URL(response.url()).pathname)
})
page.on('requestfailed', request => {
  const aborted = request.failure()?.errorText.includes('ERR_ABORTED')
  if (!aborted && !testingReconnect) networkErrors.push('Failed ' + new URL(request.url()).pathname)
})
page.setDefaultTimeout(25000)
const ready = async () => {
  await page.evaluate(async () => {
    await document.fonts.ready
    await Promise.all([...document.querySelectorAll('img')].filter(img => img.getBoundingClientRect().top <= innerHeight && img.getBoundingClientRect().bottom > 0).map(img => img.decode()))
  })
}
const screenshot = async (name, fullPage = true) => {
  await ready()
  await page.screenshot({ path: resolve(out, name + '.png'), fullPage, animations: 'disabled' })
}
const bounded = async label => {
  const fit = await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)
  assert(fit, label + ' has horizontal document overflow')
}
const send = async message => {
  await page.getByRole('textbox', { name: 'Message Genie' }).fill(message)
  await page.getByRole('button', { name: 'Send message' }).click()
}
const loadHistory = async () => {
  const response = await context.request.get(api + '/api/orders')
  assert.equal(response.status(), 200)
  return response.json()
}

try {
  await page.goto(base)
  await page.waitForURL('**/login')
  await page.getByRole('heading', { name: 'Welcome back' }).waitFor()
  await screenshot('01-login-desktop')
  for (const width of [360, 390, 430, 768, 1024, 1366, 1440, 1920]) {
    await page.setViewportSize({ width, height: width <= 430 ? 844 : 1000 })
    await bounded('login ' + width)
    if (captureBreakpoints) await screenshot('login-' + width, false)
    if (width === 390) await screenshot('02-login-mobile')
  }
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.getByRole('link', { name: 'Create an account' }).click()
  await screenshot('03-signup')
  await page.getByLabel('Full name').fill('Aditi Sharma')
  await page.getByLabel('Email address').fill(user)
  await page.getByLabel('Password', { exact: true }).fill(password)
  await page.getByLabel('Confirm password').fill(password)
  await page.getByRole('button', { name: 'Create account', exact: true }).click()
  await page.waitForURL('**/onboarding')
  await page.getByRole('heading', { name: 'Where are we delivering?' }).waitFor()
  await screenshot('04-onboarding')
  await page.getByLabel('City', { exact: true }).selectOption('Hyderabad')
  await page.getByLabel('Delivery address', { exact: true }).fill('Synthetic QA apartment')
  await page.getByRole('button', { name: 'Use current location' }).click()
  await page.getByText('Location available for delivery estimates.').waitFor()
  await page.getByRole('button', { name: 'Continue', exact: true }).click()
  await page.getByRole('button', { name: 'Vegetarian Plant-based food and dairy', exact: true }).click()
  await page.getByRole('button', { name: 'Continue', exact: true }).click()
  await page.getByLabel('Budget (₹)', { exact: true }).fill('5200')
  await page.getByRole('button', { name: 'Finish setup' }).click()
  await page.waitForURL('**/chat')
  await page.getByText(/Good (morning|afternoon|evening), Aditi/).waitFor()
  await page.getByRole('heading', { name: 'Your cart is empty' }).waitFor()
  await screenshot('05-chat-welcome')
  for (const width of [360, 390, 430, 768, 1024, 1366, 1440, 1920]) {
    await page.setViewportSize({ width, height: width <= 430 ? 844 : 1000 })
    await bounded('chat ' + width)
    if (captureBreakpoints) await screenshot('chat-' + width, false)
    if (width === 390) await screenshot('06-chat-mobile', false)
  }
  await page.setViewportSize({ width: 1440, height: 1000 })

  await page.getByRole('link', { name: 'Explore', exact: true }).click()
  await page.locator('.restaurant-card').first().waitFor()
  await screenshot('07-explore')
  const search = page.getByRole('textbox', { name: 'Search restaurants and dishes' })
  await search.fill('dosa')
  await page.locator('.search-suggestions button').first().click()
  await page.locator('.food-card:not(.restaurant-card)').first().waitFor()
  await search.fill('')
  await page.getByRole('button', { name: 'Restaurants', exact: true }).click()
  await page.locator('.restaurant-card').filter({ hasText: 'Open now' }).first().click()
  await page.getByRole('heading', { name: 'Menu', exact: true }).waitFor()
  await page.locator('.food-grid .food-card').first().waitFor()
  await screenshot('08-restaurant-menu')
  await bounded('restaurant')
  await page.locator('.food-card button[aria-label^="Add "]').first().click()
  await page.locator('.cart-panel .cart-line').first().waitFor()
  await page.getByRole('button', { name: 'Clear', exact: true }).click()
  await page.getByRole('dialog', { name: 'Clear your cart?' }).getByRole('button', { name: 'Clear cart' }).click()
  await page.getByRole('heading', { name: 'Your cart is empty' }).waitFor()
  await page.getByRole('link', { name: 'New conversation' }).click()
  await send('Find spicy vegetarian food under 300')
  await page.waitForURL('**/chat/*')
  await page.locator('.chat-turn .food-card').first().waitFor({ timeout: 45000 })
  await page.getByRole('button', { name: 'Send message' }).waitFor()
  await page.locator('.trace summary').first().click()
  await page.getByText(/search_restaurants.*Complete/).first().waitFor()
  await page.locator('.chat-scroll').evaluate(element => { element.scrollTop = 0 })
  await screenshot('09-chat-food-and-mcp', false)
  const thread = page.url()
  await send('Add the first one')
  await page.locator('.cart-panel .cart-line').first().waitFor()
  await page.getByRole('button', { name: 'Send message' }).waitFor()
  await screenshot('10-live-cart', false)
  await page.reload()
  await page.getByText('Add the first one', { exact: true }).waitFor()
  assert.equal(page.url(), thread)
  await send('Checkout')
  await page.getByRole('button', { name: 'Review order', exact: true }).click()
  const quote = page.getByRole('dialog', { name: 'Review your order' })
  await quote.waitFor()
  assert.equal((await loadHistory()).total, 0)
  await screenshot('11-chat-checkout', false)
  await quote.getByRole('button', { name: 'Confirm order', exact: true }).click()
  await page.getByRole('heading', { name: 'Order placed', exact: true }).waitFor()
  assert.equal((await loadHistory()).total, 1)
  await page.getByRole('link', { name: 'Track order', exact: true }).click()
  await page.locator('.tracking-timeline').waitFor()
  await screenshot('12-order-tracking')
  await page.waitForFunction(() => document.querySelectorAll('.tracking-timeline .reached').length >= 2, undefined, { timeout: 20000 })
  await bounded('tracking')
  assert(!/\b(?:oc_|oa_|ow_)[A-Za-z0-9_-]{43}\b/.test(await page.locator('body').innerText()))
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await page.getByRole('link', { name: 'Personal details and preferences' }).click()
  await page.getByRole('heading', { name: 'Profile settings' }).waitFor()
  await screenshot('13-profile')
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await page.getByRole('button', { name: 'Dark', exact: true }).click()
  await page.getByRole('link', { name: 'New conversation' }).click()
  await page.waitForFunction(() => document.documentElement.dataset.theme === 'dark')
  await page.locator('.welcome-hero').waitFor()
  await screenshot('14-dark-theme', false)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: 'Open navigation' }).click()
  await page.getByRole('dialog', { name: 'Navigation' }).waitFor()
  await screenshot('15-mobile-navigation', false)
  await page.getByRole('button', { name: 'Close Navigation' }).click()
  await page.getByRole('button', { name: 'Open cart', exact: true }).click()
  await page.getByRole('dialog', { name: 'Your cart' }).waitFor()
  const sheetWidth = await page.getByRole('dialog', { name: 'Your cart' }).evaluate(element => element.getBoundingClientRect().width)
  assert(sheetWidth >= 388, 'The cart sheet should fill the mobile viewport')
  await screenshot('16-mobile-cart-sheet', false)
  await page.getByRole('button', { name: 'Close Your cart' }).click()
  await bounded('mobile workspace')
  await page.setViewportSize({ width: 1440, height: 1000 })

  // Use the real cart endpoint to prepare an expensive isolated order. The browser
  // drives both approval stages and must observe only one order before the second click.
  const sessionResponse = await context.request.get(api + '/api/auth/me')
  assert.equal(sessionResponse.status(), 200)
  const csrf = (await sessionResponse.json()).csrf_token
  const firstLine = (await loadHistory()).items[0].items[0]
  const quantity = Math.floor(200000 / firstLine.unit_price_paise) + 1
  const added = await context.request.post(api + '/api/cart/items', {
    data: { dish_id: firstLine.dish_id, quantity },
    headers: { Origin: base, 'X-CSRF-Token': csrf },
  })
  assert.equal(added.status(), 201)
  await page.reload()
  await page.getByRole('button', { name: 'Checkout', exact: true }).click()
  await page.getByRole('dialog', { name: 'Review your order' }).getByRole('button', { name: 'Confirm order', exact: true }).click()
  const highValue = page.getByRole('dialog', { name: 'Review high-value order' })
  await highValue.waitFor()
  assert.equal(await highValue.getByText('0', { exact: true }).count(), 0)
  assert.equal((await loadHistory()).total, 1)
  await screenshot('17-rest-high-value-approval', false)
  await highValue.getByRole('button', { name: 'Approve and place order' }).click()
  const success = page.getByRole('dialog', { name: 'Order confirmed' })
  await success.waitFor()
  assert.equal((await loadHistory()).total, 2)
  await success.getByRole('link', { name: 'Track order' }).click()
  await page.locator('.tracking-timeline').waitFor()
  await page.getByRole('link', { name: 'New conversation' }).click()

  // Abort one actual fetch before dispatch and verify that UI recovery sends the
  // same client message UUID. The retried request uses the real API and MCP tools.
  const sentIds = []
  testingReconnect = true
  const capture = async route => {
    if (route.request().method() !== 'POST') { await route.continue(); return }
    sentIds.push(route.request().postDataJSON().client_message_id)
    if (sentIds.length === 1) await route.abort()
    else await route.continue()
  }
  await page.route('**/api/chat/stream', capture)
  await send('View my cart')
  await page.getByRole('button', { name: 'Try again', exact: true }).click()
  await page.getByText('Your cart is empty.', { exact: true }).waitFor()
  assert.equal(sentIds.length, 2)
  assert.equal(sentIds[0], sentIds[1])
  await page.unroute('**/api/chat/stream', capture)
  testingReconnect = false

  await page.getByLabel('Account menu', { exact: true }).click()
  await page.getByRole('button', { name: 'Sign out', exact: true }).click()
  await page.waitForURL('**/login')
  await page.goto(thread)
  await page.waitForURL('**/login')
  await page.getByLabel('Email address').fill(user)
  await page.getByLabel('Password', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await page.waitForURL(thread)
  await page.getByText('Add the first one', { exact: true }).waitFor()
  assert.equal(await page.getByText('Add the first one', { exact: true }).count(), 1)

  await page.goto(base + '/settings')
  await page.getByRole('button', { name: 'Light', exact: true }).click()
  await screenshot('18-settings')
  await page.goto(base + '/profile')
  await page.getByRole('button', { name: 'Save profile' }).click()
  await page.getByText('Profile saved.', { exact: true }).waitFor()
  await page.goto(base + '/addresses')
  await page.getByRole('button', { name: 'Add address' }).click()
  await page.getByLabel('Address label').fill('QA alternate')
  await page.getByLabel('Address details').fill('Synthetic alternate address')
  await page.getByLabel('City', { exact: true }).selectOption('Hyderabad')
  await page.getByRole('button', { name: 'Save address' }).click()
  await page.waitForURL('**/addresses')
  await page.getByRole('button', { name: 'Edit QA alternate' }).click()
  await page.getByLabel('Address label').fill('QA alternate edited')
  await page.getByRole('button', { name: 'Save address' }).click()
  await page.waitForURL('**/addresses')
  await page.getByRole('heading', { name: 'QA alternate edited' }).waitFor()
  await screenshot('19-addresses')
  page.once('dialog', dialog => { void dialog.accept() })
  await page.getByRole('button', { name: 'Delete QA alternate edited' }).click()
  await page.getByText('Address deleted.', { exact: true }).waitFor()

  await page.goto(base + '/mcp-tokens')
  await page.waitForURL('**/settings/mcp')
  await page.getByRole('textbox', { name: 'Token name' }).fill('Browser audit')
  tokenVisible = true
  await page.getByRole('button', { name: 'Create token', exact: true }).click()
  const rawTokenField = page.getByRole('textbox', { name: 'One-time bearer token' })
  await rawTokenField.waitFor()
  assert(await rawTokenField.evaluate(element => element.value.length > 30))
  await page.getByRole('button', { name: 'Dismiss token' }).click()
  await rawTokenField.waitFor({ state: 'detached' })
  tokenVisible = false
  await page.reload()
  assert.equal(await rawTokenField.count(), 0)
  page.once('dialog', dialog => { void dialog.accept() })
  await page.getByRole('button', { name: 'Revoke Browser audit' }).click()
  await page.getByText(/^Revoked · Expires /).waitFor()
  await screenshot('20-mcp-settings')

  for (const [route, selector] of [
    ['/explore', '.restaurant-card'], ['/restaurants/R981', '.food-card'],
    ['/orders', '.order-list-card'], ['/profile', 'form[aria-label="Food profile"]'],
    ['/addresses', 'h1'], ['/settings', 'h1'], ['/settings/mcp', 'h1'],
  ]) {
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto(base + route)
    await page.locator(selector).first().waitFor()
    await bounded('mobile ' + route)
    if (route === '/explore') {
      await page.getByRole('button', { name: 'Filters', exact: true }).click()
      await page.locator('.filter-panel').waitFor()
      await bounded('mobile discovery filters')
      await screenshot('21-mobile-explore')
    }
    if (route === '/orders') {
      await screenshot('22-mobile-orders')
      await page.locator('.order-list-card').first().click()
      await page.locator('.tracking-timeline').waitFor()
      await bounded('mobile order detail')
      await screenshot('23-mobile-tracking')
    }
  }
  await page.goto(base + '/this-page-does-not-exist')
  await page.getByRole('heading', { name: 'Page not found' }).waitFor()
  await page.getByRole('link', { name: 'Go to Genie chat' }).click()
  await page.waitForURL('**/chat')
  await page.setViewportSize({ width: 1440, height: 1000 })
  const panel = page.locator('.cart-panel')
  await page.goto(base + '/restaurants/R981')
  await page.getByRole('button', { name: 'Add Mysore Masala Dosa', exact: true }).click()
  await panel.getByText('Mysore Masala Dosa', { exact: true }).waitFor()
  await page.getByRole('button', { name: 'Add Mild Masala Dosa', exact: true }).click()
  await panel.getByText('Mild Masala Dosa', { exact: true }).waitFor()
  await panel.getByRole('button', { name: 'Increase Mild Masala Dosa' }).click()
  await panel.getByLabel('Quantity 2', { exact: true }).waitFor()
  await panel.getByRole('button', { name: 'Decrease Mild Masala Dosa' }).click()
  await panel.getByRole('button', { name: 'Remove Mild Masala Dosa' }).click()
  await panel.getByText('Mild Masala Dosa', { exact: true }).waitFor({ state: 'detached' })
  await page.goto(base + '/restaurants/R982')
  const addPuri = page.getByRole('button', { name: 'Add Spicy Pani Puri', exact: true })
  const switchDialog = page.getByRole('dialog', { name: 'Switch restaurants?' })
  await addPuri.click()
  await switchDialog.getByRole('button', { name: 'Keep my cart' }).click()
  await panel.getByText('Mysore Masala Dosa', { exact: true }).waitFor()
  await addPuri.click()
  await screenshot('24-direct-cart-switch', false)
  await switchDialog.getByRole('button', { name: 'Switch and add' }).click()
  await panel.getByText('Spicy Pani Puri', { exact: true }).waitFor()
  assert.equal(await panel.locator('.cart-line').count(), 1)
  assert.equal(await panel.getByText('Mysore Masala Dosa', { exact: true }).count(), 0)
  await page.getByRole('link', { name: 'New conversation' }).click()
  await send('Show menu for R981')
  const dosaCard = page.locator('.chat-turn .food-card').filter({ has: page.getByRole('heading', { name: 'Mysore Masala Dosa', exact: true }) })
  await dosaCard.waitFor()
  const index = await dosaCard.evaluate(card => Array.from(card.parentElement.children).indexOf(card))
  await send('Add the ' + ['first', 'second', 'third', 'fourth', 'fifth'][index] + ' one')
  const offer = page.getByRole('button', { name: 'Review restaurant switch' })
  await offer.click()
  await switchDialog.getByRole('button', { name: 'Keep my cart' }).click()
  await panel.getByText('Spicy Pani Puri', { exact: true }).waitFor()
  await offer.click()
  await screenshot('25-chat-cart-switch', false)
  await switchDialog.getByRole('button', { name: 'Switch and add' }).click()
  await panel.getByText('Mysore Masala Dosa', { exact: true }).waitFor()
  assert.equal(await panel.locator('.cart-line').count(), 1)
  assert.equal(await panel.getByText('Spicy Pani Puri', { exact: true }).count(), 0)
  await offer.waitFor({ state: 'detached' })
  await send("What's my total?")
  await page.getByText(/Your cart total is/).waitFor()
  await screenshot('26-chat-cart-total', false)
  assert.deepEqual(browserErrors, [])
  assert.deepEqual(networkErrors, [])
  console.log('Verified signup, onboarding, authenticated deep link, session refresh, logout, real MCP SSE, retry UUID, cart, checkout, separate REST high-value approval and tracking.')
  console.log('Verified login and workspace overflow at 360, 390, 430, 768, 1024, 1366, 1440 and 1920 CSS pixels.')
  console.log('Verified address and token lifecycles, profile save, desktop and mobile routes, and restaurant switching from both chat and menus.')
  console.log('Screenshots saved to ' + out)
} catch (error) {
  if (!tokenVisible) await screenshot('qa-failure', false).catch(() => undefined)
  console.error('QA stopped at ' + page.url())
  throw error
} finally {
  await browser.close()
}
