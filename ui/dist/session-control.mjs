// Session control chip (contributes.sessionControls): "Talk to this session".
// Opens the Voice page with the session focused; the page owns mic and socket, so one
// mic stream exists at a time. The host passes the active session identity as props
// (key name `sessionKey` per the contribution docs; `session_key` accepted defensively).
import React from 'react'
import { useNavigate } from '@kirocrew/app-sdk'

export default function TalkChip(props) {
  const navigate = useNavigate()
  const key = props.sessionKey || props.session_key || ''
  return React.createElement('button', {
    type: 'button',
    title: 'Talk to this session',
    'aria-label': 'Talk to this session',
    style: { background: 'transparent', border: 'none', cursor: 'pointer', color: 'inherit', padding: '2px 6px' },
    onClick: () => navigate('/apps/voice-mode' + (key ? '?session=' + encodeURIComponent(key) : '')),
  }, 'Talk')
}
