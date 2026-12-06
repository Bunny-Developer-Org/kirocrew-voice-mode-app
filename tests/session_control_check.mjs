// Loads the REAL ui/dist/session-control.mjs (and, unless VM_STALE_STORE=1, the REAL voice-store.mjs) under node,
// with only the host modules stubbed, and clicks Talk once. Exit code 0 = checks passed.
import assert from 'node:assert/strict'

globalThis.window = { location: { pathname: '/chat', search: '?sid=chat-1' }, addEventListener() {}, removeEventListener() {} }
globalThis.localStorage = { getItem: () => '' }
let settingsReads = 0
globalThis.__fakeApi = { get: async () => { settingsReads += 1; return { config: { provider: 'gemini' }, keys: { gemini: { set: false } } } } }
globalThis.__fakeQueryClient = { invalidateQueries() {} }

const stale = process.env.VM_STALE_STORE === '1'
const { default: TalkToggle } = await import('../ui/dist/session-control.mjs')
let closes = 0
const onClose = () => { closes += 1 }
assert.doesNotThrow(() => TalkToggle({ session: { sessionKey: 'dashboard:chat-1' }, onClose }))
await new Promise((r) => setTimeout(r, 50))
assert.equal(closes, 1, 'the popover is closed once on click')
if (stale) {
  const old = await import('./node_stubs/stale-store.mjs')
  assert.equal(old.started, 1, 'Talk start still runs with an older store that lacks setHostRefresh')
} else {
  const { BUILD } = await import('../ui/dist/build.mjs')
  const store = await import('../ui/dist/voice-store.mjs?v=' + BUILD) // the same instance session-control imports
  assert.equal(store.chipDiag().host, true, 'the real store registered the host onClose')
  assert.equal(settingsReads, 1, 'Talk start ran (settings read)')
  assert.equal(globalThis.__navigated, '/apps/voice-mode?tab=settings', 'no key -> settings: the start path was reached')
}
console.log('session-control checks ok' + (stale ? ' (stale store)' : ''))
