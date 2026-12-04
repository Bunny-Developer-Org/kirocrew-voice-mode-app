// Voice Mode page. Hand-written ESM (no JSX, no bundler): the only imports are host modules
// the dashboard import map provides ('react', '@kirocrew/app-sdk'), plus the sibling client.
import React, { useCallback, useEffect, useRef, useState } from 'react'
import { useAppApi } from '@kirocrew/app-sdk'
import { VoiceClient, apiBase } from './voice-client.mjs'

const h = React.createElement
const box = { border: '1px solid rgba(128,128,128,.35)', borderRadius: 8, padding: 12, marginBottom: 12 }
const row = { display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginBottom: 8 }
const btn = { padding: '6px 12px', borderRadius: 6, border: '1px solid rgba(128,128,128,.5)', cursor: 'pointer', background: 'transparent', color: 'inherit' }
const LS = { mic: 'voice-mode.micDeviceId' }

function useClient(api, dispatch) {
  const ref = useRef(null)
  if (!ref.current) ref.current = new VoiceClient({ api, onEvent: dispatch })
  useEffect(() => () => ref.current && ref.current.close(), [])
  return ref.current
}

function reduce(state, e) {
  switch (e.t) {
    case 'transcript': {
      const lines = state.lines.slice(-60)
      const last = lines[lines.length - 1]
      if (last && last.role === e.role && !last.done) {
        // Cumulative events (Grok user "updated") replace the open line; the rest append.
        const text = e.cumulative ? e.text : last.text + e.text
        lines[lines.length - 1] = { ...last, text, done: e.final === true }
      } else lines.push({ role: e.role, text: e.text, done: e.final === true })
      return { ...state, lines }
    }
    case 'turn_complete': return { ...state, lines: state.lines.map((l) => ({ ...l, done: true })) }
    case 'state': return { ...state, status: e.state, provider: e.provider }
    case 'closed': return { ...state, status: 'closed:' + e.reason, pending: null }
    case 'socket_closed': return { ...state, status: 'socket closed' }
    case 'error': return { ...state, error: e.message }
    case 'pending': return { ...state, pending: e }
    case 'pending_cleared': return { ...state, pending: state.pending && state.pending.pendingId === e.pendingId ? null : state.pending }
    case 'sent': return { ...state, pending: null, notice: `Sent to "${e.title}"` }
    case 'meter': return { ...state, meter: e }
    case 'echo': return { ...state, echo: e }
    case 'tool': return { ...state, tool: e.status === 'start' ? e.name : '' }
    case 'mic': return { ...state, mic: e }
    case 'ttfa': return { ...state, ttfa: [...state.ttfa.slice(-19), e.ms] }
    default: return state
  }
}
const init = { status: 'idle', provider: '', lines: [], pending: null, error: '', notice: '', meter: null, echo: null, tool: '', mic: null, ttfa: [] }

function median(a) { if (!a.length) return null; const s = [...a].sort((x, y) => x - y); return s[Math.floor(s.length / 2)] }

