// Shared voice controls: the session-chip popover, the side-panel tab and the app page's Talk tab all render this.
// State lives in voice-store.mjs, so closing a popover does not end the conversation.
import React, { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import * as store from './voice-store.mjs?v=0.2.0+dev.20261207.5'

const h = React.createElement
const CONFIRM_DELAY_MS = 1500
const box = { border: '1px solid rgba(128,128,128,.35)', borderRadius: 8, padding: 10, marginBottom: 8 }
const row = { display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginBottom: 6 }
const btn = { padding: '5px 10px', borderRadius: 6, border: '1px solid rgba(128,128,128,.5)', cursor: 'pointer', background: 'transparent', color: 'inherit' }
const LS_MIC = 'voice-mode.micDeviceId'
const clip = (t, n) => (t.length > n ? '…' + t.slice(-n) : t)

// Transcript line labels. A relayed line says how it went out: rewritten by "Improve my prompts" ("Sent as: "),
// or the owner's words unchanged because the cleanup failed or timed out ("(sent as spoken)").
export function lineLabel(l) {
  if (l.role === 'user') return 'You: '
  if (l.role !== 'sent') return 'Voice: '
  if (l.rewritten) return 'Sent as: '
  return l.asSpoken ? 'Sent to session (sent as spoken): ' : 'Sent to session: '
}

export function useVoiceState() {
  return useSyncExternalStore(store.subscribe, store.getState, store.getState)
}

function median(a) { if (!a.length) return null; const s = [...a].sort((x, y) => x - y); return s[Math.floor(s.length / 2)] }

export function ConfirmCard({ pending }) {
  // The confirm button arms only after the SAME card has been on screen for 1.5 s; a new card re-arms the delay.
  const [armedId, setArmedId] = useState('')
  const id = pending ? pending.pendingId : ''
  useEffect(() => {
    setArmedId('')
    if (!id) return undefined
    const t = setTimeout(() => setArmedId(id), CONFIRM_DELAY_MS)
    return () => clearTimeout(t)
  }, [id])
  if (!pending) return null
  const armed = armedId === id
  return h('div', { style: { ...box, borderColor: '#d90' }, role: 'alertdialog', 'aria-label': 'Confirm message' },
    h('div', null, h('b', null, pending.relay ? 'Your words, to: ' : 'Send to: '), pending.title, ` (session …${pending.keyTail})`),
    pending.targetPendingApproval && h('div', { style: { color: '#c60' } }, 'Warning: this session is waiting for an approval.'),
    h('pre', { style: { whiteSpace: 'pre-wrap', margin: '6px 0', maxHeight: 160, overflow: 'auto' } }, pending.text),
    h('div', { style: row },
      // Only the backend's `sent` / `pending_cleared` / `error` events clear the card, never the click itself.
      h('button', { style: btn, disabled: !armed, onClick: (ev) => { store.confirm(ev.nativeEvent) } }, armed ? 'Confirm send' : 'Confirm send (wait…)'),
      h('button', { style: btn, onClick: () => store.reject() }, 'Cancel')))
}

/**
 * props: api (scoped client), sessionKey (focus session, '' on the app page), navigate (host navigate fn),
 *        compact (popover), autoStart (start once when mounted), allowProviderChoice (app page).
 */
export function VoiceControls({ api, sessionKey = '', navigate, compact = false, autoStart = false, allowProviderChoice = false }) {
  const v = useVoiceState()
  const [settings, setSettings] = useState(null)
  const [loadErr, setLoadErr] = useState('')
  const [provider, setProvider] = useState('')
  const [halfDuplex, setHalfDuplex] = useState(false)
  const autoRef = useRef(false)
  const active = store.isActive(v)

  useEffect(() => { store.ensureSession(sessionKey) }, [sessionKey])
  useEffect(() => { if (autoStart) store.clearError() }, [autoStart]) // a stale error from an earlier run must not block the in-place start
  useEffect(() => {
    let alive = true
    store.loadSettings(api, true).then((s) => { if (alive) { setSettings(s); setProvider((p) => p || s.config.provider) } })
      .catch((e) => { if (alive) setLoadErr(String(e && e.message ? e.message : e)) })
    return () => { alive = false }
  }, [api])

  // Space = push to talk (speakers/half-duplex), only while a conversation is active.
  useEffect(() => {
    if (!active) return undefined
    const down = (e) => { if (e.code === 'Space' && !e.repeat && !/INPUT|TEXTAREA|SELECT|BUTTON/.test(e.target.tagName)) store.ptt(true) }
    const up = (e) => { if (e.code === 'Space') store.ptt(false) }
    window.addEventListener('keydown', down); window.addEventListener('keyup', up)
    return () => { window.removeEventListener('keydown', down); window.removeEventListener('keyup', up) }
  }, [active])

  const keyOk = !!settings && (provider === 'test' || (settings.keys[provider] && settings.keys[provider].set))
  const start = useCallback(() => {
    if (!settings) return
    store.start({
      api, provider, sessionKey, halfDuplex,
      audio: { deviceId: localStorage.getItem(LS_MIC) || '', echoCancellation: true },
    })
  }, [api, settings, provider, sessionKey, halfDuplex])

  // Chip click = start in place (once per mount, only when everything needed is present).
  useEffect(() => {
    if (autoStart && !autoRef.current && settings && provider && keyOk && !active && !v.error) { autoRef.current = true; start() }
  }, [autoStart, settings, provider, keyOk, active, v.error, start])

  const openSettings = () => navigate && navigate('/apps/voice-mode?tab=settings')
  const med = median(v.ttfa)
  const speakers = settings && settings.config.audioOutput === 'speakers'
  const recent = v.lines.slice(-(compact ? 3 : 8))

  if (loadErr) return h('div', { role: 'alert', style: { ...box, color: '#c33' } }, 'Voice backend not reachable: ' + loadErr)
  if (!settings) return h('div', { style: { padding: 10, opacity: .7 } }, 'Loading…')
  if (!keyOk && !active && !allowProviderChoice) { // the app page keeps its provider select so you can switch back
    return h('div', { style: box },
      h('div', null, `No API key set for ${provider}.`),
      h('button', { style: { ...btn, marginTop: 6 }, onClick: openSettings }, 'Open Voice settings'))
  }
  if (allowProviderChoice) { // app page (Test voice tab): cards and rows in the Settings page style (classes from settings.mjs CSS)
    const state = v.starting ? 'Connecting…' : active ? (v.status === 'reconnecting' ? 'Reconnecting…' : 'Listening') : 'Idle'
    const caption = (active ? 'Talk now; the answer plays through your speakers or headset.' : 'Starts a test conversation with the selected provider.') +
      (v.tool ? ` (tool: ${v.tool})` : '') + (sessionKey ? ` Attached to this session (…${sessionKey.slice(-8)}).` : ' Not attached to a session.')
    const lbl = (text, id, info) => h('div', { className: 'vm-lblline' }, id ? h('label', { htmlFor: id }, text) : h('span', { className: 'vm-lbl' }, text),
      info && h('span', { className: 'vm-info', role: 'img', tabIndex: 0, 'aria-label': 'More information: ' + info, 'data-tip': info }, 'i'))
    const diag = (label, text) => h('div', { className: 'vm-row' }, h('div', { className: 'vm-rl' }, lbl(label), h('p', { className: 'vm-help' }, text)))
    const hasDiag = v.mic || v.echo || med !== null || v.meter
    return h('div', { className: 'vm-set' },
      h('section', { className: 'vm-sec' },
        h('h3', null, 'Try your voice'),
        h('div', { className: 'vm-card' },
          h('div', { className: 'vm-row' },
            h('div', { className: 'vm-rl' }, lbl('Provider', 'vm-test-provider', 'Saved as the default provider. The test tone is a one-off choice and is not saved.'),
              h('p', { className: 'vm-help', id: 'vm-test-provider-help' }, 'Which voice service answers in this test.')),
            h('div', { className: 'vm-ctl' },
              h('select', { id: 'vm-test-provider', className: 'vm-sel', 'aria-describedby': 'vm-test-provider-help', value: provider, disabled: active,
                onChange: (e) => { const p = e.target.value; setProvider(p); store.saveProvider(api, p).then((s) => { if (s) setSettings(s) }) } },
                h('option', { value: 'gemini' }, 'Gemini 4 Live'),
                h('option', { value: 'grok' }, 'Grok Voice 3.0'),
                h('option', { value: 'openai' }, 'OpenAI Realtime'),
                h('option', { value: 'test' }, 'Test tone (no key, not saved)')))),
          speakers && h('div', { className: 'vm-row tog' },
            h('div', { className: 'vm-rl' }, lbl('Half-duplex', 'vm-test-hd'), h('p', { className: 'vm-help' }, 'Mutes the microphone while the voice speaks. For speakers without echo cancellation.')),
            h('div', { className: 'vm-ctl' }, h('input', { id: 'vm-test-hd', type: 'checkbox', className: 'vm-chk', checked: halfDuplex, disabled: active, onChange: (e) => setHalfDuplex(e.target.checked) }))),
          h('div', { className: 'vm-row' },
            h('div', { className: 'vm-rl' },
              h('div', { className: 'vm-lblline' }, h('span', { className: 'vm-lbl' }, 'Conversation'),
                h('span', { className: 'vm-badge ' + (active ? 'ok' : 'off'), role: 'status', 'aria-live': 'polite' }, state)),
              h('p', { className: 'vm-help' }, caption)),
            h('div', { className: 'vm-ctl' },
              provider === 'test' && active && h('button', { type: 'button', className: 'vm-btn', onClick: () => store.tone() }, 'Play tone'),
              active
                ? h('button', { type: 'button', className: 'vm-btn', onClick: () => store.stop('stopped') }, 'Stop')
                : h('button', { type: 'button', className: 'vm-btn primary', onClick: start, disabled: !keyOk }, 'Start'))),
          (v.stopReason && !active || v.error || v.notice || v.meter) && h('div', { className: 'vm-pad' },
            v.stopReason && !active && h('p', { className: 'vm-help' }, `Ended: ${v.stopReason}`),
            v.error && h('div', { role: 'alert', className: 'vm-msg err' }, v.error),
            v.notice && h('div', { role: 'status', className: 'vm-help' }, v.notice),
            v.meter && h('p', { className: 'vm-help' }, `Today: ${v.meter.minutesToday} / ${v.meter.capMinutes} min`)))),
      v.pending && h(ConfirmCard, { pending: v.pending }),
      recent.length > 0 && h('section', { className: 'vm-sec' }, h('h3', null, 'Conversation'),
        h('div', { className: 'vm-card vm-pad' },
          recent.map((l, i) => h('div', { key: i, className: 'vm-help', style: l.role === 'sent' ? { fontStyle: 'italic' } : null },
            h('b', null, lineLabel(l)), clip(l.text, 400), l.queued ? ' (queued, the agent is busy)' : '')))),
      hasDiag && h('section', { className: 'vm-sec' }, h('h3', null, 'Diagnostics'),
        h('div', { className: 'vm-card' },
          v.mic && diag('Microphone', `echoCancellation=${v.mic.echoCancellation} noiseSuppression=${v.mic.noiseSuppression} autoGain=${v.mic.autoGainControl} rate=${v.mic.sampleRate}`),
          v.echo && diag('Uplink', `${v.echo.bytes} bytes / ${v.echo.frames} frames sent to the provider`),
          med !== null && diag('Time to first audio', `Median ${med} ms over ${v.ttfa.length} (approx., includes the end-of-speech wait)`))))
  }
  return h('div', { style: compact ? { padding: 10 } : null },
    h('div', { style: row },
      allowProviderChoice && h('select', { value: provider, 'aria-label': 'Voice provider', disabled: active,
        // Gemini/Grok/OpenAI are saved as the default provider (the Settings tab and the Talk chip use the same value);
        // the test tone is a one-off choice for this page and is not saved.
        onChange: (e) => { const p = e.target.value; setProvider(p); store.saveProvider(api, p).then((s) => { if (s) setSettings(s) }) } },
        h('option', { value: 'gemini' }, 'Gemini 4 Live'),
        h('option', { value: 'grok' }, 'Grok Voice 3.0'),
        h('option', { value: 'openai' }, 'OpenAI Realtime'),
        h('option', { value: 'test' }, 'Test tone (no key, not saved)')),
      speakers && h('label', null, h('input', { type: 'checkbox', checked: halfDuplex, disabled: active, onChange: (e) => setHalfDuplex(e.target.checked) }), ' half-duplex'),
      active
        ? h('button', { style: btn, onClick: () => store.stop('stopped') }, 'Stop')
        : h('button', { style: btn, onClick: start, disabled: !keyOk }, 'Start'),
      provider === 'test' && active && h('button', { style: btn, onClick: () => store.tone() }, 'Play tone')),
    h('div', { style: { opacity: .85 }, 'aria-live': 'polite' },
      v.starting ? 'Connecting…' : active ? (v.status === 'reconnecting' ? 'Reconnecting…' : 'Listening') : 'Idle',
      v.tool ? ` (tool: ${v.tool})` : '', sessionKey ? '' : ' · all sessions'),
    sessionKey && h('div', { style: { opacity: .6, fontSize: 11 } }, `Attached to this session (…${sessionKey.slice(-8)})`),
    v.stopReason && !active && h('div', { style: { opacity: .6, fontSize: 11 } }, `Ended: ${v.stopReason}`),
    v.error && h('div', { role: 'alert', style: { color: '#c33' } }, v.error),
    v.notice && h('div', { role: 'status' }, v.notice),
    h(ConfirmCard, { pending: v.pending }),
    recent.length > 0 && h('div', { style: { ...box, marginTop: 6 } },
      recent.map((l, i) => h('div', { key: i, style: l.role === 'sent' ? { opacity: .85, fontStyle: 'italic' } : null },
        h('b', null, lineLabel(l)),
        clip(l.text, compact ? 140 : 400), l.queued ? ' (queued, the agent is busy)' : ''))),
    !compact && v.mic && h('div', { style: { opacity: .7, fontSize: 12 } },
      `Mic: echoCancellation=${v.mic.echoCancellation} noiseSuppression=${v.mic.noiseSuppression} autoGain=${v.mic.autoGainControl} rate=${v.mic.sampleRate}`),
    !compact && v.echo && h('div', { style: { opacity: .7, fontSize: 12 } }, `Uplink: ${v.echo.bytes} bytes / ${v.echo.frames} frames`),
    !compact && med !== null && h('div', { style: { opacity: .7, fontSize: 12 } }, `Time to first audio (approx., includes end-of-speech wait): median ${med} ms over ${v.ttfa.length}`),
    v.meter && h('div', { style: { opacity: .6, fontSize: 11 } }, `Today: ${v.meter.minutesToday} / ${v.meter.capMinutes} min`))
}
