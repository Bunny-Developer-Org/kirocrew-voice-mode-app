// Loads the REAL ui/dist/voice-store.mjs and replays recorded-shape transcript event sequences through its reducer,
// then exercises saveProvider against a fake settings route. Exit 0 = all checks passed.
import assert from 'node:assert/strict'

globalThis.window = { location: { pathname: '/apps/voice-mode', search: '' }, addEventListener() {}, removeEventListener() {} }
globalThis.localStorage = { getItem: () => '' }
const { BUILD } = await import('../ui/dist/build.mjs')
const store = await import('../ui/dist/voice-store.mjs?v=' + BUILD)

const run = (events) => events.reduce((s, e) => store.reduce(s, { t: 'transcript', ...e }), { ...store.getState(), lines: [] })
const you = (s) => s.lines.filter((l) => l.role === 'user').map((l) => l.text)

// Grok, shaped like the docs' events and the owner's 18:47 screenshot: cumulative `updated`, `completed`, a late
// `updated` after `completed` (docs example ids: completed event_2122 < updated event_2123), and a repeated `completed`.
const grok = [
  { role: 'assistant', text: "Hi, I'm ready. What would you like to do?" },
  { role: 'user', itemId: 'msg_001', text: "Uh, what's", cumulative: true },
  { role: 'user', itemId: 'msg_001', text: "Uh, what's your", cumulative: true },
  { role: 'user', itemId: 'msg_001', text: "Uh, what's your name?", cumulative: true, final: true },
  { role: 'user', itemId: 'msg_001', text: "Uh, what's your name", cumulative: true }, // late updated: ignored
  { role: 'assistant', text: "I'm Grok Voice." },
  { role: 'user', itemId: 'msg_002', text: 'Um, alright.', cumulative: true, final: true },
  { role: 'user', itemId: 'msg_002', text: 'Um, alright.', cumulative: true, final: true }, // repeated completed
  { role: 'assistant', text: 'Take your time.' },
]
let s = run(grok)
assert.deepEqual(you(s), ["Uh, what's your name?", 'Um, alright.'], 'one line per Grok utterance, final text kept')
assert.equal(s.lines.length, 5)
assert.ok(s.lines.filter((l) => l.role === 'user').every((l) => l.done), 'final lines are closed')

// a Grok line still updates in place after the voice started answering (item key, not "last line")
s = run([
  { role: 'user', itemId: 'msg_9', text: 'Open the', cumulative: true },
  { role: 'assistant', text: 'Sure' },
  { role: 'user', itemId: 'msg_9', text: 'Open the settings', cumulative: true, final: true },
])
assert.deepEqual(you(s), ['Open the settings'])

// Gemini (no item id): chunks append to the open line, a new turn opens a new line (unchanged behaviour)
s = run([
  { role: 'user', text: 'Hi. Do you know' },
  { role: 'user', text: ' what is your name?' },
  { role: 'assistant', text: "I'm your assistant." },
  { role: 'user', text: 'All right.' },
])
assert.deepEqual(you(s), ['Hi. Do you know what is your name?', 'All right.'])

// provider persistence: Gemini/Grok go to the settings route; the test tone does not
const puts = []
let saved = 'gemini'
const api = {
  put: async (url, body) => { puts.push([url, body]); saved = body.provider },
  get: async () => ({ config: { provider: saved }, keys: {} }),
}
const fresh = await store.saveProvider(api, 'grok')
assert.deepEqual(puts, [['/apps/voice-mode/api/settings', { provider: 'grok' }]])
assert.equal(fresh.config.provider, 'grok')
assert.equal((await store.loadSettings(api)).config.provider, 'grok', 'the cached settings the chip uses changed too')
assert.equal(await store.saveProvider(api, 'test'), null)
assert.equal(puts.length, 1, 'test tone is not saved')
assert.equal((await store.saveProvider(api, 'openai')).config.provider, 'openai', 'OpenAI Realtime is saved as the default provider too')
puts.pop()
const bad = await store.saveProvider({ put: async () => { throw new Error('HTTP 400 invalid_setting') } }, 'gemini')
assert.equal(bad, null)
assert.ok(store.getState().error.includes('HTTP 400 invalid_setting'))
console.log('transcript checks ok')
