// Voice Mode Settings page. Hand-written ESM (no JSX, no bundler). Styling uses only the host's theme tokens
// (--text, --muted, --border, --card, --bg-elevated, --bg-hover, --accent, --accent-fg, --ok, --warn, --danger,
// --radius-md); the host switches them for dark/light, so nothing here hard-codes a colour. Tokens verified in the
// installed dashboard stylesheet (first-load-shared-*.css) and in the shipped spec-builder app.
// shortcut: fallbacks after each token only matter if the host ever stops defining it; they are neutral greys.
import React, { useEffect, useId, useState } from 'react'
import { apiBase } from './voice-client.mjs?v=0.1.0-20261206.3'

const h = React.createElement

export const CSS = `
.vm-set{display:flex;flex-direction:column;gap:14px;max-width:760px;color:var(--text,inherit)}
.vm-card{background:var(--card,transparent);border:1px solid var(--border,rgba(128,128,128,.35));border-radius:var(--radius-md,8px);padding:14px 16px}
.vm-card>h3{margin:0 0 2px;font-size:15px;font-weight:600}
.vm-sub{margin:0 0 10px;font-size:12px;color:var(--muted,inherit);opacity:.9}
.vm-field{display:grid;grid-template-columns:minmax(120px,200px) 1fr;gap:6px 12px;align-items:center;padding:8px 0;border-top:1px solid var(--border,rgba(128,128,128,.25))}
.vm-card>.vm-field:first-of-type{border-top:0}
.vm-field>label,.vm-field>.vm-lbl{font-size:13px;font-weight:500}
.vm-ctl{display:flex;flex-wrap:wrap;gap:8px;align-items:center;min-width:0}
.vm-help{grid-column:2;font-size:12px;color:var(--muted,inherit);margin:0}
.vm-in,.vm-sel{background:var(--bg-elevated,transparent);color:var(--text,inherit);border:1px solid var(--border,rgba(128,128,128,.5));border-radius:var(--radius-md,6px);padding:6px 10px;font:inherit;font-size:13px;min-width:0;max-width:100%}
.vm-in.sm{width:90px}.vm-in.md{width:180px}.vm-in.key{flex:1 1 200px;font-family:ui-monospace,monospace}
.vm-in:focus-visible,.vm-sel:focus-visible,.vm-btn:focus-visible,.vm-chk:focus-visible{outline:2px solid var(--accent,currentColor);outline-offset:2px}
.vm-btn{background:transparent;color:var(--text,inherit);border:1px solid var(--border,rgba(128,128,128,.5));border-radius:var(--radius-md,6px);padding:6px 12px;font:inherit;font-size:13px;cursor:pointer}
.vm-btn:hover:not(:disabled){background:var(--bg-hover,rgba(128,128,128,.15))}
.vm-btn:disabled{opacity:.5;cursor:default}
.vm-btn.primary{background:var(--accent,currentColor);color:var(--accent-fg,#fff);border-color:transparent}
.vm-btn.danger{color:var(--danger,#c33)}
.vm-badge{display:inline-block;padding:1px 8px;border-radius:999px;font-size:11px;font-weight:600;border:1px solid currentColor}
.vm-badge.ok{color:var(--ok,#16a34a)}.vm-badge.off{color:var(--muted,inherit)}.vm-badge.warn{color:var(--warn,#a16207)}
.vm-msg{font-size:13px;padding:8px 12px;border-radius:var(--radius-md,6px);border:1px solid currentColor}
.vm-msg.err{color:var(--danger,#c33)}.vm-msg.warn{color:var(--warn,#a16207)}.vm-msg.ok{color:var(--ok,#16a34a)}
.vm-chkrow{display:flex;gap:10px;align-items:flex-start;padding:8px 0;border-top:1px solid var(--border,rgba(128,128,128,.25))}
.vm-chk{margin-top:3px;width:16px;height:16px;accent-color:var(--accent,auto)}
.vm-chkrow label{font-size:13px;font-weight:500}
.vm-chkrow .vm-help{grid-column:auto;margin-top:2px}
.vm-tblwrap{overflow-x:auto}
.vm-tbl{border-collapse:collapse;width:100%;font-size:13px;min-width:520px}
.vm-tbl th{text-align:left;font-weight:600;color:var(--muted,inherit);font-size:12px}
.vm-tbl th,.vm-tbl td{padding:6px 10px;border-bottom:1px solid var(--border,rgba(128,128,128,.25));vertical-align:top}
.vm-est{text-decoration:underline dotted;cursor:help}
.vm-pre{white-space:pre-wrap;font-size:12px;background:var(--bg-elevated,transparent);border:1px solid var(--border,rgba(128,128,128,.35));border-radius:var(--radius-md,6px);padding:8px;margin:8px 0 0;overflow:auto}
.vm-saved{font-size:12px;color:var(--ok,#16a34a)}
@media (max-width:560px){.vm-field{grid-template-columns:1fr}.vm-help{grid-column:1}.vm-in.md,.vm-in.sm{width:100%}.vm-card{padding:12px}}
`

