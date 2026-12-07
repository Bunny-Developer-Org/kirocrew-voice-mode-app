// Voice store: ONE VoiceClient per dashboard document, shared by every surface (session chip popover,
// side-panel tab, app page). It is a plain module singleton, so it outlives a popover that unmounts when
// the owner clicks elsewhere. The mic is released on: Stop, backend `closed` (idle/cap/model request),
// socket close, route (pathname) change, page hide, or a different session asking for the store.
import { VoiceClient, apiBase } from './voice-client.mjs?v=0.2.0+dev.20261207.1'
import { playCue, cueDurationMs } from './cues.mjs?v=0.2.0+dev.20261207.1'
export { BUILD } from './build.mjs?v=0.2.0+dev.20261207.1'

const NAV_POLL_MS = 1000
const listeners = new Set()
const blank = { status: 'idle', provider: '', lines: [], pending: null, pendingShownAt: 0, error: '', notice: '', meter: null,
  echo: null, tool: '', mic: null, ttfa: [], starting: false, sessionKey: '', stopReason: '' }
let state = { ...blank }
let client = null
let navTimer = null
let startPath = ''
let settingsCache = null
let readyCued = false  // the start cue played for this conversation
let cueEnded = false   // the end cue was handled for this conversation: at most one
const CUE_TAIL_MS = 250
let queryClient = null
const CHIP_QUERY = ['session-control-status'] // the host's query key prefix for chip status (first-load-0 `i0`)

export function getState() { return state }
export function subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn) }
function set(patch) { state = { ...state, ...patch }; listeners.forEach((fn) => { try { fn() } catch (_) { /* a listener must not break audio */ } }) }
export const isActive = (s = state) => s.starting || s.status === 'listening'

