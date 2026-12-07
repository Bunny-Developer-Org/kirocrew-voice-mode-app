// Client diagnostics -> backend.log via the signed app route POST /api/clientlog. Small, capped, rate-limited, and it
// never throws: logging must not be able to break Talk. Fields are build ids, module names, event names, error
// messages and the first stack frames; never transcripts, keys or session text.
import { BUILD, PAGE_ID } from './build.mjs?v=0.2.0+dev.20261207.5'

export const MAX_MSG = 200
export const MAX_FRAMES = 3
export const MAX_KEYS = 40
export const MAX_PER_MINUTE = 20
const BASE = '/apps/voice-mode/api'

const clip = (v, n) => String(v === undefined || v === null ? '' : v).replace(/[\u0000-\u001f\u007f]+/g, ' ').slice(0, n)

// Pure: the payload the route receives. Exported for tests.
export function buildPayload({ module = '', event = '', error = null, msg = '', storeBuild = '', keys = [] } = {}) {
  const err = error || null
  const stack = err && typeof err.stack === 'string'
    ? err.stack.split('\n').slice(1, 1 + MAX_FRAMES).map((l) => clip(l.trim(), 160)) : []
  return {
    build: clip(BUILD, 40),
    page: clip(PAGE_ID, 16),
    module: clip(module, 32),
    event: clip(event, 24),
    msg: clip(err ? (err.message || err) : msg, MAX_MSG),
    stack,
    storeBuild: clip(storeBuild, 40),
    keys: (Array.isArray(keys) ? keys : []).slice(0, MAX_KEYS).map((k) => clip(k, 32)),
  }
}

let api = null
const queue = []
const sentAt = []

// The scoped API client only exists inside a component; module-load events wait in a short queue until one arrives.
export function setApi(a) {
  if (!a || typeof a.post !== 'function') return
  api = a
  while (queue.length) send(queue.shift())
}

function send(payload) {
  const now = Date.now()
  while (sentAt.length && now - sentAt[0] > 60000) sentAt.shift()
  if (sentAt.length >= MAX_PER_MINUTE) return false
  sentAt.push(now)
  try {
    const p = api.post(`${BASE}/clientlog`, payload)
    if (p && typeof p.catch === 'function') p.catch(() => {})
  } catch (_) { /* never surface a logging failure */ }
  return true
}

export function clientLog(fields) {
  try {
    const payload = buildPayload(fields)
    if (!api) { if (queue.length < 10) queue.push(payload); return false }
    return send(payload)
  } catch (_) { return false }
}

// Page-level visibility changes, once per page (cheap; rate-limited with everything else).
const g = typeof globalThis !== 'undefined' ? globalThis : {}
if (!g.__voiceModeVisLog && typeof document !== 'undefined' && document.addEventListener) {
  g.__voiceModeVisLog = true
  document.addEventListener('visibilitychange', () => clientLog({ module: 'page', event: 'vis-' + document.visibilityState }))
}
