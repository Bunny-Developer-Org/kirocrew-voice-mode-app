// Runs the real voice-store.mjs under node with minimal browser stubs. Exit code 0 = all checks passed.
import assert from 'node:assert/strict'

const listeners = {}
globalThis.window = { location: { pathname: '/chat/a' }, addEventListener: (n, f) => { listeners[n] = f }, removeEventListener: (n) => { delete listeners[n] } }
globalThis.localStorage = { getItem: () => '' }
const store = await import('../ui/dist/voice-store.mjs')

// reducer
let s = { ...store.getState() }
s = store.reduce(s, { t: 'transcript', role: 'assistant', text: 'hel' })
s = store.reduce(s, { t: 'transcript', role: 'assistant', text: 'lo' })
assert.equal(s.lines.length, 1); assert.equal(s.lines[0].text, 'hello')
s = store.reduce(s, { t: 'transcript', role: 'user', text: 'how', cumulative: true })
s = store.reduce(s, { t: 'transcript', role: 'user', text: 'how are', cumulative: true })
assert.equal(s.lines.at(-1).text, 'how are')
s = store.reduce(s, { t: 'pending', pendingId: 'p1', nonce: 'n', title: 'T', text: 'x', keyTail: 'abcd1234' })
assert.equal(s.pending.pendingId, 'p1'); assert.ok(s.pendingShownAt > 0)
s = store.reduce(s, { t: 'pending_cleared', pendingId: 'other' }); assert.ok(s.pending, 'other id must not clear the card')
s = store.reduce(s, { t: 'pending_cleared', pendingId: 'p1' }); assert.equal(s.pending, null)
s = store.reduce(s, { t: 'pending', pendingId: 'p2', nonce: 'n', title: 'T', text: 'x' })
s = store.reduce(s, { t: 'closed', reason: 'idle' })
assert.equal(s.pending, null); assert.equal(s.status, 'idle'); assert.equal(s.stopReason, 'idle')

s = store.reduce(s, { t: 'relayed', turnId: 1, text: 'run the tests', queued: true })
assert.equal(s.lines.at(-1).role, 'sent'); assert.equal(s.lines.at(-1).queued, true)

// A start refusal (no key / daily cap) is an error with no following closed/state: it must leave the
// connecting state so the store does not keep a dead socket and an open mic as "Connecting…" forever.
const e = store.reduce({ ...store.getState(), starting: true, status: 'connecting' },
  { t: 'error', message: 'daily minute cap reached' })
assert.equal(e.starting, false); assert.equal(e.status, 'idle'); assert.equal(e.error, 'daily minute cap reached')

// start failure path: no WebSocket in node -> error is reported, state is clean, nothing is left running
const api = { post: async () => ({ port: 1, ticket: 't' }), get: async () => ({}) }
await store.start({ api, provider: 'test', sessionKey: 'dashboard:chat-1' })
assert.equal(store.isActive(), false)
assert.ok(store.getState().error, 'start failure must surface an error')
assert.equal(listeners.pagehide, undefined, 'pagehide listener removed after a failed start')

// backend start refusal after the socket + mic are open: the error must close both and leave idle
let micStops = 0
let audioCloses = 0
class FakeTrack { getSettings() { return { echoCancellation: true } } stop() { micStops += 1 } }
class FakeNode {
  constructor() { this.port = { postMessage() {}, onmessage: null } }
  connect() {} disconnect() {}
}
class FakeAudioContext {
  constructor() { this.state = 'running'; this.sampleRate = 24000; this.destination = {}; this.audioWorklet = { addModule: async () => {} } }
  async resume() {} async close() { audioCloses += 1 }
  createMediaStreamSource() { return { connect() {} } }
}
Object.defineProperty(globalThis, 'navigator', { configurable: true,
  value: { mediaDevices: { getUserMedia: async () => {
    const track = new FakeTrack()
    return { getAudioTracks: () => [track], getTracks: () => [track] }
  } } } })
