// Voice Mode page. Hand-written ESM (no JSX, no bundler): the only imports are host modules
// the dashboard import map provides ('react', '@kirocrew/app-sdk'), plus the sibling client.
import React, { useCallback, useEffect, useState } from 'react'
import { useAppApi, useNavigate } from '@kirocrew/app-sdk'
import { apiBase } from './voice-client.mjs?v=0.2.0+dev.20261207.5'
import { VoiceControls } from './voice-ui.mjs?v=0.2.0+dev.20261207.5'
import { Settings, CSS as SETTINGS_CSS } from './settings.mjs?v=0.2.0+dev.20261207.5'
import { clientLog, setApi } from './clientlog.mjs?v=0.2.0+dev.20261207.5'

clientLog({ module: 'page', event: 'load' })

const h = React.createElement
const row = { display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginBottom: 8 }

export const TEST_INTRO = 'This page tries your API key and microphone. The voice here is not connected to a session and answers on its own. To use Voice Mode, open a chat session and click Talk in the bar under the message box.'

function TestVoice({ api, settings, focusKey, navigate }) {
  // The test tab shares the conversation store with the chip popover and the side panel; it adds the provider
  // choice (including the key-less test tone) and the diagnostics readouts (mic, time to first audio, minutes today).
  return h('div', { className: 'vm-set', style: { gap: 16 } },
    h('div', { className: 'vm-callout', role: 'note' }, h('span', { className: 'vm-callout-ic', 'aria-hidden': 'true' }, 'i'), h('p', null, TEST_INTRO)),
    h(VoiceControls, { api, sessionKey: focusKey, navigate, compact: false, allowProviderChoice: true }))
}

// Settings is the main page. `?tab=test` (or the old `?tab=talk`) opens the test page; `?tab=settings` and anything
// else open Settings.
export function initialTab(search) {
  const t = new URLSearchParams(search || '').get('tab')
  return t === 'test' || t === 'talk' ? 'test' : 'settings'
}
export const TABS = [['settings', 'Settings'], ['test', 'Test voice']]

export default function VoiceModePage() {
  const api = useAppApi()
  useEffect(() => { setApi(api) }, [api])
  const navigate = useNavigate()
  const [tab, setTab] = useState(initialTab(window.location.search))
  const [settings, setSettings] = useState(null)
  const [loadErr, setLoadErr] = useState('')
  const focusKey = new URLSearchParams(window.location.search).get('session') || ''
  const reload = useCallback(async () => {
    try { setSettings(await api.get(`${apiBase}/settings`)); setLoadErr('') } catch (e) { setLoadErr(String(e && e.message || e)) }
  }, [api])
  useEffect(() => { reload() }, [reload])
  // Re-read settings on every tab switch: the test tab may have saved the provider since the page loaded.
  const tabBtn = (id, label) => h('button', { key: id, type: 'button', role: 'tab', 'aria-selected': tab === id, className: 'vm-btn' + (tab === id ? ' primary' : ''), onClick: () => { setTab(id); reload() } }, label)
  return h('div', { style: { padding: 16, overflowY: 'auto', flex: 1, minHeight: 0, color: 'var(--text, inherit)' } },
    h('style', null, SETTINGS_CSS),
    h('h2', { className: 'vm-title' }, 'Voice Mode'),
    h('p', { className: 'vm-subtitle' }, 'Talk to your KiroCrew sessions by voice: provider, languages and audio settings'),
    h('div', { role: 'tablist', style: { ...row, marginBottom: 14 } }, TABS.map(([id, label]) => tabBtn(id, label))),
    loadErr && h('div', { role: 'alert', className: 'vm-msg err', style: { marginBottom: 10 } }, 'Backend not reachable: ' + loadErr),
    settings && (tab === 'test'
      ? h(TestVoice, { api, settings, focusKey, navigate })
      : h(Settings, { api, settings, reload })))
}
