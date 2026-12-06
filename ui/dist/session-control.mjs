// Session control (contributes.sessionControls): the "Talk" chip in the composer bar. NO visible popover.
//
// What the host allows (installed 0.15.0rc2, static/dist main chunk): a chip click ALWAYS mounts this module in a
// host popover (`uae`, fixed above the chip) with props { session: { sessionKey }, onClose }. There is no manifest
// option for a click handler without it. The chip's own look is the host's: icon + label + `detail` text, coloured
// text-ok (green) for status `ok`, text-warn (amber) for `warn`, muted for `none`, accent while the popover is open.
// Nearest option, used here: the click toggles the conversation and calls onClose() at once, rendering nothing,
// so the popover never paints content; the chip colour/detail come from the backend status route. The host re-reads
// that route only when this popover's onClose runs, so the store keeps onClose and calls it on every voice state change.
import { useEffect } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useAppApi, useNavigate, useNotify } from '@kirocrew/app-sdk'
import * as store from './voice-store.mjs'

let lastToggle = 0 // guards a double effect run (StrictMode) from turning one click into start+stop

export default function TalkToggle(props) {
  const api = useAppApi()
  const navigate = useNavigate()
  const notify = useNotify()
  let queryClient = null
  let qcErr = ''
  try { queryClient = useQueryClient() } catch (err) { qcErr = String(err && err.message ? err.message : err) }
  const session = (props && props.session) || {}
  const sessionKey = session.sessionKey || props.sessionKey || props.session_key || ''
  const onClose = props && typeof props.onClose === 'function' ? props.onClose : () => {}

  useEffect(() => {
    // Chip-refresh helpers are optional: a page can still hold an OLDER voice-store.mjs instance after an app
    // update (one module instance per URL per page load), so a missing or throwing helper must never block Talk.
    try {
      if (typeof store.setQueryClient === 'function') store.setQueryClient(queryClient, qcErr)
      if (props && typeof props.onClose === 'function' && typeof store.setHostRefresh === 'function') {
        store.setHostRefresh(props.onClose) // host chip re-read path
      }
    } catch (_) { /* refresh wiring only; start/stop below must still run */ }
    const now = Date.now()
    if (now - lastToggle < 400) { onClose(); return }
    lastToggle = now
    onClose() // close the host popover before it paints anything
    if (store.isActive() && store.getState().sessionKey === sessionKey) { store.stop('stopped'); return }
    store.ensureSession(sessionKey)
    store.startFromChip({ api, sessionKey, navigate, notify })
  }, [])
  return null
}