const errText = (e) => String((e && e.message) || e)

function Field({ label, htmlFor, help, children, labelId }) {
  return h('div', { className: 'vm-field' },
    h('label', { htmlFor, id: labelId }, label),
    h('div', { className: 'vm-ctl' }, children),
    help && h('p', { className: 'vm-help', id: htmlFor ? htmlFor + '-help' : undefined }, help))
}

function Section({ title, sub, children }) {
  return h('section', { className: 'vm-card', 'aria-label': title }, h('h3', null, title), sub && h('p', { className: 'vm-sub' }, sub), children)
}

function Check({ id, checked, onChange, label, help }) {
  return h('div', { className: 'vm-chkrow' },
    h('input', { id, type: 'checkbox', className: 'vm-chk', checked: !!checked, 'aria-describedby': id + '-help', onChange: (e) => onChange(e.target.checked) }),
    h('div', null, h('label', { htmlFor: id }, label), h('p', { className: 'vm-help', id: id + '-help' }, help)))
}

function KeyField({ id, label, provider, info, onSave, onRemove }) {
  const [val, setVal] = useState('')
  const [show, setShow] = useState(false)
  const [busy, setBusy] = useState(false)
  const set = info && info.set
  const doSave = async () => { setBusy(true); try { if (await onSave(provider, val)) setVal('') } finally { setBusy(false) } }
  return h(Field, { label, htmlFor: id, help: 'Stored in a masked folder on this machine. Never shown again; only the last four characters.' },
    h('span', { className: 'vm-badge ' + (set ? 'ok' : 'off') }, set ? `Saved …${info.last4}` : 'Not set'),
    h('input', { id, className: 'vm-in key', type: show ? 'text' : 'password', autoComplete: 'off', spellCheck: false, value: val,
      placeholder: set ? 'paste a new key to replace' : 'paste key', 'aria-describedby': id + '-help', onChange: (e) => setVal(e.target.value) }),
    h('button', { type: 'button', className: 'vm-btn', 'aria-pressed': show, onClick: () => setShow(!show) }, show ? 'Hide' : 'Show'),
    h('button', { type: 'button', className: 'vm-btn primary', disabled: !val || busy, onClick: doSave }, 'Save key'),
    set && h('button', { type: 'button', className: 'vm-btn danger', onClick: () => onRemove(provider) }, 'Remove'))
}

