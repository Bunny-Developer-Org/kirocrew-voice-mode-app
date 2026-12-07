// Session control (contributes.sessionControls): the "Talk" chip in the composer bar. NO visible popover.
//
// What the host allows (installed 0.15.0rc2, static/dist main chunk): a chip click ALWAYS mounts this module in a
// host popover (`coe`, fixed above the chip) with props { session: { sessionKey }, onClose }. There is no manifest
// option for a click handler without it. The chip's own look is the host's: icon + label + `detail` text, coloured
// text-ok (green) for status `ok`, text-warn (amber) for `warn`, muted for `none`, accent while the popover is open.
// Nearest option, used here: the click toggles the conversation and calls onClose() at once, rendering nothing,
// so the popover never paints content; the chip colour/detail come from the backend status route. The host re-reads
// that route only when this popover's onClose runs, so the store keeps onClose and calls it on every voice state change.
//
// The host imports THIS file by a fixed URL (/apps/voice-mode/ui/dist/session-control.mjs, no version), so a page
// that loaded an older copy keeps it until the page is reloaded. Siblings are imported with ?v=<BUILD> so this file
// always gets the store of its own release, and every load/start/error is logged with both build ids.
import { useEffect } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useAppApi, useNavigate, useNotify } from '@kirocrew/app-sdk'
import * as store from './voice-store.mjs?v=0.2.0+dev.20261207.5'
import { BUILD } from './build.mjs?v=0.2.0+dev.20261207.5'
import { clientLog, setApi } from './clientlog.mjs?v=0.2.0+dev.20261207.5'

export const MODULE_BUILD = BUILD
const storeBuild = () => (typeof store.BUILD === 'string' ? store.BUILD : 'none')
const storeKeys = () => { try { return Object.keys(store) } catch (_) { return [] } }
const log = (event, extra = {}) => clientLog({ module: 'session-control', event, storeBuild: storeBuild(), keys: storeKeys(), ...extra })

log('load')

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
    setApi(api)
    // Chip-refresh helpers are optional: a page can still hold an OLDER voice-store.mjs instance after an app
    // update, so a missing or throwing helper must never block Talk.
    try {
      if (typeof store.setQueryClient === 'function') store.setQueryClient(queryClient, qcErr)
      if (props && typeof props.onClose === 'function' && typeof store.setHostRefresh === 'function') {
        store.setHostRefresh(props.onClose) // host chip re-read path
      }
    } catch (err) { log('refresh-wiring-error', { error: err }) }
    try {
      const now = Date.now()
      if (now - lastToggle < 400) { onClose(); return }
      lastToggle = now
      onClose() // close the host popover before it paints anything
      if (store.isActive() && store.getState().sessionKey === sessionKey) { log('stop'); store.stop('stopped'); return }
      store.ensureSession(sessionKey)
      log('start')
      const p = store.startFromChip({ api, sessionKey, navigate, notify })
      if (p && typeof p.catch === 'function') p.catch((err) => log('start-error', { error: err }))
    } catch (err) {
      log('error', { error: err })
      // The host shows this message in its "Talk failed" card: name both builds so a mismatch is visible there.
      const e = new Error(`${(err && err.message) || err} [session-control ${BUILD}, store ${storeBuild()}]`)
      throw e
    }
  }, [])
  return null
}
