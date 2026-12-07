// Fake @kirocrew/app-sdk: the page gets canned backend answers. PUT/DELETE change the fake state, so a switch that
// is saved really flips after the page reloads its settings (the same round trip the real backend does).
import { createBackend } from '/harness/fixtures.mjs'
import React from 'react'

const params = new URLSearchParams(location.search)
const backend = createBackend({ keys: params.get('keys') || 'saved', usage: params.get('usage') || 'rows', fail: params.get('fail') || '', provider: params.get('provider') || '' })
window.__backend = backend
const api = {
  get: async (p) => backend.handle('GET', p),
  put: async (p, body) => backend.handle('PUT', p, body),
  post: async (p, body) => backend.handle('POST', p, body),
  del: async (p) => backend.handle('DELETE', p),
}
export const useAppApi = () => api
export const useNavigate = () => () => {}
export const useNotify = () => () => {}
export const useAppInfo = () => ({ name: 'voice-mode', version: '0.0.0-test' })
export const useTheme = () => ({ mode: document.documentElement.dataset.theme })
export const useAppEvents = () => {}
void React