export function Settings({ api, settings, reload }) {
  const uid = useId().replace(/:/g, '')
  const [err, setErr] = useState('')
  const [saved, setSaved] = useState('')
  const [diag, setDiag] = useState(null)
  const flash = (what) => { setSaved(what); setTimeout(() => setSaved((s) => (s === what ? '' : s)), 2500) }
  const runDiag = async () => {
    try { setDiag(await api.get(`${apiBase}/diag`)) } catch (e) { setDiag({ error: errText(e) }) }
  }
  const save = async (patch, what = 'Saved') => {
    try { await api.put(`${apiBase}/settings`, patch); setErr(''); await reload(); flash(what) } catch (e) { setErr(errText(e)) }
  }
  const saveKey = async (provider, key) => {
    try { await api.put(`${apiBase}/settings/keys`, { provider, key }); setErr(''); await reload(); flash('Key saved'); return true } catch (e) { setErr('Key rejected: ' + errText(e).slice(0, 120)); return false }
  }
  const delKey = async (provider) => {
    try { await api.del(`${apiBase}/settings/keys/${provider}`); setErr(''); await reload(); flash('Key removed') } catch (e) { setErr(errText(e)) }
  }
  const c = settings.config
  const id = (n) => `vm-${uid}-${n}`
  const sel = (name, opts) => h('select', { id: id(name), className: 'vm-sel', value: c[name], 'aria-describedby': id(name) + '-help', onChange: (e) => save({ [name]: e.target.value }) },
    opts.map(([v, l]) => h('option', { key: v, value: v }, l)))
  const num = (name) => h('input', { id: id(name), type: 'number', min: 0, className: 'vm-in sm', value: c[name], 'aria-describedby': id(name) + '-help', onChange: (e) => save({ [name]: Number(e.target.value) }) })
  const txt = (name, cls, onBlurSave) => h('input', { id: id(name), className: 'vm-in ' + cls, defaultValue: onBlurSave.init, 'aria-describedby': id(name) + '-help', onBlur: onBlurSave.fn })
  return h('div', { className: 'vm-set' },
    h('style', null, CSS),
    err && h('div', { role: 'alert', className: 'vm-msg err' }, err),
    h('div', { role: 'status', 'aria-live': 'polite', className: 'vm-saved' }, saved),

    h(Section, { title: 'Provider and keys', sub: 'Audio and session excerpts are sent to the selected provider (Google or xAI) while voice is active.' },
      h(Field, { label: 'Default provider', htmlFor: id('provider'), help: 'Used when Talk starts without a choice.' }, sel('provider', [['gemini', 'Gemini 4 Live'], ['grok', 'Grok Voice 3.0']])),
      h(KeyField, { id: id('gkey'), label: 'Gemini API key', provider: 'gemini', info: settings.keys.gemini, onSave: saveKey, onRemove: delKey }),
      h(Field, { label: 'Gemini key tier', htmlFor: id('geminiTier'), help: 'Declare which tier the key is on; it only changes the usage estimate and the warning below.' }, sel('geminiTier', [['free', 'Free'], ['paid', 'Paid']])),
      c.geminiTier === 'free' && h('div', { role: 'status', className: 'vm-msg warn' }, 'Free tier: Google may use audio and text to improve its products. Use a paid key before reading real sessions.'),
      h(KeyField, { id: id('xkey'), label: 'xAI API key', provider: 'grok', info: settings.keys.grok, onSave: saveKey, onRemove: delKey })),

    h(Section, { title: 'Languages' },
      h(Field, { label: 'Default language', htmlFor: id('language'), help: 'Language code the voice speaks by default, e.g. en-US.' },
        txt('language', 'sm', { init: c.language, fn: (e) => e.target.value !== c.language && save({ language: e.target.value }) })),
      h(Field, { label: 'Other languages I speak', htmlFor: id('transcriptionLanguages'), help: 'Comma separated codes, e.g. pl-PL. Used as transcription hints.' },
        txt('transcriptionLanguages', 'md', { init: (c.transcriptionLanguages || []).join(', '),
          fn: (e) => save({ transcriptionLanguages: e.target.value.split(',').map((x) => x.trim()).filter(Boolean) }) })),
      h(Check, { id: id('followSpokenLanguage'), checked: c.followSpokenLanguage, onChange: (v) => save({ followSpokenLanguage: v }),
        label: 'Follow the language I speak', help: 'The voice answers in the language of your last utterance.' })),

    h(Section, { title: 'Audio' },
      h(Field, { label: 'Audio output', htmlFor: id('audioOutput'), help: 'Speakers turn on echo handling (half-duplex option on the Talk tab).' }, sel('audioOutput', [['headset', 'Headset'], ['speakers', 'Speakers']])),
      h(Field, { label: 'Voice name', htmlFor: id('voice'), help: 'Provider voice preset.' },
        txt('voice', 'md', { init: c.voice, fn: (e) => e.target.value !== c.voice && save({ voice: e.target.value }) })),
      h(Check, { id: id('soundCues'), checked: c.soundCues !== false, onChange: (v) => save({ soundCues: v }),
        label: 'Sound cues', help: 'A short rising tone when voice is ready and a falling tone when it ends. Generated in the page; your microphone is muted while a cue plays.' }),
      h(Check, { id: id('greeting'), checked: c.greeting !== false, onChange: (v) => save({ greeting: v }),
        label: 'Spoken greeting', help: 'On a fresh start the voice asks what you would like to do, in your default language. Skipped if you speak first. It is never sent to the session.' })),

    h(Section, { title: 'Behavior' },
      h(Check, { id: id('confirmBeforeSending'), checked: c.confirmBeforeSending, onChange: (v) => save({ confirmBeforeSending: v }),
        label: 'Confirm before sending', help: 'Off: your own spoken words go straight into the session. On: a card shows them first, with a 1.5 s delay before the Confirm button arms.' }),
      h(Check, { id: id('allowOtherSessions'), checked: c.allowOtherSessions, onChange: (v) => save({ allowOtherSessions: v }),
        label: 'Allow other sessions', help: 'Off: the Talk chip steers only its own session.' }),
      h(Field, { label: 'Idle auto-off (min)', htmlFor: id('idleMinutes'), help: 'Voice stops after this long without speech.' }, num('idleMinutes')),
      h(Field, { label: 'Daily cap (min)', htmlFor: id('dailyCapMinutes'), help: `Used today: ${settings.minutesToday} min.` }, num('dailyCapMinutes'))),

    h(UsagePanel, { api }),

    h(Section, { title: 'Diagnostics', sub: 'Checks the backend, gateway token and provider reachability without sending audio.' },
      h('div', { className: 'vm-ctl' }, h('button', { type: 'button', className: 'vm-btn', onClick: runDiag }, 'Run diagnostics (plan step 1)')),
      diag && h('pre', { className: 'vm-pre' }, JSON.stringify(diag, null, 2))))
}

