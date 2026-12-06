// Voice Mode Settings page. Hand-written ESM (no JSX, no bundler). Styling uses only the host's theme tokens
// (--text, --muted, --border, --card, --bg-elevated, --bg-hover, --accent, --accent-fg, --ok, --warn, --danger,
// --radius-md); the host switches them for dark/light, so nothing here hard-codes a colour. Tokens verified in the
// installed dashboard stylesheet (first-load-shared-*.css) and in the shipped spec-builder app.
// shortcut: fallbacks after each token only matter if the host ever stops defining it; they are neutral greys.
import React, { useEffect, useId, useState } from 'react'
import { apiBase } from './voice-client.mjs?v=0.1.2+dev.20261206.5'
import { MAX_OTHER_LANGUAGES, languageName, languageOptions, matchLanguage, toggleOther, voiceOptions } from './catalog.mjs?v=0.1.2+dev.20261206.5'
import { isPresent, listOutputs, revealLabels } from './audio-devices.mjs?v=0.1.2+dev.20261206.5'

const h = React.createElement
const PROVIDER_LABEL = { gemini: 'Gemini 4 Live', grok: 'Grok Voice 3.0', test: 'Test tone' }

// Default language (single) and other languages (up to 3, checkbox list with a filter). Values stay BCP-47 codes;
// stored codes are mapped onto the provider's list (pl-PL -> pl) and saved in the list's form on the next change.
export function LanguageFields({ id, c, save }) {
  const provider = c.provider === 'grok' ? 'grok' : 'gemini'
  const opts = languageOptions(provider)
  const [filter, setFilter] = useState('')
  const def = matchLanguage(c.language, provider)
  const others = (c.transcriptionLanguages || []).map((x) => matchLanguage(x, provider) || x)
  const unlisted = (code) => `${languageName(code)} (not listed for ${PROVIDER_LABEL[provider]})`
  const shown = opts.filter((o) => o.code !== def && (!filter || o.name.toLowerCase().includes(filter.toLowerCase())))
  const full = others.filter((x) => x !== def).length >= MAX_OTHER_LANGUAGES
  return [
    h(Field, { key: 'def', label: 'Default language', htmlFor: id('language'), help: 'The voice speaks this by default and greets you in it.' },
      h('select', { id: id('language'), className: 'vm-sel', value: def || c.language, 'aria-describedby': id('language') + '-help',
        onChange: (e) => save({ language: e.target.value, transcriptionLanguages: others.filter((x) => x !== e.target.value) }) },
        !def && h('option', { value: c.language }, unlisted(c.language)),
        opts.map((o) => h('option', { key: o.code, value: o.code }, o.name)))),
    h(Field, { key: 'oth', label: 'Other languages I speak', htmlFor: id('otherFilter'), help: `Up to ${MAX_OTHER_LANGUAGES}. Used as transcription hints so short phrases are not misheard as another language.` },
      h('div', { style: { display: 'flex', flexDirection: 'column', gap: 6, width: '100%', maxWidth: 360 } },
        others.length > 0 && h('div', { className: 'vm-ctl', 'aria-label': 'Selected languages' }, others.map((x) =>
          h('button', { key: x, type: 'button', className: 'vm-btn', 'aria-label': `Remove ${languageName(x)}`,
            onClick: () => save({ transcriptionLanguages: toggleOther(others, x, false, def) }) }, languageName(x) + ' ✕'))),
        h('input', { id: id('otherFilter'), className: 'vm-in', placeholder: 'Filter languages', value: filter, 'aria-describedby': id('otherFilter') + '-help', onChange: (e) => setFilter(e.target.value) }),
        h('div', { role: 'group', 'aria-label': 'Other languages', style: { maxHeight: 180, overflowY: 'auto', border: '1px solid var(--border, rgba(128,128,128,.35))', borderRadius: 'var(--radius-md, 6px)', padding: '4px 8px' } },
          shown.map((o) => {
            const on = others.includes(o.code)
            const cid = id('lang-' + o.code)
            return h('div', { key: o.code, style: { display: 'flex', gap: 8, alignItems: 'center', padding: '2px 0' } },
              h('input', { id: cid, type: 'checkbox', className: 'vm-chk', style: { marginTop: 0 }, checked: on, disabled: !on && full,
                onChange: (e) => save({ transcriptionLanguages: toggleOther(others, o.code, e.target.checked, def) }) }),
              h('label', { htmlFor: cid, style: { fontSize: 13 } }, o.name))
          })))),
    h(Check, { key: 'follow', id: id('followSpokenLanguage'), checked: c.followSpokenLanguage, onChange: (v) => save({ followSpokenLanguage: v }),
      label: 'Follow the language I speak', help: 'The voice answers in the language of your last utterance.' }),
  ]
}

