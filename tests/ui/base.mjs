import { test as base, expect } from '@playwright/test'
import { createRequire } from 'node:module'
import { installHarness, ORIGIN } from './harness.mjs'
import { measureContrast, tagTargets } from './page-fns.mjs'

const axeSource = createRequire(import.meta.url)('axe-core').source

export const THEMES = ['light', 'dark']
export const VIEWPORTS = [{ name: '1100px', width: 1100, height: 900 }, { name: '390px', width: 390, height: 844 }]
export const AA_TEXT = 4.5

export const test = base.extend({
  context: async ({ context }, use) => { await installHarness(context); await use(context) },
  // Every console error, page error and failed request of the test; a test that cares asserts it is empty.
  errors: async ({ page }, use) => {
    const errors = []
    page.on('pageerror', (e) => errors.push('pageerror: ' + e.message))
    page.on('console', (m) => { if (m.type() === 'error') errors.push('console.error: ' + m.text()) })
    page.on('requestfailed', (r) => errors.push('requestfailed: ' + r.url()))
    await use(errors)
  },
})
export { expect }

// Open the page in the harness. `tab` is 'settings' (default) or 'test'. Returns when the content has rendered.
export async function openPage(page, { theme, keys = 'saved', usage = 'rows', tab = 'settings', fail = '', provider = '' }) {
  const q = new URLSearchParams({ theme, keys, usage, tab })
  if (fail) q.set('fail', fail)
  if (provider) q.set('provider', provider)
  await page.goto(`${ORIGIN}/?${q}`)
  await page.waitForFunction(() => window.__mounted || window.__mountError)
  expect(await page.evaluate(() => window.__mountError || '')).toBe('')
  await page.locator(tab === 'test' ? '#vm-test-provider' : '.vm-set').waitFor()
  if (tab === 'settings' && usage === 'rows') await page.locator('.vm-tbl').waitFor()
  // Deterministic: no transitions or animations, so colours are final when measured.
  await page.addStyleTag({ content: '*,*::before,*::after{transition:none!important;animation:none!important;caret-color:transparent!important}' })
}

export async function runAxe(page) {
  await page.evaluate(axeSource)
  return page.evaluate(() => axe.run(document, { runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] }))
}

export const describeViolations = (r) => r.violations.flatMap((v) => v.nodes.map((n) => `${v.id}: ${n.target.join(' ')} :: ${(n.any[0] || n.all[0] || n.none[0] || {}).message || v.help}`))

// Walk the page with the Tab key and return what got focus, in order.
export async function tabWalk(page, max = 250) {
  const { focusIndicator } = await import('./page-fns.mjs')
  await page.evaluate(() => { document.activeElement && document.activeElement.blur(); window.scrollTo(0, 0) })
  const stops = []
  const seen = new Set()
  for (let i = 0; i < max; i++) {
    await page.keyboard.press('Tab')
    const s = await page.evaluate(focusIndicator)
    if (!s || seen.has(s.id)) break // focus left the page or came back around
    seen.add(s.id)
    stops.push(s)
  }
  return stops
}

// Contrast of every control and pill in its states. Returns the list of failures (empty = pass).
export async function stateContrastFailures(page, { states = ['default', 'hover', 'active'] } = {}) {
  const failures = []
  const check = (what, m) => { if (m && m.ratio < AA_TEXT) failures.push(`${what}: ${m.ratio.toFixed(2)} (${m.fg} on ${m.bg}${m.opacity < 1 ? `, opacity ${m.opacity}` : ''})`) }
  const targets = await page.evaluate(tagTargets)
  for (const t of targets) {
    if (t.kind === 'switch') continue // a switch has no text; its knob is a non-text element
    const sel = `[data-ut="${t.i}"]`
    const loc = page.locator(sel)
    if (states.includes('default')) check(`${t.desc} default${t.disabled ? ' (disabled)' : ''}`, await page.evaluate(measureContrast, sel))
    if (t.kind === 'pill' || t.disabled) continue
    await loc.scrollIntoViewIfNeeded()
    if (states.includes('hover')) { await loc.hover(); check(`${t.desc} hover`, await page.evaluate(measureContrast, sel)) }
    if (states.includes('active')) {
      await loc.hover(); await page.mouse.down()
      check(`${t.desc} active`, await page.evaluate(measureContrast, sel))
      await page.mouse.move(0, 0); await page.mouse.up() // released elsewhere: no click fires
    }
  }
  await page.mouse.move(0, 0)
  return failures
}