export function reduce(s, e) {
  switch (e.t) {
    case 'transcript': {
      const lines = s.lines.slice(-30)
      if (e.itemId) {
        // Grok: every event of one utterance carries the item id and the whole text so far. One line per item,
        // updated in place; a late `updated` after the final text, or a repeated `completed`, changes nothing.
        const i = lines.findIndex((l) => l.itemId === e.itemId && l.role === e.role)
        if (i >= 0) {
          const l = lines[i]
          if (l.final && e.final !== true) return s
          lines[i] = { ...l, text: e.text, final: l.final || e.final === true, done: l.done || e.final === true }
          return { ...s, lines }
        }
        lines.push({ role: e.role, text: e.text, itemId: e.itemId, final: e.final === true, done: e.final === true })
        return { ...s, lines }
      }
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
    case 'socket_closed': return { ...s, status: 'idle', starting: false, pending: null,
      error: e.code === 4001 ? 'Voice moved to a newer window or session.' : s.error }
    case 'error':
      // A start refusal arrives as an error with no `closed`/`state` after it: leave the connecting state,
      // or the UI would keep a dead socket and an open mic as "Connecting…" forever.
      return { ...s, error: e.message, starting: false, status: s.starting ? 'idle' : s.status }
    case 'pending': return { ...s, pending: e, pendingShownAt: Date.now() }
    case 'pending_cleared': return { ...s, pending: s.pending && s.pending.pendingId === e.pendingId ? null : s.pending }
    case 'relayed': return { ...s, lines: [...s.lines.slice(-30), { role: 'sent', text: e.text, queued: !!e.queued, done: true,
      rewritten: e.rewritten === true, asSpoken: e.asSpoken === true }] }
    case 'sent': return { ...s, pending: null, notice: `Sent to "${e.title}"` }
    case 'chip': return { ...s, chip: e.state }
    case 'sink': return { ...s, notice: e.result === 'fallback' ? 'Chosen speaker not found: playing on the system default.' : 'This window cannot pick a speaker: playing on the system default.' }
    case 'meter': return { ...s, meter: e }
    case 'echo': return { ...s, echo: e }
    case 'tool': return { ...s, tool: e.status === 'start' ? e.name : '' }
    case 'mic': return { ...s, mic: e }
    case 'ttfa': return { ...s, ttfa: [...s.ttfa.slice(-19), e.ms] }
    default: return s
  }
}

let qcError = ''
let refreshes = 0
let hostRefresh = null
// NOTE: useQueryClient() inside an app module returns the app's OWN client, not the host's: the host wraps every
// non-builtin app module in a per-app QueryClientProvider (first-load-0 `rge`/`nge(appId, sessionKey)`). The chip
// query lives in the host client, so invalidating ours never re-reads it (backend.log 2026-12-06: 22 refreshes,
// zero /api/status reads). Kept only as a harmless second path.
export function setQueryClient(qc, err) {
  if (qc && typeof qc.invalidateQueries === 'function') queryClient = qc
  else if (err) qcError = String(err).slice(0, 120)
}
// The chip popover's `onClose` prop is the host's `() => { setOpenSessionControl(null); refreshSessionControlStatuses() }`
// (main chunk `coe` / composer `onClose:()=>{xt(null),_t()}`), and refreshSessionControlStatuses invalidates the chip
// status query on the HOST client. Calling it again later is the only app-reachable way to make the host re-read.
// shortcut: it also closes whatever session-control popover is open at that moment (at most 2 controls exist);
// replace with a supported SDK refresh call if the host ever ships one.
export function setHostRefresh(fn) { if (typeof fn === 'function') hostRefresh = fn }
export function chipDiag() { return { qc: !!queryClient, host: !!hostRefresh, refreshes, err: qcError } }

// Ask the host to re-read the chip status (colour + detail). Throttled so a level change cannot flood the route.
let chipTimer = null
let chipLast = 0
export function refreshChip() {
  if (!queryClient && !hostRefresh) return
  const wait = Math.max(0, 250 - (Date.now() - chipLast))
  if (chipTimer) return
  chipTimer = setTimeout(() => {
    chipTimer = null
    chipLast = Date.now()
    refreshes += 1
    if (hostRefresh) {
      try { hostRefresh() } catch (err) { qcError = String(err && err.message ? err.message : err).slice(0, 120) }
    }
    if (queryClient) {
      try {
        queryClient.invalidateQueries({ queryKey: CHIP_QUERY, refetchType: 'all' })
      } catch (err) { qcError = String(err && err.message ? err.message : err).slice(0, 120) }
    }
  }, wait)
}

const outDevice = () => (settingsCache && settingsCache.config && settingsCache.config.outputDeviceId) || ''
const cuesOn = () => !settingsCache || !settingsCache.config || settingsCache.config.soundCues !== false

// Start cue: when the backend says ready, once per conversation. The uplink is muted while it sounds (and a short
// tail), so the mic never forwards it. A reconnect does not emit another `state: listening`, so no repeat.
function startCue() {
  if (readyCued || !cuesOn()) return
  readyCued = true
  if (client) client.muteUplink(cueDurationMs() + CUE_TAIL_MS)
  playCue('start', undefined, outDevice())
}

// End cue: at most one per conversation, after the mic is released. A start that never became ready gets it only
// when it failed (`failed` true); a plain user stop before ready stays silent.
function endCue(failed) {
  if (cueEnded) return
  cueEnded = true
  if (!cuesOn()) return
  if (readyCued || failed) playCue('end', undefined, outDevice())
}

function onEvent(e) {
  const wasStarting = state.starting
  set(reduce(state, e))
  // Start refusal: close the socket and release the mic; the backend sends no `closed` for it.
  if (e.t === 'error' && wasStarting) { cleanup(); endCue(true) }
  if (e.t === 'state' && e.state === 'listening') startCue()
  if (e.t === 'chip' || e.t === 'closed' || e.t === 'socket_closed' || e.t === 'error' || e.t === 'state') refreshChip()
  if ((e.t === 'chip' || e.t === 'state') && client) client.sendJson({ t: 'diag', ...chipDiag() })
  if (e.t === 'closed' || e.t === 'socket_closed') { cleanup(); endCue(true) }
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

// One source of truth for the default provider: the settings route. The Talk tab saves Gemini/Grok there (so the
// Settings tab and the Talk chip agree); the key-less test tone is never saved. Returns the fresh settings or null.
export const SAVED_PROVIDERS = ['gemini', 'grok', 'openai']
export async function saveProvider(api, provider) {
  if (!SAVED_PROVIDERS.includes(provider)) return null
  try {
    await api.put(`${apiBase}/settings`, { provider })
    return await loadSettings(api, true)
  } catch (err) {
    set({ error: 'Could not save the provider: ' + String(err && err.message ? err.message : err).slice(0, 160) })
    return null
  }
}

// Where the conversation lives: the route path plus the session the dashboard shows (`/chat?sid=<slot key>`,
// static/dist main chunk). Switching sessions keeps the path `/chat`, so the `sid` is part of the place.
export function placeOf(loc) {
  let sid = ''
  try { sid = new URLSearchParams(loc.search || '').get('sid') || '' } catch (_) { sid = '' }
  return loc.pathname + (sid ? '?sid=' + sid : '')
}

export async function start({ api, provider, sessionKey = '', halfDuplex = false, audio }) {
  if (isActive()) {
    // Never a silent no-op: say why nothing started.
    set({ error: 'Voice is already running' + (state.sessionKey ? ' for another session' : ' on the Voice page') + '; stop it first.' })
    return
  }
  readyCued = false
  cueEnded = false
  set({ ...blank, ttfa: state.ttfa, starting: true, status: 'connecting', sessionKey })
  client = new VoiceClient({ api, onEvent })
  startPath = placeOf(window.location)
  navTimer = setInterval(() => {
    const now = placeOf(window.location)
    if (now === startPath) return
    // A brand-new session gets its `sid` after creation: the same session settling its URL is not leaving it.
    const slot = sessionKey.startsWith('dashboard:') ? sessionKey.slice('dashboard:'.length) : sessionKey
    if (slot && now.endsWith('?sid=' + slot) && !startPath.includes('?sid=')) { startPath = now; return }
    stop('navigated away')
  }, NAV_POLL_MS)
  window.addEventListener('pagehide', onPageHide)
  try {
    await client.start({ provider, sessionKey, halfDuplex, audio: { ...(audio || {}), outputDeviceId: outDevice() } })
  } catch (err) {
    cleanup()
    endCue(true)
    set({ starting: false, status: 'idle', error: String(err && err.message ? err.message : err) })
  }
}

export function stop(reason = 'stopped') {
  const had = !!client
  if (client) client.stop()
  cleanup()
  if (had) endCue(false) // after the mic is released; a stop with nothing running is silent
  set({ status: 'idle', starting: false, pending: null, stopReason: reason })
  refreshChip()
}

// Chip click: start in place for this session with the provider from settings; no key -> Voice settings.
export async function startFromChip({ api, sessionKey, navigate, notify }) {
  let s
  try { s = await loadSettings(api, true) } catch (err) {
    const msg = 'Voice backend not reachable: ' + String(err && err.message ? err.message : err)
    set({ error: msg }); if (notify) notify(msg, { type: 'error' }); return
  }
  const provider = s.config.provider
  if (!(s.keys[provider] && s.keys[provider].set)) {
    if (notify) notify(`Voice: no API key set for ${provider}. Opening the Voice settings.`, { type: 'info' })
    if (navigate) navigate('/apps/voice-mode?tab=settings')
    return
  }
  clearError()
  refreshChip()
  await start({ api, provider, sessionKey, audio: { deviceId: localStorage.getItem('voice-mode.micDeviceId') || '', echoCancellation: true } })
  if (state.error && notify) notify('Voice: ' + state.error, { type: 'error' })
  refreshChip()
}

// A surface bound to session B asks for the store while it is attached to session A: end A first.
export function ensureSession(key) {
  // A conversation started on the Voice page has sessionKey '' and must also yield to a session's Talk chip.
  if (isActive() && key !== state.sessionKey) stop('session changed')
}

export function confirm(event) {
  return client && state.pending ? client.confirm(state.pending, event) : false
}
export function reject() { if (client && state.pending) client.reject(state.pending) }
export function ptt(down) { if (client) client.ptt(down) }
export function tone() { if (client) client.tone() }
