// Voice store: ONE VoiceClient per dashboard document, shared by every surface (session chip popover,
// side-panel tab, app page). It is a plain module singleton, so it outlives a popover that unmounts when
// the owner clicks elsewhere. The mic is released on: Stop, backend `closed` (idle/cap/model request),
// socket close, route (pathname) change, page hide, or a different session asking for the store.
import { VoiceClient, apiBase } from './voice-client.mjs'

const NAV_POLL_MS = 1000
const listeners = new Set()
const blank = { status: 'idle', provider: '', lines: [], pending: null, pendingShownAt: 0, error: '', notice: '', meter: null,
  echo: null, tool: '', mic: null, ttfa: [], starting: false, sessionKey: '', stopReason: '' }
let state = { ...blank }
let client = null
let navTimer = null
let startPath = ''
let settingsCache = null

export function getState() { return state }
export function subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn) }
function set(patch) { state = { ...state, ...patch }; listeners.forEach((fn) => { try { fn() } catch (_) { /* a listener must not break audio */ } }) }
export const isActive = (s = state) => s.starting || s.status === 'listening'

export function reduce(s, e) {
  switch (e.t) {
    case 'transcript': {
      const lines = s.lines.slice(-30)
      const last = lines[lines.length - 1]
      if (last && last.role === e.role && !last.done) {
        // Cumulative events (Grok user "updated") replace the open line; the rest append.
        lines[lines.length - 1] = { ...last, text: e.cumulative ? e.text : last.text + e.text, done: e.final === true }
      } else lines.push({ role: e.role, text: e.text, done: e.final === true })
      return { ...s, lines }
    }
    case 'turn_complete': return { ...s, lines: s.lines.map((l) => ({ ...l, done: true })) }
    case 'state': return { ...s, status: e.state, provider: e.provider, starting: false }
    case 'closed': return { ...s, status: 'idle', starting: false, pending: null, stopReason: e.reason || '' }
    case 'socket_closed': return { ...s, status: 'idle', starting: false, pending: null }
    case 'error': return { ...s, error: e.message }
    case 'pending': return { ...s, pending: e, pendingShownAt: Date.now() }
    case 'pending_cleared': return { ...s, pending: s.pending && s.pending.pendingId === e.pendingId ? null : s.pending }
    case 'relayed': return { ...s, lines: [...s.lines.slice(-30), { role: 'sent', text: e.text, queued: !!e.queued, done: true }] }
    case 'sent': return { ...s, pending: null, notice: `Sent to "${e.title}"` }
    case 'meter': return { ...s, meter: e }
    case 'echo': return { ...s, echo: e }
    case 'tool': return { ...s, tool: e.status === 'start' ? e.name : '' }
    case 'mic': return { ...s, mic: e }
    case 'ttfa': return { ...s, ttfa: [...s.ttfa.slice(-19), e.ms] }
    default: return s
  }
}

function onEvent(e) {
  set(reduce(state, e))
  if (e.t === 'closed' || e.t === 'socket_closed') cleanup()
}

function cleanup() {
  if (navTimer) { clearInterval(navTimer); navTimer = null }
  window.removeEventListener('pagehide', onPageHide)
  if (client) { const c = client; client = null; c.close() } // closes the mic too, and frees the backend's single /ws slot
}

function onPageHide() { stop('page hidden') }

export async function loadSettings(api, force = false) {
  if (!force && settingsCache) return settingsCache
  settingsCache = await api.get(`${apiBase}/settings`)
  return settingsCache
}
export function clearError() { if (!isActive()) set({ error: '', notice: '', stopReason: '' }) }
export function invalidateSettings() { settingsCache = null }

export async function start({ api, provider, sessionKey = '', halfDuplex = false, audio }) {
  if (isActive()) return
  set({ ...blank, ttfa: state.ttfa, starting: true, status: 'connecting', sessionKey })
  client = new VoiceClient({ api, onEvent })
  startPath = window.location.pathname
  navTimer = setInterval(() => { if (window.location.pathname !== startPath) stop('navigated away') }, NAV_POLL_MS)
  window.addEventListener('pagehide', onPageHide)
  try {
    await client.start({ provider, sessionKey, halfDuplex, audio })
  } catch (err) {
    cleanup()
    set({ starting: false, status: 'idle', error: String(err && err.message ? err.message : err) })
  }
}

export function stop(reason = 'stopped') {
  if (client) client.stop()
  cleanup()
  set({ status: 'idle', starting: false, pending: null, stopReason: reason })
}

// A surface bound to session B asks for the store while it is attached to session A: end A first.
export function ensureSession(key) {
  if (isActive() && state.sessionKey && key && key !== state.sessionKey) stop('session changed')
}

export function confirm(event) {
  return client && state.pending ? client.confirm(state.pending, event) : false
}
export function reject() { if (client && state.pending) client.reject(state.pending) }
export function ptt(down) { if (client) client.ptt(down) }
export function tone() { if (client) client.tone() }
