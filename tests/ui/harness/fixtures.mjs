// Canned backend. Field names follow backend/main.py (_settings_view), backend/settings.py (public_view: {set, last4})
// and the usage shape settings.mjs reads. A fake key is only ever the word "last4"; no real secret is used anywhere.
const clone = (x) => JSON.parse(JSON.stringify(x))

export const BASE = '/apps/voice-mode/api'

const CONFIG = {
  provider: 'gemini', geminiTier: 'paid', language: 'en-US', transcriptionLanguages: ['pl'], followSpokenLanguage: true,
  audioOutput: 'headset', voiceName: { gemini: '', grok: '' }, outputDeviceId: '', soundCues: true, greeting: true,
  improvePrompts: true, confirmBeforeSending: false, allowOtherSessions: false, idleMinutes: 5, dailyCapMinutes: 60,
}
const cost = (usd) => ({ usd, unknown: [] })
const period = (min, usd) => ({ minutes: min, tokens: { input: { audio: 1200, text: 300 }, output: { audio: 900 }, thoughts: 0 }, cost: cost(usd) })
const USAGE = {
  models: {
    'gemini/gemini-4-live': { today: period(1.5, 0.0213), month: period(9, 0.1342), total: period(20.25, 0.3011) },
    'grok/grok-voice-3.0': { today: { minutes: 0, cost: cost(0) }, month: { minutes: 2, cost: cost(0.1) }, total: { minutes: 4, cost: cost(0.2) } },
  },
  tooltip: 'Estimate from the published prices.', pricesChecked: '2026-12-01', staleAfterDays: 30, pricesStale: true,
  sources: { gemini: 'https://example.com/gemini-prices', grok: 'https://example.com/grok-prices', openai: 'https://example.com/openai-prices', anthropic: 'https://example.com/anthropic-prices' },
  vendorUsagePages: { gemini: 'https://example.com/gemini-usage', grok: 'https://example.com/grok-usage', openai: 'https://example.com/openai-usage', anthropic: 'https://example.com/anthropic-usage' },
}

export function createBackend({ keys = 'saved', usage = 'rows', fail = '', provider = '' } = {}) {
  const off = { set: false, last4: '' }
  const state = {
    config: { ...clone(CONFIG), ...(provider ? { provider } : {}) },
    keys: keys === 'none' ? { gemini: off, grok: off, openai: off, anthropic: off }
      : { gemini: { set: true, last4: 'wxyz' }, grok: off, openai: off, anthropic: off },
  }
  const calls = []
  return {
    state, calls,
    async handle(method, path, body) {
      calls.push({ method, path, body })
      if (fail === path.slice(BASE.length)) throw new Error('503 fixture failure')
      const p = path.startsWith(BASE) ? path.slice(BASE.length) : path
      if (method === 'GET' && p === '/settings') return { config: clone(state.config), keys: clone(state.keys), minutesToday: 4.5 }
      if (method === 'PUT' && p === '/settings') { Object.assign(state.config, body); return { ok: true } }
      if (method === 'PUT' && p === '/settings/keys') { state.keys[body.provider] = { set: true, last4: String(body.key).slice(-4) }; return { ok: true } }
      if (method === 'DELETE' && p.startsWith('/settings/keys/')) { state.keys[p.split('/').pop()] = { set: false, last4: '' }; return { ok: true } }
      if (method === 'GET' && p === '/usage') return usage === 'empty' ? { ...clone(USAGE), models: {} } : clone(USAGE)
      if (method === 'GET' && p === '/diag') return { ok: true }
      if (method === 'POST' && p === '/clientlog') return { ok: true }
      throw new Error('fixture: no canned answer for ' + method + ' ' + path)
    },
  }
}