globalThis.AudioContext = FakeAudioContext
globalThis.AudioWorkletNode = FakeNode
let fakeWs = null
class FakeWebSocket {
  constructor() {
    this.readyState = 0; this.bufferedAmount = 0; this.sent = []; fakeWs = this
    setTimeout(() => { this.readyState = 1; this.onopen && this.onopen() }, 0)
  }
  send(d) { this.sent.push(d) }
  close() {
    if (this.readyState === 3) return
    this.readyState = 3
    this.onclose && this.onclose({ code: 1000 })
  }
}
globalThis.WebSocket = FakeWebSocket
await store.start({ api, provider: 'test', sessionKey: 'dashboard:chat-1' })
assert.equal(store.isActive(), true, 'socket and mic open while waiting for the backend')
assert.ok(store.getState().mic, 'mic is open after start')
assert.ok(fakeWs && fakeWs.sent.some((d) => typeof d === 'string' && d.includes('"t":"start"')))
fakeWs.onmessage({ data: JSON.stringify({ t: 'error', message: 'daily minute cap reached' }) })
assert.equal(store.isActive(), false)
assert.equal(store.getState().starting, false)
assert.equal(store.getState().status, 'idle')
assert.equal(store.getState().error, 'daily minute cap reached')
assert.equal(micStops, 1, 'the mic track is stopped on a start refusal')
assert.equal(fakeWs.readyState, 3, 'the socket is closed on a start refusal')
assert.equal(listeners.pagehide, undefined, 'pagehide listener removed on a start refusal')

// ensureSession and stop are safe when idle
store.ensureSession('other'); store.stop('x')
assert.equal(store.isActive(), false)
store.clearError(); assert.equal(store.getState().error, '')
// chip refresh: invalidates the host's session-control-status query, throttled
const calls = []
store.setQueryClient({ invalidateQueries: (q) => calls.push(q) })
store.refreshChip(); store.refreshChip(); store.refreshChip()
await new Promise((r) => setTimeout(r, 300))
assert.equal(calls.length, 1, 'three refreshes inside the throttle window make one invalidation')
assert.deepEqual(calls[0], { queryKey: ['session-control-status'], refetchType: 'all' })
assert.deepEqual(store.chipDiag(), { qc: true, host: false, refreshes: 1, err: '' })
// the host re-reads the chip only through the popover's onClose (host client); the store keeps it and calls it
let hostCalls = 0
store.setHostRefresh(() => { hostCalls += 1 })
store.setHostRefresh('not a function') // ignored
store.refreshChip(); store.refreshChip()
await new Promise((r) => setTimeout(r, 300))
assert.equal(hostCalls, 1, 'coalesced into one host re-read')
assert.equal(calls.length, 2, 'the app-client path still runs too')
store.setHostRefresh(() => { throw new Error('host gone') })
store.refreshChip()
await new Promise((r) => setTimeout(r, 300))
assert.equal(store.chipDiag().err, 'host gone', 'a throwing host callback is caught and reported')
assert.equal(store.chipDiag().host, true)

// chip start without a key goes to settings and never opens the mic
let went = ''
let note = ''
await store.startFromChip({ api: { get: async () => ({ config: { provider: 'grok' }, keys: { grok: { set: false } } }) },
  sessionKey: 'dashboard:chat-1', navigate: (p) => { went = p }, notify: (m) => { note = m } })
assert.equal(went, '/apps/voice-mode?tab=settings'); assert.ok(note.includes('no API key'))
assert.equal(store.isActive(), false)
// placeOf: session switches keep the path /chat; the sid is part of the place
assert.equal(store.placeOf({ pathname: '/chat', search: '?sid=chat-1&x=2' }), '/chat?sid=chat-1')
assert.equal(store.placeOf({ pathname: '/apps/voice-mode', search: '' }), '/apps/voice-mode')
// socket closed by a newer window: explain it
let r = store.reduce({ ...store.getState() }, { t: 'socket_closed', code: 4001 })
assert.ok(r.error.includes('newer window'))
console.log('store checks ok')