function Talk({ api, settings, focusKey }) {
  const [state, dispatch] = React.useReducer(reduce, init)
  const client = useClient(api, dispatch)
  const [provider, setProvider] = useState(settings.config.provider)
  const [halfDuplex, setHalfDuplex] = useState(false)
  const active = state.status === 'listening'
  // B1: the confirm button arms only after the SAME pending card has been visible for 1.5 s; any change re-arms the delay.
  const pendingId = state.pending ? state.pending.pendingId : ''
  const [armedId, setArmedId] = useState('')
  useEffect(() => {
    setArmedId('')
    if (!pendingId) return undefined
    const t = setTimeout(() => setArmedId(pendingId), 1500)
    return () => clearTimeout(t)
  }, [pendingId])
  const armed = !!pendingId && armedId === pendingId

  useEffect(() => {
    if (!active) return undefined
    const down = (e) => { if (e.code === 'Space' && !e.repeat && !/INPUT|TEXTAREA|SELECT|BUTTON/.test(e.target.tagName)) client.ptt(true) }
    const up = (e) => { if (e.code === 'Space') client.ptt(false) }
    window.addEventListener('keydown', down); window.addEventListener('keyup', up)
    return () => { window.removeEventListener('keydown', down); window.removeEventListener('keyup', up) }
  }, [client, active])

  const start = async () => {
    dispatch({ t: 'error', message: '' })
    try {
      const speakers = settings.config.audioOutput === 'speakers'
      await client.start({
        provider, sessionKey: focusKey, halfDuplex,
        audio: { deviceId: localStorage.getItem(LS.mic) || '', echoCancellation: speakers || true },
      })
    } catch (err) { dispatch({ t: 'error', message: String(err && err.message ? err.message : err) }) }
  }

  const keyOk = provider === 'test' || (settings.keys[provider] && settings.keys[provider].set)
  const med = median(state.ttfa)
  return h('div', null,
    h('div', { style: box },
      h('div', { style: row },
        h('label', null, 'Provider '),
        h('select', { value: provider, onChange: (e) => setProvider(e.target.value), disabled: active },
          h('option', { value: 'gemini' }, 'Gemini 4 Live'),
          h('option', { value: 'grok' }, 'Grok Voice 3.0'),
          h('option', { value: 'test' }, 'Test tone (no key)')),
        settings.config.audioOutput === 'speakers' && h('label', null,
          h('input', { type: 'checkbox', checked: halfDuplex, disabled: active, onChange: (e) => setHalfDuplex(e.target.checked) }),
          ' half-duplex (Space = push to talk)'),
        active
          ? h('button', { style: btn, onClick: () => client.stop() }, 'Stop')
          : h('button', { style: btn, onClick: start, disabled: !keyOk }, 'Start'),
        provider === 'test' && active && h('button', { style: btn, onClick: () => client.tone() }, 'Play test tone')),
      !keyOk && h('div', null, `No API key for ${provider}. Add one in Settings.`),
      focusKey && h('div', { style: { opacity: .7 } }, 'Focused session: ', focusKey),
      h('div', { style: { opacity: .8 } }, 'Status: ', state.status, state.tool ? ` (tool: ${state.tool})` : ''),
      state.mic && h('div', { style: { opacity: .8 } },
        `Mic: echoCancellation=${state.mic.echoCancellation} noiseSuppression=${state.mic.noiseSuppression} autoGain=${state.mic.autoGainControl} rate=${state.mic.sampleRate}`),
      state.echo && h('div', { style: { opacity: .8 } }, `Uplink: ${state.echo.bytes} bytes / ${state.echo.frames} frames`),
      med !== null && h('div', { style: { opacity: .8 } }, `Time to first audio (approx., includes end-of-speech wait): median ${med} ms over ${state.ttfa.length}`),
      state.meter && h('div', { style: { opacity: .8 } }, `Today: ${state.meter.minutesToday} / ${state.meter.capMinutes} min`),
      state.error && h('div', { role: 'alert', style: { color: '#c33' } }, state.error),
      state.notice && h('div', { role: 'status' }, state.notice)),
    state.pending && h('div', { style: { ...box, borderColor: '#d90' }, role: 'alertdialog', 'aria-label': 'Confirm message' },
      h('div', null, h('b', null, 'Send to: '), state.pending.title, ` (session …${state.pending.keyTail})`),
      state.pending.targetPendingApproval && h('div', { style: { color: '#c60' } }, 'Warning: this session is waiting for an approval.'),
      h('pre', { style: { whiteSpace: 'pre-wrap', margin: '8px 0' } }, state.pending.text),
      h('div', { style: row },
        h('button', { style: btn, disabled: !armed, onClick: (ev) => { client.confirm(state.pending, ev.nativeEvent) } }, armed ? 'Confirm send' : 'Confirm send (wait…)'),
        h('button', { style: btn, onClick: () => client.reject(state.pending) }, 'Cancel'))),
    h('div', { style: box, 'aria-live': 'polite' },
      state.lines.length === 0 ? h('div', { style: { opacity: .6 } }, 'Transcript appears here.') :
        state.lines.map((l, i) => h('div', { key: i, style: { marginBottom: 4 } }, h('b', null, l.role === 'user' ? 'You: ' : 'Voice: '), l.text))))
}

