// Voice Mode page. Hand-written ESM (no JSX, no bundler): the only imports are host modules
// the dashboard import map provides ('react', '@kirocrew/app-sdk'), plus the sibling client.
import React, { useCallback, useEffect, useState } from 'react'
import { useAppApi, useNavigate } from '@kirocrew/app-sdk'
import { apiBase } from './voice-client.mjs?v=0.1.2+dev.20261206.1'
import { VoiceControls } from './voice-ui.mjs?v=0.1.2+dev.20261206.1'
import { Settings, CSS as SETTINGS_CSS } from './settings.mjs?v=0.1.2+dev.20261206.1'
import { clientLog, setApi } from './clientlog.mjs?v=0.1.2+dev.20261206.1'

clientLog({ module: 'page', event: 'load' })

const h = React.createElement
const row = { display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginBottom: 8 }

function Talk({ api, settings, focusKey, navigate }) {
  // The Talk tab shares the conversation store with the chip popover and the side panel; it adds the provider
  // choice (including the key-less test tone) and the diagnostics readouts.
  return h(VoiceControls, { api, sessionKey: focusKey, navigate, compact: false, allowProviderChoice: true })
}

export default function VoiceModePage() {
  const api = useAppApi()
  useEffect(() => { setApi(api) }, [api])
  const navigate = useNavigate()
  const [tab, setTab] = useState(new URLSearchParams(window.location.search).get('tab') === 'settings' ? 'settings' : 'talk')
  const [settings, setSettings] = useState(null)
  const [loadErr, setLoadErr] = useState('')
  const focusKey = new URLSearchParams(window.location.search).get('session') || ''
  const reload = useCallback(async () => {
    try { setSettings(await api.get(`${apiBase}/settings`)); setLoadErr('') } catch (e) { setLoadErr(String(e && e.message || e)) }
  }, [api])
  useEffect(() => { reload() }, [reload])
  // Re-read settings on every tab switch: the Talk tab may have saved the provider since the page loaded.
  const tabBtn = (id, label) => h('button', { type: 'button', role: 'tab', 'aria-selected': tab === id, className: 'vm-btn' + (tab === id ? ' primary' : ''), onClick: () => { setTab(id); reload() } }, label)
  return h('div', { style: { padding: 16, overflowY: 'auto', flex: 1, minHeight: 0, color: 'var(--text, inherit)' } },
    h('style', null, SETTINGS_CSS),
    h('h2', { style: { margin: '0 0 10px', fontSize: 18, fontWeight: 600 } }, 'Voice Mode'),
    h('div', { role: 'tablist', style: { ...row, marginBottom: 14 } }, tabBtn('talk', 'Talk'), tabBtn('settings', 'Settings')),
    loadErr && h('div', { role: 'alert', className: 'vm-msg err', style: { marginBottom: 10 } }, 'Backend not reachable: ' + loadErr),
    settings && (tab === 'talk'
      ? h(Talk, { api, settings, focusKey, navigate })
      : h(Settings, { api, settings, reload })))
}