// -- usage (estimate) --------------------------------------------------------------------------------------------
const MODEL_LABEL = { 'gemini/gemini-4-live': 'Gemini 4 Live', 'grok/grok-voice-3.0': 'Grok Voice 3.0', legacy: 'Before per-provider tracking' }

export function fmtCost(cost) {
  // Every money value is an ESTIMATE; an unpriced part is "price unknown", never a guessed number.
  if (!cost) return 'price unknown'
  const parts = []
  if (cost.usd !== null && cost.usd !== undefined) parts.push(`$${cost.usd.toFixed(cost.usd < 1 ? 4 : 2)} estimate`)
  if (cost.unknown && cost.unknown.length) parts.push(`price unknown for ${cost.unknown.join(', ')}`)
  return parts.length ? parts.join(' + ') : '$0.0000 estimate'
}

export function fmtTokens(p) {
  const t = p.tokens
  if (!t) return '—'
  const sum = (o) => Object.values(o || {}).reduce((a, b) => a + b, 0)
  return `in ${sum(t.input)} / out ${sum(t.output)}${t.thoughts ? ` / thinking ${t.thoughts}` : ''}`
}

function UsagePanel({ api }) {
  const [u, setU] = useState(null)
  const [err, setErr] = useState('')
  useEffect(() => {
    api.get(`${apiBase}/usage`).then(setU).catch((e) => setErr(errText(e)))
  }, [api])
  if (err) return h('div', { role: 'alert', className: 'vm-msg err' }, 'Usage not available: ' + err)
  if (!u) return null
  const keys = Object.keys(u.models || {})
  const link = (href, text) => h('a', { href, target: '_blank', rel: 'noopener noreferrer', style: { color: 'var(--accent, inherit)' } }, text)
  const period = (p, key) => h('td', null,
    `${(p.minutes || 0).toFixed(1)} min`, h('br'),
    key.startsWith('grok/') ? 'tokens n/a, billed per minute' : fmtTokens(p), h('br'),
    h('span', { title: u.tooltip, className: 'vm-est' }, fmtCost(p.cost)))
  return h(Section, { title: 'Usage per model (estimate)' },
    u.pricesStale && h('div', { role: 'status', className: 'vm-msg warn', style: { marginBottom: 8 } },
      `Prices last checked ${u.pricesChecked} (over ${u.staleAfterDays} days ago); verify against the vendor pricing pages: `,
      link(u.sources.gemini, 'Gemini'), ', ', link(u.sources.grok, 'xAI')),
    u.geminiTier === 'free' && h('p', { className: 'vm-sub' }, 'Gemini key is declared free tier: no charge; the estimate shows paid-tier prices.'),
    keys.length === 0 ? h('p', { className: 'vm-sub' }, 'No usage recorded yet.') :
      h('div', { className: 'vm-tblwrap' }, h('table', { className: 'vm-tbl' },
        h('thead', null, h('tr', null, ['Model', 'Today', 'This month', 'Total'].map((x) => h('th', { key: x, scope: 'col' }, x)))),
        h('tbody', null, keys.map((k) => h('tr', { key: k },
          h('th', { scope: 'row' }, MODEL_LABEL[k] || k),
          period(u.models[k].today, k), period(u.models[k].month, k), period(u.models[k].total, k)))))),
    h('p', { className: 'vm-sub', style: { marginTop: 8 } }, u.tooltip, ' Real totals: ',
      link(u.vendorUsagePages.gemini, 'AI Studio Usage'), ', ', link(u.vendorUsagePages.grok, 'xAI Console'), '. ',
      `Prices dated ${u.pricesChecked}.`))
}