// Output device: real devices with names after a one-time mic grant; '' = system default.
export function OutputDeviceField({ id, value, onSave }) {
  const [state, setState] = useState({ supported: true, devices: [], labelled: false })
  useEffect(() => {
    let alive = true
    const md = globalThis.navigator && globalThis.navigator.mediaDevices
    const refresh = () => listOutputs(md).then((s) => { if (alive) setState(s) })
    refresh()
    if (md && md.addEventListener) md.addEventListener('devicechange', refresh)
    return () => { alive = false; if (md && md.removeEventListener) md.removeEventListener('devicechange', refresh) }
  }, [])
  const missing = !isPresent(value, state.devices)
  const help = !state.supported ? 'This window cannot list audio devices; the system default is used.'
    : missing ? 'The saved device is not connected: the system default plays until it is back.'
      : 'Where the voice and the sound cues play. Applied when a conversation starts.'
  return h(Field, { label: 'Speaker / output', htmlFor: id, help },
    h('select', { id, className: 'vm-sel', value, 'aria-describedby': id + '-help', disabled: !state.supported, onChange: (e) => onSave(e.target.value) },
      h('option', { value: '' }, 'System default'),
      missing && h('option', { value }, 'Saved device (not connected)'),
      state.devices.map((d) => h('option', { key: d.id, value: d.id }, d.label))),
    state.supported && !state.labelled && state.devices.length > 0 && h('button', { type: 'button', className: 'vm-btn',
      onClick: () => revealLabels().then(setState) }, 'Show device names'))
}

