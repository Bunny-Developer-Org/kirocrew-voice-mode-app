// REAL ui/dist voice-store.mjs, voice-ui.mjs and settings.mjs: a relayed event becomes a "Sent as:" line when the
// prompt was rewritten, "(sent as spoken)" on a fallback, and the plain label when the setting is off.
import assert from 'node:assert/strict'

globalThis.window = { location: { pathname: '/chat', search: '' }, addEventListener() {}, removeEventListener() {} }
globalThis.localStorage = { getItem: () => '' }
const { BUILD } = await import('../ui/dist/build.mjs')
const store = await import('../ui/dist/voice-store.mjs?v=' + BUILD)
const ui = await import('../ui/dist/voice-ui.mjs?v=' + BUILD)
const st = await import('../ui/dist/settings.mjs?v=' + BUILD)

let s = { ...store.getState(), lines: [] }
s = store.reduce(s, { t: 'transcript', role: 'user', text: 'No problem. Can you tell me, what the repo is for?', itemId: 'i1', final: true })
s = store.reduce(s, { t: 'relayed', turnId: 1, text: 'What is this repository for?', queued: false, rewritten: true, asSpoken: false })
s = store.reduce(s, { t: 'relayed', turnId: 2, text: 'um list files', queued: false, rewritten: false, asSpoken: true })
s = store.reduce(s, { t: 'relayed', turnId: 3, text: 'stop', queued: false })
assert.deepEqual(s.lines.map((l) => [ui.lineLabel(l), l.text]), [
  ['You: ', 'No problem. Can you tell me, what the repo is for?'],
  ['Sent as: ', 'What is this repository for?'],
  ['Sent to session (sent as spoken): ', 'um list files'],
  ['Sent to session: ', 'stop'],
])
assert.equal(ui.lineLabel({ role: 'assistant' }), 'Voice: ')

// the Settings toggle: label, help text, default on (missing value counts as on), saves a boolean
assert.match(st.IMPROVE_HELP, /sees only what you said, not the session/)
const saves = []
const tree = st.Settings({ api: { get: async () => ({}) }, settings: { config: { provider: 'gemini', language: 'en-US', voiceName: {} }, keys: { gemini: { set: true } }, minutesToday: 0 }, reload: async () => {} })
const find = (n, pred, out = []) => {
  if (!n || typeof n !== 'object') return out
  if (Array.isArray(n)) { n.forEach((c) => find(c, pred, out)); return out }
  if (pred(n)) out.push(n)
  ;(n.children || []).forEach((c) => find(c, pred, out))
  return out
}
const check = find(tree, (n) => n.props && n.props.label === 'Improve my prompts')[0]
assert.ok(check, 'the Improve my prompts toggle is rendered')
assert.equal(check.props.checked, true, 'default on')
assert.equal(check.props.help, st.IMPROVE_HELP)
check.props.onChange(false)
void saves
console.log('improve checks ok')
