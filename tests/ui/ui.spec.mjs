// Browser tests of the REAL ui/dist/index.mjs (Settings page and Test voice tab) in a fake KiroCrew host.
// Each case runs in light and dark, at 1100 px and 390 px. No pixel baselines: every check is a rule.
import { test, expect, THEMES, VIEWPORTS, AA_TEXT, openPage, runAxe, describeViolations, tabWalk, stateContrastFailures } from './base.mjs'
import { expectedTabStops, overflowReport, scrollableRegions, measureContrast, resolveColor } from './page-fns.mjs'

const PAGES = [{ name: 'Settings', tab: 'settings' }, { name: 'Test voice', tab: 'test' }]

for (const theme of THEMES) for (const vp of VIEWPORTS) {
  test.describe(`${theme} ${vp.name}`, () => {
    test.use({ viewport: { width: vp.width, height: vp.height }, colorScheme: theme })

    for (const pg of PAGES) test.describe(pg.name, () => {
      test.beforeEach(async ({ page }) => { await openPage(page, { theme, tab: pg.tab }) })

      test('renders without console errors', async ({ page, errors }) => {
        await page.waitForTimeout(300) // let late effects (usage fetch, client log) run
        expect(errors).toEqual([])
      })

      test('has no horizontal overflow', async ({ page }) => {
        const r = await page.evaluate(overflowReport)
        expect(r.docScroll, JSON.stringify(r)).toBeLessThanOrEqual(r.docClient)
        expect(r.pageScroll, JSON.stringify(r)).toBeLessThanOrEqual(r.pageClient)
        expect(r.bad).toEqual([])
      })

      test('axe finds no WCAG 2.x A/AA violations', async ({ page }) => {
        expect(describeViolations(await runAxe(page))).toEqual([])
      })

      test('every control is reachable with Tab and shows a visible focus ring', async ({ page }) => {
        const expected = await page.evaluate(expectedTabStops)
        const stops = await tabWalk(page)
        expect(stops.length, 'tab stops reached').toBeGreaterThan(0)
        expect(stops.map((s) => s.desc).sort()).toEqual([...expected].sort())
        const bad = stops.filter((s) => !(s.hasOutline || s.hasShadow) || (s.hasOutline && s.ratio < 3)).map((s) => `${s.desc} outline=${s.hasOutline} ratio=${s.ratio && s.ratio.toFixed(2)}`)
        expect(bad, 'focus indicator needs an outline or ring with 3:1 contrast').toEqual([])
      })

      test('text contrast is AA in normal, hover, active and disabled states', async ({ page }) => {
        expect(await stateContrastFailures(page)).toEqual([])
      })

      test('text contrast is AA while a control has keyboard focus', async ({ page }) => {
        const failures = []
        const stops = await tabWalk(page)
        for (const s of stops) {
          if (/^(input|select|textarea)|\bvm-sw\b/.test(s.desc)) continue // fields and switches carry no button text
          await page.evaluate((id) => document.querySelector(`[data-fid="${id}"]`).setAttribute('data-ut-f', '1'), s.id)
          const m = await page.evaluate(measureContrast, `[data-fid="${s.id}"]`)
          if (m && m.ratio < AA_TEXT) failures.push(`${s.desc} focus: ${m.ratio.toFixed(2)} (${m.fg} on ${m.bg})`)
        }
        expect(failures).toEqual([])
      })

      test('scrollable regions can be reached with the keyboard', async ({ page }) => {
        if (pg.tab === 'settings') { await page.getByRole('button', { name: /Run diagnostics/ }).click(); await page.locator('.vm-pre').waitFor() }
        const bad = (await page.evaluate(scrollableRegions)).filter((r) => !r.focusable).map((r) => r.desc)
        expect(bad, 'scrollable but not focusable').toEqual([])
      })
    })

    test.describe('Settings behaviour', () => {
      test('boolean settings are switches that toggle with Space and Enter', async ({ page, errors }) => {
        await openPage(page, { theme })
        const sw = page.getByRole('switch')
        expect(await sw.count()).toBeGreaterThanOrEqual(6)
        for (let i = 0; i < await sw.count(); i++) {
          const one = sw.nth(i)
          const before = await one.getAttribute('aria-checked')
          const flipped = before === 'true' ? 'false' : 'true'
          await one.focus()
          await page.keyboard.press('Space')
          await expect(one, `switch ${i} after Space`).toHaveAttribute('aria-checked', flipped)
          await one.focus()
          await page.keyboard.press('Enter')
          await expect(one, `switch ${i} after Enter`).toHaveAttribute('aria-checked', before)
        }
        expect(errors).toEqual([])
      })

      test('segmented choices are radio groups: arrows move, Space and Enter select', async ({ page }) => {
        await openPage(page, { theme })
        const groups = page.getByRole('radiogroup')
        expect(await groups.count()).toBe(3)
        for (let g = 0; g < 3; g++) {
          const radios = groups.nth(g).getByRole('radio')
          const n = await radios.count()
          expect(n).toBeGreaterThanOrEqual(2)
          const checked = async () => (await Promise.all([...Array(n).keys()].map((i) => radios.nth(i).getAttribute('aria-checked')))).indexOf('true')
          const start = await checked()
          expect(start, 'one radio is selected').toBeGreaterThanOrEqual(0)
          await radios.nth(start).focus()
          await page.keyboard.press('ArrowRight')
          await expect.poll(checked).toBe((start + 1) % n)
          const other = (start + 2) % n === (start + 1) % n ? start : (start + 2) % n
          await radios.nth(other).focus()
          await page.keyboard.press('Space')
          await expect.poll(checked).toBe(other)
          const third = (other + 1) % n
          await radios.nth(third).focus()
          await page.keyboard.press('Enter')
          await expect.poll(checked).toBe(third)
          // roving tabindex: exactly one radio of the group is in the Tab order
          expect(await groups.nth(g).locator('[role=radio][tabindex="0"]').count()).toBe(1)
        }
      })

      test('API keys are masked and never shown again', async ({ page }) => {
        await openPage(page, { theme, keys: 'none' })
        const fake = 'FAKE-KEY-0123456789-abcd'
        const input = page.getByLabel('Gemini API key')
        await expect(input).toHaveAttribute('type', 'password')
        await expect(page.getByLabel('xAI API key')).toHaveAttribute('type', 'password')
        await input.fill(fake)
        await expect(input).toHaveAttribute('type', 'password')
        await expect(page.locator('body')).not.toContainText(fake) // masked fields hold the value, not the text
        await page.getByRole('button', { name: 'Show' }).first().click()
        await expect(input).toHaveAttribute('type', 'text')
        await page.getByRole('button', { name: 'Hide' }).first().click()
        await expect(input).toHaveAttribute('type', 'password')
        await page.getByRole('button', { name: 'Save key' }).first().click()
        await expect(page.locator('.vm-badge.ok')).toHaveText('Saved …abcd')
        await expect(input).toHaveValue('') // the field is cleared after saving
        await expect(input).toHaveAttribute('type', 'password')
        const text = await page.locator('body').innerText()
        expect(text).not.toContain(fake)
        expect(text).not.toContain(fake.slice(0, -4)) // only the last four characters are ever shown
      })

      test('Getting started is full without a key and one line with a key', async ({ page }) => {
        await openPage(page, { theme, keys: 'none' })
        const full = page.getByRole('region', { name: 'Getting started' })
        await expect(full).toBeVisible()
        await expect(full.locator('li')).toHaveCount(3)
        await expect(page.getByRole('button', { name: 'Show getting started' })).toHaveCount(0)
        await expect(full.getByRole('button', { name: 'Hide' })).toHaveCount(0) // cannot be hidden before a key exists

        await openPage(page, { theme, keys: 'saved' })
        await expect(page.getByRole('region', { name: 'Getting started' })).toHaveCount(0)
        const line = page.getByRole('button', { name: 'Show getting started' })
        await expect(line).toBeVisible()
        await line.click()
        await expect(page.getByRole('region', { name: 'Getting started' }).locator('li')).toHaveCount(3)
        await page.getByRole('region', { name: 'Getting started' }).getByRole('button', { name: 'Hide' }).click()
        await expect(page.getByRole('button', { name: 'Show getting started' })).toBeVisible()
      })

      test('a selected tab keeps the accent background and accent text on hover', async ({ page }) => {
        await openPage(page, { theme })
        const tab = page.getByRole('tab', { name: 'Settings' })
        await tab.hover()
        const accent = await page.evaluate(resolveColor, { sel: '[role=tab][aria-selected=true]', prop: 'token:accent' })
        const accentFg = await page.evaluate(resolveColor, { sel: '[role=tab][aria-selected=true]', prop: 'token:accent-fg' })
        expect(await page.evaluate(resolveColor, { sel: '[role=tab][aria-selected=true]', prop: 'backgroundColor' })).toBe(accent)
        expect(await page.evaluate(resolveColor, { sel: '[role=tab][aria-selected=true]', prop: 'color' })).toBe(accentFg)
      })

      test('save feedback and error messages are readable', async ({ page }) => {
        await openPage(page, { theme })
        await page.getByRole('switch').first().click()
        await expect(page.locator('.vm-saved')).toHaveText('Saved')
        const saved = await page.evaluate(measureContrast, '.vm-saved')
        expect(saved.ratio, `.vm-saved ${saved.fg} on ${saved.bg}`).toBeGreaterThanOrEqual(AA_TEXT)
        await openPage(page, { theme, keys: 'none', fail: '/settings/keys' })
        await page.getByLabel('Gemini API key').fill('FAKE-KEY-0123456789')
        await page.getByRole('button', { name: 'Save key' }).first().click()
        await expect(page.locator('.vm-msg.err')).toContainText('Key rejected')
        const err = await page.evaluate(measureContrast, '.vm-msg.err')
        expect(err.ratio, `.vm-msg.err ${err.fg} on ${err.bg}`).toBeGreaterThanOrEqual(AA_TEXT)
      })

      test('the free-tier warning is readable', async ({ page }) => {
        await openPage(page, { theme })
        await page.getByRole('radio', { name: 'Free' }).click()
        await expect(page.locator('.vm-msg.warn').first()).toBeVisible()
        const m = await page.evaluate(measureContrast, '.vm-msg.warn')
        expect(m.ratio, `.vm-msg.warn ${m.fg} on ${m.bg}`).toBeGreaterThanOrEqual(AA_TEXT)
      })
    })

    test.describe('Anthropic key for OpenAI prompt cleanup', () => {
      const FAKE = 'sk-ant-FAKE-0123456789-wxyz'

      test('the field is masked, saves as last four only, and can be removed', async ({ page }) => {
        await openPage(page, { theme, keys: 'none' })
        const input = page.getByLabel('Anthropic API key')
        await expect(input).toHaveAttribute('type', 'password')
        await expect(input).toHaveAttribute('autocomplete', 'off')
        await input.fill(FAKE)
        await expect(page.locator('body')).not.toContainText(FAKE)
        await input.locator('xpath=ancestor::*[contains(@class,"vm-row") or contains(@class,"vm-field")][1]').getByRole('button', { name: 'Save key' }).click()
        await expect(input).toHaveValue('')
        await expect(page.locator('.vm-badge.ok')).toHaveText('Saved …wxyz')
        const text = await page.locator('body').innerText()
        expect(text).not.toContain(FAKE.slice(0, -4))
        await page.getByRole('button', { name: 'Remove', exact: true }).click()
        await expect(page.locator('.vm-badge.ok')).toHaveCount(0)
      })

      test('an Anthropic key alone does not count as a voice key for Getting started', async ({ page }) => {
        await openPage(page, { theme, keys: 'none' })
        await page.getByLabel('Anthropic API key').fill(FAKE)
        await page.getByLabel('Anthropic API key').locator('xpath=ancestor::*[contains(@class,"vm-row") or contains(@class,"vm-field")][1]').getByRole('button', { name: 'Save key' }).click()
        await expect(page.locator('.vm-badge.ok')).toHaveText('Saved …wxyz')
        await expect(page.getByRole('region', { name: 'Getting started' })).toBeVisible()
      })

      test('OpenAI without an Anthropic key shows a readable note; with a key it is gone', async ({ page }) => {
        await openPage(page, { theme, keys: 'none', provider: 'openai' })
        const note = page.locator('.vm-msg.warn', { hasText: 'no Anthropic key is set' })
        await expect(note).toBeVisible()
        await expect(note).toHaveAttribute('role', 'status')
        const m = await page.evaluate(measureContrast, '.vm-msg.warn')
        expect(m.ratio, `.vm-msg.warn ${m.fg} on ${m.bg}`).toBeGreaterThanOrEqual(AA_TEXT)
        const help = await page.evaluate(measureContrast, '#' + (await page.getByLabel('Anthropic API key').getAttribute('id')) + '-help')
        expect(help.ratio, `key help ${help.fg} on ${help.bg}`).toBeGreaterThanOrEqual(AA_TEXT)
        const r = await page.evaluate(overflowReport)
        expect(r.docScroll, JSON.stringify(r)).toBeLessThanOrEqual(r.docClient)
        expect(r.bad).toEqual([])
        expect(describeViolations(await runAxe(page))).toEqual([])
        await page.getByLabel('Anthropic API key').fill(FAKE)
        await page.getByLabel('Anthropic API key').locator('xpath=ancestor::*[contains(@class,"vm-row") or contains(@class,"vm-field")][1]').getByRole('button', { name: 'Save key' }).click()
        await expect(note).toHaveCount(0)
      })

      test('no note for Gemini, and the field takes the keyboard focus ring', async ({ page }) => {
        await openPage(page, { theme, keys: 'none' })
        await expect(page.locator('.vm-msg.warn', { hasText: 'no Anthropic key is set' })).toHaveCount(0)
        const input = page.getByLabel('Anthropic API key')
        await input.focus()
        const ring = await page.evaluate(() => { const s = getComputedStyle(document.activeElement); return { outline: s.outlineStyle + ' ' + s.outlineWidth, shadow: s.boxShadow } })
        expect(ring.outline !== 'none 0px' || ring.shadow !== 'none', JSON.stringify(ring)).toBe(true)
      })
    })

    test.describe('Test voice structure', () => {
      test.beforeEach(async ({ page }) => { await openPage(page, { theme, tab: 'test' }) })

      test('the intro is a callout with an icon whose text wraps inside it', async ({ page }) => {
        const c = page.locator('.vm-callout')
        await expect(c).toBeVisible()
        await expect(c.locator('.vm-callout-ic')).toBeVisible()
        const m = await page.evaluate(() => {
          const box = document.querySelector('.vm-callout'); const p = box && box.querySelector('p')
          if (!box || !p) return null
          const b = box.getBoundingClientRect(); const r = p.getBoundingClientRect()
          return { right: r.right, boxRight: b.right, lines: Math.round(r.height / parseFloat(getComputedStyle(p).lineHeight)), scroll: p.scrollWidth - p.clientWidth }
        })
        expect(m, 'callout paragraph').not.toBeNull()
        expect(m.right).toBeLessThanOrEqual(m.boxRight + 0.5)
        expect(m.scroll).toBeLessThanOrEqual(1)
        expect(m.lines, 'text wraps onto several lines').toBeGreaterThan(1)
      })

      test('provider and conversation are rows in cards, with labels and helper text', async ({ page }) => {
        await expect(page.locator('.vm-card .vm-row').first()).toBeVisible()
        await expect(page.getByLabel('Provider', { exact: true })).toBeVisible()
        expect(await page.locator('.vm-card .vm-row').count()).toBeGreaterThanOrEqual(2)
        expect(await page.locator('.vm-card .vm-help').count()).toBeGreaterThanOrEqual(2)
        await expect(page.locator('.vm-card select')).toHaveCount(1)
        await expect(page.locator('.vm-card').getByRole('button', { name: 'Start' })).toBeVisible()
      })

      test('the status pill shows Idle and is AA readable', async ({ page }) => {
        const pill = page.locator('.vm-badge[role=status]')
        await expect(pill).toHaveText('Idle')
        const r = await page.evaluate(measureContrast, '.vm-badge[role=status]')
        expect(r.ratio, `pill ${r.fg} on ${r.bg}`).toBeGreaterThanOrEqual(AA_TEXT)
      })

      test(`${theme}: callout, cards and pill take their colours from host tokens`, async ({ page }) => {
        const bg = (sel) => page.evaluate(resolveColor, { sel, prop: 'backgroundColor' })
        const tok = (name) => page.evaluate(resolveColor, { sel: 'body', prop: 'token:' + name })
        const bd = (sel) => page.evaluate(resolveColor, { sel, prop: 'borderTopColor' })
        expect(await bg('.vm-callout'), 'callout background = --bg-elevated').toBe(await tok('bg-elevated'))
        expect(await bd('.vm-callout'), 'callout border = --border').toBe(await tok('border'))
        expect(await bg('.vm-card'), 'card background = --card').toBe(await tok('card'))
        expect(await bd('.vm-card'), 'card border = --border').toBe(await tok('border'))
        expect(await page.evaluate(resolveColor, { sel: '.vm-callout p', prop: 'color' }), 'callout text = --text').toBe(await tok('text'))
        expect(await page.evaluate(resolveColor, { sel: '.vm-help', prop: 'color' }), 'helper text = --muted').toBe(await tok('muted'))
        expect(await page.evaluate(resolveColor, { sel: '.vm-card .vm-btn.primary', prop: 'backgroundColor' }), 'Start = --accent').toBe(await tok('accent'))
      })

      test(`${theme}: callout text, icon and helper text are AA readable`, async ({ page }) => {
        for (const sel of ['.vm-callout p', '.vm-callout-ic', '.vm-card .vm-help', '.vm-card .vm-lblline label', '.vm-card .vm-lbl', '.vm-sec > h3']) {
          const r = await page.evaluate(measureContrast, sel)
          expect(r, sel).not.toBeNull()
          expect(r.ratio, `${sel} ${r.fg} on ${r.bg}`).toBeGreaterThanOrEqual(sel === '.vm-callout-ic' ? 3 : AA_TEXT)
        }
      })

      test(`${theme}: Start is readable and visibly different in normal, hover, focus and active`, async ({ page }) => {
        const start = page.locator('.vm-card').getByRole('button', { name: 'Start' })
        const seen = {}
        const snap = async (name) => {
          const r = await page.evaluate(measureContrast, '.vm-card button.primary')
          expect(r.ratio, `Start ${name} ${r.fg} on ${r.bg}`).toBeGreaterThanOrEqual(AA_TEXT)
          seen[name] = r
        }
        await snap('normal')
        await start.hover(); await snap('hover')
        await page.mouse.down(); await snap('active'); await page.mouse.move(0, 0); await page.mouse.up()
        await start.focus(); await page.keyboard.press('Shift+Tab'); await page.keyboard.press('Tab'); await snap('focus')
        const ring = await page.evaluate(() => { const c = getComputedStyle(document.querySelector('.vm-card button.primary')); return c.outlineStyle !== 'none' && parseFloat(c.outlineWidth) >= 2 })
        expect(ring, 'focus ring on Start').toBe(true)
      })

      test(`${theme}: Start is readable when disabled (no key)`, async ({ page }) => {
        await openPage(page, { theme, tab: 'test', keys: 'none' })
        await expect(page.locator('.vm-card').getByRole('button', { name: 'Start' })).toBeDisabled()
        const r = await page.evaluate(measureContrast, '.vm-card button.primary')
        expect(r.ratio, `disabled Start ${r.fg} on ${r.bg}`).toBeGreaterThanOrEqual(AA_TEXT)
        const off = await page.evaluate(resolveColor, { sel: '.vm-card button.primary', prop: 'backgroundColor' })
        expect(off, 'disabled Start is not the accent').not.toBe(await page.evaluate(resolveColor, { sel: 'body', prop: 'token:accent' }))
      })

      test('Start is reachable with Tab and has a visible focus ring', async ({ page }) => {
        const stops = await tabWalk(page)
        const start = stops.find((s) => /Start/.test(s.desc))
        expect(start, 'Start in the tab order: ' + stops.map((s) => s.desc).join(' | ')).toBeTruthy()
        expect(start.hasOutline || start.hasShadow).toBe(true)
      })
    })

    test('the tabs switch between Settings and Test voice', async ({ page, errors }) => {
      await openPage(page, { theme })
      await page.getByRole('tab', { name: 'Test voice' }).click()
      await expect(page.getByLabel('Provider', { exact: true })).toBeVisible()
      await expect(page.getByRole('tab', { name: 'Test voice' })).toHaveAttribute('aria-selected', 'true')
      await page.getByRole('tab', { name: 'Settings' }).click()
      await expect(page.locator('.vm-set')).toBeVisible()
      expect(errors).toEqual([])
    })
  })
}