// Voice preset of the selected provider; stored per provider, '' = provider default.
export function VoiceField({ id, provider, voiceName, onSave }) {
  if (provider !== 'gemini' && provider !== 'grok') return null
  const cur = voiceName[provider] || ''
  return h(Field, { label: 'Voice', htmlFor: id, help: `${PROVIDER_LABEL[provider]} voice. Each provider keeps its own choice.` },
    h('select', { id, className: 'vm-sel', value: cur, 'aria-describedby': id + '-help', onChange: (e) => onSave({ ...voiceName, [provider]: e.target.value }) },
      h('option', { value: '' }, 'Provider default'),
      voiceOptions(provider).map((v) => h('option', { key: v.id, value: v.id }, v.label))))
}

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
.vm-btn:hover:not(:disabled){background:var(--bg-hover,rgba(128,128,128,.15));color:var(--text,inherit)}
.vm-btn:active:not(:disabled){background:var(--bg-hover,rgba(128,128,128,.22))}
.vm-btn:disabled{opacity:.5;cursor:default}
.vm-btn.primary{background:var(--accent,currentColor);color:var(--accent-fg,#fff);border-color:transparent}
.vm-btn.primary:hover:not(:disabled),.vm-btn.primary:active:not(:disabled),.vm-btn.primary:focus-visible{background:var(--accent,currentColor);color:var(--accent-fg,#fff);box-shadow:inset 0 0 0 2px color-mix(in srgb,var(--accent-fg,#fff) 35%,transparent)}
.vm-gs{border-color:var(--accent,currentColor)}
.vm-gs ol{margin:4px 0 0;padding-left:20px;font-size:13px;line-height:1.6}
.vm-link{background:none;border:0;padding:0;color:var(--accent,inherit);font:inherit;font-size:12px;cursor:pointer;text-decoration:underline}
.vm-link:focus-visible{outline:2px solid var(--accent,currentColor);outline-offset:2px}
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

export const IMPROVE_HELP = 'Before sending, a short text-model call turns your spoken words into a clear prompt. It sees only what you said, not the session. Off: your words are sent exactly as spoken.'

export const hasAnyKey = (keys) => !!keys && Object.values(keys).some((k) => k && k.set)
export const GETTING_STARTED = [
  'Add a Gemini or Grok API key below.',
  'Pick the provider and your languages.',
  'Open any chat session and click Talk in the bar under the message box. What you say goes to that session as your message.',
]

// Shown in full until a key is saved; after that one line with a "Show getting started" link.
export function GettingStarted({ keys, open, onToggle }) {
  const expanded = !hasAnyKey(keys) || open
  if (!expanded) {
    return h('div', { className: 'vm-sub', style: { margin: 0 } }, 'To talk to a session, click Talk in its composer bar. ',
      h('button', { type: 'button', className: 'vm-link', onClick: () => onToggle(true) }, 'Show getting started'))
  }
  return h('section', { className: 'vm-card vm-gs', 'aria-label': 'Getting started' },
    h('h3', null, 'Getting started'),
    h('ol', null, GETTING_STARTED.map((s, i) => h('li', { key: i }, s))),
    hasAnyKey(keys) && h('button', { type: 'button', className: 'vm-link', style: { marginTop: 6 }, onClick: () => onToggle(false) }, 'Hide'))
}

export function Settings({ api, settings, reload }) {
  const uid = useId().replace(/:/g, '')
  const [gsOpen, setGsOpen] = useState(false)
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
    h(GettingStarted, { keys: settings.keys, open: gsOpen, onToggle: setGsOpen }),

    h(Section, { title: 'Provider and keys', sub: 'Audio and session excerpts are sent to the selected provider (Google or xAI) while voice is active.' },
      h(Field, { label: 'Default provider', htmlFor: id('provider'), help: 'Used when Talk starts without a choice.' }, sel('provider', [['gemini', 'Gemini 4 Live'], ['grok', 'Grok Voice 3.0']])),
      h(KeyField, { id: id('gkey'), label: 'Gemini API key', provider: 'gemini', info: settings.keys.gemini, onSave: saveKey, onRemove: delKey }),
      h(Field, { label: 'Gemini key tier', htmlFor: id('geminiTier'), help: 'Declare which tier the key is on; it only changes the usage estimate and the warning below.' }, sel('geminiTier', [['free', 'Free'], ['paid', 'Paid']])),
      c.geminiTier === 'free' && h('div', { role: 'status', className: 'vm-msg warn' }, 'Free tier: Google may use audio and text to improve its products. Use a paid key before reading real sessions.'),
      h(KeyField, { id: id('xkey'), label: 'xAI API key', provider: 'grok', info: settings.keys.grok, onSave: saveKey, onRemove: delKey })),

    h(Section, { title: 'Languages', sub: `Languages ${PROVIDER_LABEL[c.provider] || 'the provider'} documents for live speech.` },
      h(LanguageFields, { id, c, save })),

    h(Section, { title: 'Audio' },
      h(OutputDeviceField, { id: id('outputDeviceId'), value: c.outputDeviceId || '', onSave: (v) => save({ outputDeviceId: v }) }),
      h(Field, { label: 'Echo handling', htmlFor: id('audioOutput'), help: 'Headset: you talk over the voice freely. Speakers: the voice is protected from hearing itself (half-duplex option on the Talk tab).' },
        sel('audioOutput', [['headset', 'Headset (full duplex)'], ['speakers', 'Speakers (echo guard)']])),
      h(VoiceField, { id: id('voiceName'), provider: c.provider, voiceName: c.voiceName || {}, onSave: (v) => save({ voiceName: v }) }),
      h(Check, { id: id('soundCues'), checked: c.soundCues !== false, onChange: (v) => save({ soundCues: v }),
        label: 'Sound cues', help: 'A short rising tone when voice is ready and a falling tone when it ends. Generated in the page; your microphone is muted while a cue plays.' }),
      h(Check, { id: id('greeting'), checked: c.greeting !== false, onChange: (v) => save({ greeting: v }),
        label: 'Spoken greeting', help: 'On a fresh start the voice asks what you would like to do, in your default language. Skipped if you speak first. It is never sent to the session.' }),
      h(Check, { id: id('improvePrompts'), checked: c.improvePrompts !== false, onChange: (v) => save({ improvePrompts: v }),
        label: 'Improve my prompts', help: IMPROVE_HELP })),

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
      diag && h('pre', { className: 'vm-pre' }, JSON.stringify(diag, null, 2)),
      h(BugReport, { api })))
}

// Bug report helpers: the redacted bundle (owner-only route) can be copied or downloaded; the log path is shown.
export const NEW_ISSUE_URL = 'https://github.com/Bunny-Developer-Org/kirocrew-voice-mode-app/issues/new/choose'

export async function fetchBundle(api) {
  const b = await api.get(`${apiBase}/diagnostics`)
  if (!b || typeof b.text !== 'string') throw new Error('diagnostics: unexpected response')
  return b
}

export function downloadText(text, name = 'voice-mode-diagnostics.txt', doc = globalThis.document, urlApi = globalThis.URL) {
  const url = urlApi.createObjectURL(new Blob([text], { type: 'text/plain' }))
  const a = doc.createElement('a')
  a.href = url; a.download = name
  doc.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => urlApi.revokeObjectURL(url), 1000)
}

function BugReport({ api }) {
  const [msg, setMsg] = useState('')
  const [path, setPath] = useState(null)
  const run = (fn) => async () => {
    try { setMsg(await fn(await fetchBundle(api))) } catch (e) { setMsg('Could not build the bundle: ' + errText(e).slice(0, 160)) }
  }
  const copy = run(async (b) => { await navigator.clipboard.writeText(b.text); return 'Copied. Paste it into the bug report form.' })
  const save = run(async (b) => { downloadText(b.text); return 'Downloaded voice-mode-diagnostics.txt.' })
  const where = run(async (b) => { setPath(b); return '' })
  return h('div', { style: { marginTop: 12, paddingTop: 10, borderTop: '1px solid var(--border, rgba(128,128,128,.25))' } },
    h('div', { className: 'vm-lbl', style: { fontSize: 13, fontWeight: 500, marginBottom: 4 } }, 'Report a problem'),
    h('p', { className: 'vm-sub' }, 'The bundle has versions, OS, non-secret settings and recent log lines, redacted: no API keys, tokens, transcripts, session titles, e-mail addresses or your user name. Review it before posting.'),
    h('div', { className: 'vm-ctl' },
      h('button', { type: 'button', className: 'vm-btn', onClick: copy }, 'Copy diagnostics for a bug report'),
      h('button', { type: 'button', className: 'vm-btn', onClick: save }, 'Download .txt'),
      h('button', { type: 'button', className: 'vm-btn', onClick: where }, 'Show log location'),
      h('a', { className: 'vm-btn', href: NEW_ISSUE_URL, target: '_blank', rel: 'noopener noreferrer', style: { textDecoration: 'none' } }, 'Report a bug')),
    msg && h('div', { role: 'status', className: 'vm-saved', style: { marginTop: 6 } }, msg),
    path && h('div', { style: { marginTop: 6, fontSize: 12 } }, 'Log file: ',
      h('code', { style: { userSelect: 'all', wordBreak: 'break-all' } }, path.logPath),
      h('div', { className: 'vm-help', style: { marginTop: 2 } }, 'Shared as ' + path.logPathShort + ' in the bundle.')))
}

// -- usage (estimate) --------------------------------------------------------------------------------------------
const MODEL_LABEL = { 'gemini/gemini-4-live': 'Gemini 4 Live', 'grok/grok-voice-3.0': 'Grok Voice 3.0',
  'gemini/gemini-3.5-flash-lite': 'Gemini 3.5 Flash-Lite (prompt cleanup)', 'grok/grok-4.20-0309-non-reasoning': 'Grok 4.20 (prompt cleanup)',
  legacy: 'Before per-provider tracking' }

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
    key === 'grok/grok-voice-3.0' ? 'tokens n/a, billed per minute' : fmtTokens(p), h('br'),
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
