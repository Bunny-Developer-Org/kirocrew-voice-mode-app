// Loads the REAL ui/dist/index.mjs and settings.mjs (host modules stubbed by node_stubs/hooks.mjs) and checks the
// tab default, the test-page intro, getting-started visibility, and the button hover CSS. Exit 0 = all passed.
import assert from 'node:assert/strict'

globalThis.window = { location: { pathname: '/apps/voice-mode', search: '' }, addEventListener() {}, removeEventListener() {} }
globalThis.localStorage = { getItem: () => '' }
const page = await import('../ui/dist/index.mjs')
const st = await import('../ui/dist/settings.mjs')

// walk a createElement tree (stub) and collect text
const text = (n) => (n == null || n === false ? '' : typeof n === 'string' ? n : Array.isArray(n) ? n.map(text).join('') : text(n.children))
const find = (n, pred, out = []) => {
  if (!n || typeof n !== 'object') return out
  if (Array.isArray(n)) { n.forEach((c) => find(c, pred, out)); return out }
  if (pred(n)) out.push(n)
  ;(n.children || []).forEach((c) => find(c, pred, out))
  return out
}

// tabs: Settings first and default; ?tab=test (and the old ?tab=talk) open the test page
assert.deepEqual(page.TABS, [['settings', 'Settings'], ['test', 'Test voice']])
assert.equal(page.initialTab(''), 'settings')
assert.equal(page.initialTab('?tab=settings'), 'settings')
assert.equal(page.initialTab('?tab=test'), 'test')
assert.equal(page.initialTab('?tab=talk'), 'test')
assert.equal(page.initialTab('?session=dashboard:chat-1'), 'settings')
assert.match(page.TEST_INTRO, /not connected to a session/)
assert.match(page.TEST_INTRO, /click Talk in the bar under the message box/)

// the page renders Settings first, with the tab buttons in order
const tree = page.default()
const tabs = find(tree, (n) => n.props && n.props.role === 'tab')
assert.deepEqual(tabs.map(text), ['Settings', 'Test voice'])
assert.equal(tabs[0].props['aria-selected'], true)

// getting started: full while no key is set, one line + link once a key is saved, full again when opened
const none = { gemini: { set: false }, grok: { set: false } }
const one = { gemini: { set: true, last4: 'abcd' }, grok: { set: false } }
assert.equal(st.hasAnyKey(none), false); assert.equal(st.hasAnyKey(one), true)
let g = st.GettingStarted({ keys: none, open: false, onToggle: () => {} })
assert.equal(g.type, 'section')
assert.equal(find(g, (n) => n.type === 'li').length, 3)
assert.match(text(g), /Add a Gemini, Grok or OpenAI API key/)
assert.equal(find(g, (n) => n.type === 'button').length, 0, 'no Hide while no key is set')
let toggled = null
g = st.GettingStarted({ keys: one, open: false, onToggle: (v) => { toggled = v } })
assert.notEqual(g.type, 'section')
const link = find(g, (n) => n.type === 'button')[0]
assert.equal(text(link), 'Show getting started')
link.props.onClick(); assert.equal(toggled, true)
g = st.GettingStarted({ keys: one, open: true, onToggle: (v) => { toggled = v } })
assert.equal(g.type, 'section')
const hide = find(g, (n) => n.type === 'button')[0]
hide.props.onClick(); assert.equal(toggled, false)

// Settings renders the getting-started block before the first section
const s = st.Settings({ api: { get: async () => ({}) }, settings: { config: { provider: 'gemini', language: 'en-US', voiceName: {} }, keys: none, minutesToday: 0 }, reload: async () => {} })
const kids = s.children.filter(Boolean)
const gsIndex = kids.findIndex((n) => n.type === st.GettingStarted)
const firstSection = kids.findIndex((n) => n.props && n.props.title === 'Provider and keys')
assert.ok(gsIndex >= 0 && gsIndex < firstSection, 'Getting started sits above Provider and keys')

// hover CSS: the active (primary) button keeps the accent background / accent-fg text on hover, active and
// focus, with a selector that outranks the generic hover rule (the 0.1.2 bug: white text on --bg-hover).
const css = st.CSS
const rule = (sel) => { const m = css.match(new RegExp(sel.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '[^{]*\\{([^}]*)\\}')); return m && m[1] }
const primaryHover = rule('.vm-btn.primary:hover:not(:disabled)')
assert.ok(primaryHover, 'primary hover rule exists')
assert.match(primaryHover, /background:var\(--accent,/)
assert.match(primaryHover, /color:var\(--accent-fg,/)
assert.doesNotMatch(primaryHover, /--bg-hover|--accent-hover/, 'no token pair that fails AA in light themes')
for (const sel of ['.vm-btn.primary:active:not(:disabled)', '.vm-btn.primary:focus-visible']) assert.ok(css.includes(sel), sel)
const spec = (sel) => (sel.match(/\.[a-z-]+|:[a-z-]+/g) || []).length
assert.ok(spec('.vm-btn.primary:hover:not(:disabled)') > spec('.vm-btn:hover:not(:disabled)'))
assert.match(rule('.vm-btn:hover:not(:disabled)'), /color:var\(--text,/, 'inactive hover keeps the normal text colour')
console.log('onboarding checks ok')
