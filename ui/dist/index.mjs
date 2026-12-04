// Voice Mode page. Hand-written ESM (no JSX, no bundler): the only imports are host modules
// the dashboard import map provides ('react', '@kirocrew/app-sdk'), plus the sibling client.
import React, { useCallback, useEffect, useState } from 'react'
import { useAppApi, useNavigate } from '@kirocrew/app-sdk'
import { apiBase } from './voice-client.mjs'
import { VoiceControls } from './voice-ui.mjs'

const h = React.createElement
const box = { border: '1px solid rgba(128,128,128,.35)', borderRadius: 8, padding: 12, marginBottom: 12 }
const row = { display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginBottom: 8 }
const btn = { padding: '6px 12px', borderRadius: 6, border: '1px solid rgba(128,128,128,.5)', cursor: 'pointer', background: 'transparent', color: 'inherit' }

function Talk({ api, settings, focusKey, navigate }) {
  // The Talk tab shares the conversation store with the chip popover and the side panel; it adds the provider
  // choice (including the key-less test tone) and the diagnostics readouts.
  return h(VoiceControls, { api, sessionKey: focusKey, navigate, compact: false, allowProviderChoice: true })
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
    h('div', { style: row }, h('label', null, 'Other languages I speak (transcription hints, comma separated) '),
      h('input', { defaultValue: (c.transcriptionLanguages || []).join(', '), style: { width: 140 },
        onBlur: (e) => save({ transcriptionLanguages: e.target.value.split(',').map((x) => x.trim()).filter(Boolean) }) })),
    h('div', { style: row }, h('label', null,
      h('input', { type: 'checkbox', checked: c.confirmBeforeSending, onChange: (e) => save({ confirmBeforeSending: e.target.checked }) }),
      ' Confirm before sending (default off: your own spoken words go straight into the session; on = card with a 1.5 s delay)')),
    h('div', { style: row }, h('label', null,
      h('input', { type: 'checkbox', checked: c.allowOtherSessions, onChange: (e) => save({ allowOtherSessions: e.target.checked }) }),
      ' Allow other sessions (default off: the Talk chip steers only its own session)')),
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
  const navigate = useNavigate()
  const [tab, setTab] = useState(new URLSearchParams(window.location.search).get('tab') === 'settings' ? 'settings' : 'talk')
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
      ? h(Talk, { api, settings, focusKey, navigate })
      : h(Settings, { api, settings, reload })))
}
