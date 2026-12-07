// Side-panel tab (contributes.panelTabs): a persistent in-session view of the same voice conversation.
// A panel tab is mounted through the app host with the session bound (useAppInfo().session.sessionKey), and a tab
// that is out of view stays mounted [docs: kirocrew-app-sdk.d.ts navigationHeldWhileHidden]. Unlike the chip popover,
// it does not close when you click in the composer, so the confirm card stays visible. No auto-start here.
import React, { useEffect } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import * as store from './voice-store.mjs?v=0.2.0+dev.20261207.4'
import { useAppApi, useAppInfo, useNavigate } from '@kirocrew/app-sdk'
import { VoiceControls } from './voice-ui.mjs?v=0.2.0+dev.20261207.4'
import { clientLog, setApi } from './clientlog.mjs?v=0.2.0+dev.20261207.4'

clientLog({ module: 'panel', event: 'load', storeBuild: store.BUILD || 'none' })

export default function VoicePanel() {
  const api = useAppApi()
  useEffect(() => { setApi(api) }, [api])
  const navigate = useNavigate()
  const info = useAppInfo()
  const sessionKey = (info && info.session && info.session.sessionKey) || ''
  let qc = null
  try { qc = useQueryClient() } catch (_) { qc = null }
  useEffect(() => { if (qc) store.setQueryClient(qc) }, [qc]) // a second path to the host cache for chip refreshes
  return React.createElement('div', { style: { padding: 12, overflowY: 'auto', height: '100%' } },
    React.createElement(VoiceControls, { api, sessionKey, navigate, compact: false }))
}
