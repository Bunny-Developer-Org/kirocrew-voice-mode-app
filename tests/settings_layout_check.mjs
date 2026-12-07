// Loads the REAL ui/dist/settings.mjs (host modules stubbed by node_stubs/hooks.mjs), renders the whole Settings page by
// calling its function components, and checks the row layout: switches for booleans, segmented choices, masked keys with
// badges, labelled rows and the narrow-width rules. Nothing under test is mocked. Exit 0 = all passed.
import assert from 'node:assert/strict'

globalThis.window = { location: { pathname: '/apps/voice-mode', search: '' }, addEventListener() {}, removeEventListener() {} }
Object.defineProperty(globalThis, 'navigator', { value: { mediaDevices: undefined }, configurable: true })
const st = await import('../ui/dist/settings.mjs')

// expand function components into plain { type, props, children } nodes
const render = (n) => {
  if (n == null || n === false) return null
  if (typeof n === 'string' || typeof n === 'number') return String(n)
  if (Array.isArray(n)) return n.map(render).filter((x) => x !== null)
  if (typeof n.type === 'function') return render(n.type({ ...n.props, children: n.children }))
  return { type: n.type, props: n.props, children: (n.children || []).flat(Infinity).map(render).flat(Infinity).filter((x) => x !== null) }
}
const text = (n) => (n == null ? '' : typeof n === 'string' ? n : Array.isArray(n) ? n.map(text).join('') : text(n.children))
const find = (n, pred, out = []) => {
  if (!n || typeof n === 'string') return out
  if (Array.isArray(n)) { n.forEach((c) => find(c, pred, out)); return out }
  if (pred(n)) out.push(n)
  n.children.forEach((c) => find(c, pred, out))
  return out
}
const cls = (n, c) => n.props && typeof n.props.className === 'string' && n.props.className.split(/\s+/).includes(c)

const saves = []
const config = { provider: 'gemini', geminiTier: 'paid', language: 'en-US', transcriptionLanguages: [], followSpokenLanguage: true,
  audioOutput: 'headset', voiceName: { gemini: '', grok: '', openai: '' }, outputDeviceId: '', soundCues: true, greeting: false, improvePrompts: true,
  confirmBeforeSending: false, allowOtherSessions: false, idleMinutes: 3, dailyCapMinutes: 60 }
const api = { get: async () => ({}), put: async (url, body) => { saves.push(body) }, del: async () => {} }
const keys = { gemini: { set: true, last4: 'wxyz' }, grok: { set: false }, openai: { set: false } }
const tree = render(st.Settings({ api, settings: { config, keys, minutesToday: 4 }, reload: async () => {} }))

// grouped cards: every section has a heading above one bordered card
const sections = find(tree, (n) => cls(n, 'vm-sec'))
assert.deepEqual(sections.map((s) => s.children[0].children.join('')).filter(Boolean),
  ['Provider and keys', 'Languages', 'Audio', 'Behavior', 'Diagnostics'].filter((x) => x !== 'x'), 'sections in order (usage loads later)')
for (const s of sections) assert.equal(find(s, (n) => cls(n, 'vm-card')).length >= 1, true, 'section has a card')

// booleans are switches with a label and helper text, and clicking flips the saved value
const sw = find(tree, (n) => n.type === 'button' && n.props.role === 'switch')
const names = sw.map((b) => text(find(tree, (n) => n.type === 'label' && n.props.htmlFor === b.props.id)[0]))
assert.deepEqual(names, ['Follow the language I speak', 'Sound cues', 'Spoken greeting', 'Improve my prompts', 'Confirm before sending', 'Allow other sessions'])
assert.equal(find(tree, (n) => n.type === 'input' && n.props.type === 'checkbox' && !n.props.id.includes('lang-')).length, 0, 'no loose checkbox rows')
assert.deepEqual(sw.map((b) => b.props['aria-checked']), [true, true, false, true, false, false])
for (const b of sw) assert.ok(find(tree, (n) => n.props && n.props.id === b.props['aria-describedby']).length === 1, 'switch is described by its helper text')
sw[2].props.onClick(); await Promise.resolve()
assert.deepEqual(saves.pop(), { greeting: true })
sw[1].props.onClick(); await Promise.resolve()
assert.deepEqual(saves.pop(), { soundCues: false })

