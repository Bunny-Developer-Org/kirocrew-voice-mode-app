// Session control (contributes.sessionControls): the "Talk" chip in the composer bar.
// The host opens this module as a POPOVER above the chip (fixed, up to 340 px wide, closes on outside click or Esc) and
// renders the default export with props { session: { sessionKey }, onClose }. [code: static/dist main chunk, uae()]
// Opening it starts the conversation for THAT session in place. The conversation lives in voice-store.mjs, so
// closing the popover does not end it; reopening shows the live state, and the Stop button ends it.
import React from 'react'
import { useAppApi, useNavigate } from '@kirocrew/app-sdk'
import { VoiceControls } from './voice-ui.mjs'

export default function TalkPopover(props) {
  const api = useAppApi()
  const navigate = useNavigate()
  const session = (props && props.session) || {}
  const sessionKey = session.sessionKey || props.sessionKey || props.session_key || ''
  return React.createElement('div', { style: { width: '100%' } },
    React.createElement(VoiceControls, { api, sessionKey, navigate, compact: true, autoStart: true }))
}