function Settings({ api, settings, reload }) {
  const [keys, setKeys] = useState({ gemini: '', grok: '' })
  const [err, setErr] = useState('')
  const [diag, setDiag] = useState(null)
  const runDiag = async () => {
    try { setDiag(await api.get(`${apiBase}/diag`)) } catch (e) { setDiag({ error: String(e && e.message || e) }) }
  }
  const save = async (patch) => {
    try { await api.put(`${apiBase}/settings`, patch); setErr(''); await reload() } catch (e) { setErr(String(e && e.message || e)) }
  }
  const saveKey = async (provider) => {
    try {
      await api.put(`${apiBase}/settings/keys`, { provider, key: keys[provider] })
      setKeys({ ...keys, [provider]: '' }); setErr(''); await reload()
    } catch (e) { setErr('Key rejected: ' + String(e && e.message || e).slice(0, 120)) }
  }
  const delKey = async (provider) => { await api.del(`${apiBase}/settings/keys/${provider}`); await reload() }
  const c = settings.config
  const sel = (name, opts) => h('select', { value: c[name], onChange: (e) => save({ [name]: e.target.value }) },
    opts.map(([v, l]) => h('option', { key: v, value: v }, l)))
  const num = (name) => h('input', { type: 'number', value: c[name], style: { width: 70 }, onChange: (e) => save({ [name]: Number(e.target.value) }) })
  const keyRow = (p, label) => h('div', { style: row },
    h('label', { style: { width: 130 } }, label),
    h('input', { type: 'password', autoComplete: 'off', placeholder: settings.keys[p].set ? `set (…${settings.keys[p].last4})` : 'paste key', value: keys[p], onChange: (e) => setKeys({ ...keys, [p]: e.target.value }), style: { width: 260 } }),
    h('button', { style: btn, disabled: !keys[p], onClick: () => saveKey(p) }, 'Save'),
    settings.keys[p].set && h('button', { style: btn, onClick: () => delKey(p) }, 'Remove'))
  return h('div', { style: box },
    err && h('div', { role: 'alert', style: { color: '#c33' } }, err),
    h('div', { style: row }, h('label', null, 'Default provider '), sel('provider', [['gemini', 'Gemini 4 Live'], ['grok', 'Grok Voice 3.0']])),
    keyRow('gemini', 'Gemini API key'),
    h('div', { style: row }, h('label', null, 'Gemini key tier '), sel('geminiTier', [['free', 'Free'], ['paid', 'Paid']])),
    c.geminiTier === 'free' && h('div', { style: { opacity: .8, marginBottom: 8 } }, 'Free tier: Google may use audio and text to improve its products. Use a paid key before reading real sessions.'),
    keyRow('grok', 'xAI API key'),
    h('div', { style: { opacity: .8, marginBottom: 8 } }, 'Audio and session excerpts are sent to the selected provider (Google or xAI) while voice is active. Keys are stored in a masked folder and never shown again.'),
    h('div', { style: row }, h('label', null, 'Audio output '), sel('audioOutput', [['headset', 'Headset'], ['speakers', 'Speakers']])),
    h('div', { style: row }, h('label', null, 'Default language '),
      h('input', { defaultValue: c.language, style: { width: 80 }, onBlur: (e) => e.target.value !== c.language && save({ language: e.target.value }) })),
    h('div', { style: row }, h('label', null,
      h('input', { type: 'checkbox', checked: c.followSpokenLanguage, onChange: (e) => save({ followSpokenLanguage: e.target.checked }) }), ' Follow the language I speak')),
    h('div', { style: row }, h('label', null, 'Idle auto-off (min) '), num('idleMinutes'), h('label', null, ' Daily cap (min) '), num('dailyCapMinutes')),
    h('div', { style: row }, h('label', null, 'Voice name '),
      h('input', { defaultValue: c.voice, style: { width: 120 }, onBlur: (e) => e.target.value !== c.voice && save({ voice: e.target.value }) })),
    h('div', { style: { opacity: .7 } }, `Used today: ${settings.minutesToday} min`),
    h('div', { style: row }, h('button', { style: btn, onClick: runDiag }, 'Run diagnostics (plan step 1)')),
    diag && h('pre', { style: { whiteSpace: 'pre-wrap', fontSize: 12 } }, JSON.stringify(diag, null, 2)))
}

export default function VoiceModePage() {
  const api = useAppApi()
  const [tab, setTab] = useState('talk')
  const [settings, setSettings] = useState(null)
  const [loadErr, setLoadErr] = useState('')
  const focusKey = new URLSearchParams(window.location.search).get('session') || ''
  const reload = useCallback(async () => {
    try { setSettings(await api.get(`${apiBase}/settings`)); setLoadErr('') } catch (e) { setLoadErr(String(e && e.message || e)) }
  }, [api])
  useEffect(() => { reload() }, [reload])
  return h('div', { style: { padding: 16, overflowY: 'auto', flex: 1, minHeight: 0 } },
    h('h2', { style: { margin: '0 0 8px' } }, 'Voice Mode (spike)'),
    h('div', { style: row },
      h('button', { style: { ...btn, fontWeight: tab === 'talk' ? 700 : 400 }, onClick: () => setTab('talk') }, 'Talk'),
      h('button', { style: { ...btn, fontWeight: tab === 'settings' ? 700 : 400 }, onClick: () => setTab('settings') }, 'Settings')),
    loadErr && h('div', { role: 'alert', style: { color: '#c33' } }, 'Backend not reachable: ' + loadErr),
    settings && (tab === 'talk'
      ? h(Talk, { api, settings, focusKey })
      : h(Settings, { api, settings, reload })))
}