// segmented choices: provider, key tier, echo handling
const groups = find(tree, (n) => n.props && n.props.role === 'radiogroup')
assert.equal(groups.length, 3)
const providerGroup = groups[0]
const radios = providerGroup.children
assert.deepEqual(radios.map(text), ['Gemini 4 Live', 'Grok Voice 3.0', 'OpenAI Realtime'])
assert.deepEqual(radios.map((r) => r.props['aria-checked']), [true, false, false])
radios[1].props.onClick(); await Promise.resolve()
assert.deepEqual(saves.pop(), { provider: 'grok' })
radios[0].props.onKeyDown({ key: 'ArrowRight', preventDefault() {} }); await Promise.resolve()
assert.deepEqual(saves.pop(), { provider: 'grok' }, 'arrow keys move the choice')
radios[2].props.onClick(); await Promise.resolve()
assert.deepEqual(saves.pop(), { provider: 'openai' })
for (const g of groups) assert.ok(find(tree, (n) => n.props && n.props.id === g.props['aria-labelledby']).length === 1, 'group is labelled by its row label')

// key fields stay masked and carry saved / not set badges
const pw = find(tree, (n) => n.type === 'input' && n.props.autoComplete === 'off')
assert.deepEqual(pw.map((p) => p.props.type), ['password', 'password', 'password', 'password'])
const badges = find(tree, (n) => cls(n, 'vm-badge')).map(text)
assert.deepEqual(badges, ['Saved …wxyz', 'Not set', 'Not set', 'Not set'])
assert.ok(find(tree, (n) => n.props && n.props.id && /okey/.test(n.props.id) && n.type === 'input').length === 1, 'OpenAI key field')
assert.ok(find(tree, (n) => n.props && n.props.id && /akey/.test(n.props.id) && n.type === 'input').length === 1, 'Anthropic key field')
assert.match(text(tree), /Model: gpt-realtime-2\.1\./, 'model note')
assert.match(text(tree), /your spoken words go to Anthropic \(claude-haiku-5-5\)/, 'Anthropic note')

// info icons: focusable, named, with the tooltip text
const infos = find(tree, (n) => cls(n, 'vm-info'))
assert.ok(infos.length >= 5)
for (const i of infos) { assert.equal(i.props.tabIndex, 0); assert.match(i.props['aria-label'], /^More information: ./); assert.ok(i.props['data-tip']) }

// every row has a label on the left and its control on the right
const rows = find(tree, (n) => cls(n, 'vm-row'))
assert.ok(rows.length >= 18, 'rows: ' + rows.length)
for (const r of rows) {
  assert.equal(r.children.length >= 2 || cls(r.children[0], 'vm-rl'), true)
  assert.ok(find(r.children[0], (n) => (n.type === 'label' || cls(n, 'vm-lbl'))).length >= 1, 'row has a label: ' + text(r).slice(0, 40))
}

// getting started stays above the first section; no key -> full block
const none = render(st.Settings({ api, settings: { config, keys: { gemini: { set: false }, grok: { set: false } }, minutesToday: 0 }, reload: async () => {} }))
assert.equal(text(find(none, (n) => n.props && n.props['aria-label'] === 'Getting started')[0]).startsWith('Getting started'), true)

// narrow widths: rows stack below 560px, switches stay beside their label, inputs fill the width
const media = st.CSS.match(/@media \(max-width:560px\)\{(.*)\}\s*$/s)[1]
assert.match(media, /\.vm-row:not\(\.tog\)\{flex-direction:column/)
assert.match(media, /\.vm-sel\{width:100%\}/)
assert.match(st.CSS, /\.vm-row\.tog\{flex-wrap:nowrap\}/)
console.log('settings layout checks ok')
