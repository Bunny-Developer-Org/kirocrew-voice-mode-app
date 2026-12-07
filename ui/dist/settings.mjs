// Voice Mode Settings page. Hand-written ESM (no JSX, no bundler). Styling uses only the host's theme tokens
// (--text, --text-strong, --muted, --border, --border-strong, --card, --bg-elevated, --bg-hover, --accent, --accent-fg,
// --ok, --ok-text, --ok-subtle, --warn, --warn-subtle, --danger, --danger-text, --danger-subtle, --radius-md); the host
// switches them for dark/light, so nothing here hard-codes a colour. Tokens verified in the installed dashboard
// stylesheet (first-load-shared-*.css). The row layout mirrors the host's Settings pages: a heading above a rounded
// bordered card (host: rounded-xl border border-border bg-card), rows with the label (+ info icon) on the left and the
// control on the right, thin dividers, muted helper text under the label, a 36x20 switch for booleans.
// shortcut: fallbacks after each token only matter if the host ever stops defining it; they are neutral greys.
import React, { useEffect, useId, useState } from 'react'
import { apiBase } from './voice-client.mjs?v=0.2.0+dev.20261207.6'
import { MAX_OTHER_LANGUAGES, languageName, languageOptions, matchLanguage, toggleOther, voiceOptions } from './catalog.mjs?v=0.2.0+dev.20261207.6'
import { isPresent, listOutputs, revealLabels } from './audio-devices.mjs?v=0.2.0+dev.20261207.6'

const h = React.createElement
const PROVIDER_LABEL = { gemini: 'Gemini 4 Live', grok: 'Grok Voice 3.0', openai: 'OpenAI Realtime', test: 'Test tone' }

// Default language (single) and other languages (up to 3, checkbox list with a filter). Values stay BCP-47 codes;
// stored codes are mapped onto the provider's list (pl-PL -> pl) and saved in the list's form on the next change.
export function LanguageFields({ id, c, save }) {
  const provider = c.provider === 'grok' || c.provider === 'openai' ? c.provider : 'gemini'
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
    h(Field, { key: 'oth', stack: true, label: 'Other languages I speak', htmlFor: id('otherFilter'), help: `Up to ${MAX_OTHER_LANGUAGES}. Used as transcription hints so short phrases are not misheard as another language.` },
      h('div', { style: { display: 'flex', flexDirection: 'column', gap: 6, width: '100%', maxWidth: 420 } },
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
  if (provider !== 'gemini' && provider !== 'grok' && provider !== 'openai') return null
  const cur = voiceName[provider] || ''
  return h(Field, { label: 'Voice', info: 'Each provider has its own list.', htmlFor: id, help: `${PROVIDER_LABEL[provider]} voice. Each provider keeps its own choice.` },
    h('select', { id, className: 'vm-sel', value: cur, 'aria-describedby': id + '-help', onChange: (e) => onSave({ ...voiceName, [provider]: e.target.value }) },
      h('option', { value: '' }, 'Provider default'),
      voiceOptions(provider).map((v) => h('option', { key: v.id, value: v.id }, v.label))))
}

export const CSS = `
.vm-set{display:flex;flex-direction:column;gap:20px;max-width:720px;color:var(--text,inherit)}
.vm-sec{display:flex;flex-direction:column;gap:0}
.vm-sec>h3{margin:0 0 8px;padding:0 4px;font-size:16px;font-weight:600;color:var(--text-strong,var(--text,inherit))}
.vm-sub{margin:0 0 8px;padding:0 4px;font-size:12px;color:var(--muted,inherit)}
.vm-card{background:var(--card,transparent);border:1px solid var(--border,rgba(128,128,128,.35));border-radius:var(--radius-md,8px)}
.vm-card>*+*{border-top:1px solid var(--border,rgba(128,128,128,.25))}
.vm-card>:first-child{border-top-left-radius:inherit;border-top-right-radius:inherit}
.vm-card>:last-child{border-bottom-left-radius:inherit;border-bottom-right-radius:inherit}
.vm-pad{padding:12px 16px}
.vm-pad>.vm-sub,.vm-pad>.vm-msg{margin-left:0;margin-right:0}
.vm-pad>:last-child{margin-bottom:0}
.vm-row{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px 24px;padding:12px 16px}
.vm-rl{flex:1 1 220px;min-width:0}
.vm-lblline{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.vm-lblline>label,.vm-lblline>.vm-lbl{font-size:13px;font-weight:600;color:var(--text,inherit)}
.vm-help{margin:2px 0 0;font-size:12px;line-height:1.5;color:var(--muted,inherit)}
.vm-ctl{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:flex-end;min-width:0;max-width:100%}
.vm-row.stack .vm-ctl{flex:1 1 100%;justify-content:flex-start}
.vm-row.tog{flex-wrap:nowrap}
.vm-row.tog>.vm-rl{flex:1 1 auto}
.vm-info{position:relative;display:inline-flex;align-items:center;justify-content:center;width:14px;height:14px;box-sizing:border-box;border:1px solid var(--muted,currentColor);border-radius:50%;font-size:10px;font-weight:600;line-height:1;font-style:normal;color:var(--muted,inherit);cursor:help}
.vm-info:hover,.vm-info:focus-visible{color:var(--text,inherit);border-color:var(--text,currentColor)}
.vm-info:focus-visible{outline:2px solid var(--accent,currentColor);outline-offset:2px}
.vm-info::after{content:attr(data-tip);display:none;position:absolute;z-index:10;left:-4px;top:calc(100% + 6px);width:max-content;max-width:min(260px,70vw);padding:6px 8px;border:1px solid var(--border-strong,var(--border,rgba(128,128,128,.5)));border-radius:var(--radius-md,6px);background:var(--bg-elevated,var(--card,Canvas));color:var(--text,inherit);font-size:12px;font-weight:400;line-height:1.4;text-align:left;white-space:normal}
.vm-info:hover::after,.vm-info:focus-visible::after{display:block}
.vm-in,.vm-sel{background:var(--bg-elevated,transparent);color:var(--text,inherit);border:1px solid var(--border,rgba(128,128,128,.5));border-radius:var(--radius-md,6px);padding:6px 10px;font:inherit;font-size:13px;min-width:0;max-width:100%}
.vm-in:hover,.vm-sel:hover{border-color:var(--border-strong,var(--border,rgba(128,128,128,.5)))}
.vm-in.sm{width:90px;text-align:right}.vm-in.md{width:180px}.vm-in.key{flex:1 1 200px;font-family:ui-monospace,monospace}
.vm-in:focus-visible,.vm-sel:focus-visible,.vm-btn:focus-visible,.vm-chk:focus-visible,.vm-sw:focus-visible,.vm-segb:focus-visible,.vm-tblwrap:focus-visible{outline:2px solid var(--accent,currentColor);outline-offset:2px}
.vm-btn{background:transparent;color:var(--text,inherit);border:1px solid var(--border,rgba(128,128,128,.5));border-radius:var(--radius-md,6px);padding:4px 10px;font:inherit;font-size:13px;cursor:pointer}
.vm-btn:hover:not(:disabled){background:var(--bg-hover,rgba(128,128,128,.15));border-color:var(--border-strong,var(--border,rgba(128,128,128,.5)));color:var(--text,inherit)}
.vm-btn:active:not(:disabled){background:var(--bg-hover,rgba(128,128,128,.22))}
.vm-btn:disabled,.vm-btn.primary:disabled{background:var(--bg-hover,transparent);color:var(--muted,inherit);border-color:var(--border,currentColor);cursor:default}
.vm-btn.primary{background:var(--accent,currentColor);color:var(--accent-fg,#fff);border-color:transparent}
.vm-btn.primary:hover:not(:disabled),.vm-btn.primary:active:not(:disabled),.vm-btn.primary:focus-visible{background:var(--accent,currentColor);color:var(--accent-fg,#fff);box-shadow:inset 0 0 0 2px color-mix(in srgb,var(--accent-fg,#fff) 35%,transparent)}
.vm-btn.danger{color:var(--danger-text,color-mix(in srgb,var(--danger,#c33) 55%,var(--text,#000)))}
.vm-btn.danger:hover:not(:disabled){background:var(--danger-subtle,var(--bg-hover,rgba(128,128,128,.15)));border-color:var(--danger,currentColor);color:var(--danger-text,color-mix(in srgb,var(--danger,#c33) 55%,var(--text,#000)))}
.vm-sw{position:relative;flex:none;width:36px;height:20px;padding:0;border:0;border-radius:999px;background:var(--border-strong,var(--border,rgba(128,128,128,.5)));cursor:pointer;transition:background .15s}
.vm-sw.on{background:var(--accent,currentColor)}
.vm-sw:disabled{opacity:.4;cursor:not-allowed}
.vm-knob{position:absolute;top:2px;left:2px;width:16px;height:16px;border-radius:50%;background:var(--muted,currentColor);transition:transform .15s}
.vm-sw.on .vm-knob{transform:translateX(16px);background:var(--accent-fg,Canvas)}
.vm-seg{display:inline-flex;padding:2px;gap:2px;border:1px solid var(--border,rgba(128,128,128,.35));border-radius:var(--radius-md,8px);background:var(--bg-hover,transparent)}
.vm-segb{background:transparent;color:var(--text,inherit);border:0;border-radius:calc(var(--radius-md,8px) - 2px);padding:4px 12px;font:inherit;font-size:13px;cursor:pointer}
.vm-segb:hover:not(.on){background:var(--bg-elevated,transparent);color:var(--text,inherit)}
.vm-segb.on{background:var(--card,Canvas);color:var(--text-strong,var(--text,inherit));font-weight:600;box-shadow:0 0 0 1px var(--border,rgba(128,128,128,.35))}
.vm-gs{--vm-gs:1}
.vm-gs ol{margin:0;padding-left:20px;font-size:13px;line-height:1.6}
.vm-link{background:none;border:0;padding:0;color:var(--accent,inherit);font:inherit;font-size:12px;cursor:pointer;text-decoration:underline}
.vm-link:focus-visible{outline:2px solid var(--accent,currentColor);outline-offset:2px}
.vm-badge{display:inline-block;padding:1px 8px;border-radius:999px;font-size:11px;font-weight:600;border:1px solid transparent}
.vm-badge.ok{background:var(--ok-subtle,transparent);color:var(--ok-text,color-mix(in srgb,var(--ok,#16a34a) 45%,var(--text,#000)));border-color:var(--ok-subtle,currentColor)}
.vm-badge.off{color:var(--muted,inherit);border-color:var(--border,currentColor)}
.vm-msg{font-size:13px;padding:8px 12px;border-radius:var(--radius-md,6px);border:1px solid currentColor}
.vm-msg.err{color:var(--danger-text,color-mix(in srgb,var(--danger,#c33) 55%,var(--text,#000)));background:var(--danger-subtle,transparent)}
.vm-msg.warn{color:color-mix(in srgb,var(--warn,#a16207) 55%,var(--text,currentColor));background:var(--warn-subtle,transparent);border-color:var(--warn,currentColor)}
.vm-msg.ok{color:var(--ok-text,color-mix(in srgb,var(--ok,#16a34a) 45%,var(--text,#000)))}
.vm-chk{margin-top:0;width:16px;height:16px;accent-color:var(--accent,auto)}
.vm-tblwrap{overflow-x:auto}
.vm-tbl{border-collapse:collapse;width:100%;font-size:13px;min-width:520px}
.vm-tbl th{text-align:left;font-weight:600;color:var(--muted,inherit);font-size:12px}
.vm-tbl th,.vm-tbl td{padding:6px 10px;border-bottom:1px solid var(--border,rgba(128,128,128,.25));vertical-align:top}
.vm-est{text-decoration:underline dotted;cursor:help}
.vm-pre{white-space:pre-wrap;font-size:12px;background:var(--bg-elevated,transparent);border:1px solid var(--border,rgba(128,128,128,.35));border-radius:var(--radius-md,6px);padding:8px;margin:0;overflow:auto}
.vm-saved:not(:empty){align-self:flex-start;font-size:12px;padding:2px 10px;border-radius:999px;background:var(--ok-subtle,transparent);color:var(--ok-text,color-mix(in srgb,var(--ok,#16a34a) 45%,var(--text,#000)))}
.vm-callout{display:flex;gap:10px;align-items:flex-start;padding:12px 16px;border:1px solid var(--border,rgba(128,128,128,.35));border-radius:var(--radius-md,8px);background:var(--bg-elevated,transparent);color:var(--text,inherit)}
.vm-callout p{margin:0;flex:1 1 auto;min-width:0;font-size:13px;line-height:1.5;overflow-wrap:anywhere}
.vm-callout-ic{flex:none;display:inline-flex;align-items:center;justify-content:center;width:16px;height:16px;margin-top:2px;box-sizing:border-box;border:1px solid var(--accent,currentColor);border-radius:50%;font-size:11px;font-weight:600;line-height:1;color:var(--accent,inherit)}
.vm-title{margin:0;font-size:24px;font-weight:700;letter-spacing:-.01em;color:var(--text-strong,var(--text,inherit))}
.vm-subtitle{margin:4px 0 14px;font-size:14px;color:var(--muted,inherit)}
@media (max-width:560px){.vm-row:not(.tog){flex-direction:column;align-items:stretch}.vm-row:not(.tog) .vm-ctl{justify-content:flex-start}.vm-rl{flex-basis:auto}.vm-in.md,.vm-in.sm{width:100%}.vm-in.sm{text-align:left}.vm-sel{width:100%}.vm-seg{display:flex}.vm-segb{flex:1}.vm-row,.vm-pad{padding:12px}}
`

const errText = (e) => String((e && e.message) || e)

// A row: label (+ info icon) and muted helper text on the left, control on the right. `group` names a non-input control
// (segmented): the label is then a span and the control gets aria-labelledby. `stack` puts the control under the label.
function Info({ text }) {
  return h('span', { className: 'vm-info', role: 'img', tabIndex: 0, 'aria-label': 'More information: ' + text, 'data-tip': text }, 'i')
}

function Field({ label, htmlFor, group, help, info, pill, stack, children }) {
  const key = htmlFor || group
  return h('div', { className: 'vm-row' + (stack ? ' stack' : '') },
    h('div', { className: 'vm-rl' },
      h('div', { className: 'vm-lblline' },
        htmlFor ? h('label', { htmlFor }, label) : h('span', { className: 'vm-lbl', id: group ? group + '-lbl' : undefined }, label),
        info && h(Info, { text: info }), pill),
      help && h('p', { className: 'vm-help', id: key ? key + '-help' : undefined }, help)),
    h('div', { className: 'vm-ctl' }, children))
}

function Section({ title, sub, children, className }) {
  return h('section', { className: 'vm-sec' + (className ? ' ' + className : ''), 'aria-label': title }, h('h3', null, title), sub && h('p', { className: 'vm-sub' }, sub),
    h('div', { className: 'vm-card' }, children))
}

// Boolean setting: a switch (role=switch) on the right, labelled by the row's label.
function Check({ id, checked, onChange, label, help, info }) {
  return h('div', { className: 'vm-row tog' },
    h('div', { className: 'vm-rl' },
      h('div', { className: 'vm-lblline' }, h('label', { htmlFor: id }, label), info && h(Info, { text: info })),
      h('p', { className: 'vm-help', id: id + '-help' }, help)),
    h('button', { id, type: 'button', role: 'switch', 'aria-checked': !!checked, 'aria-describedby': id + '-help',
      className: 'vm-sw' + (checked ? ' on' : ''), onClick: () => onChange(!checked) }, h('span', { className: 'vm-knob', 'aria-hidden': 'true' })))
}

// Two or three exclusive choices, like the host's Chat | CLI control. Arrow keys move the choice (radio group).
export function Segmented({ id, value, options, onChange }) {
  const move = (e, i) => {
    const d = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 0
    if (!d) return
    e.preventDefault()
    onChange(options[(i + d + options.length) % options.length][0])
  }
  return h('div', { id, role: 'radiogroup', 'aria-labelledby': id + '-lbl', 'aria-describedby': id + '-help', className: 'vm-seg' },
    options.map(([v, l], i) => h('button', { key: v, type: 'button', role: 'radio', 'aria-checked': value === v, tabIndex: value === v || (!options.some((o) => o[0] === value) && i === 0) ? 0 : -1,
      className: 'vm-segb' + (value === v ? ' on' : ''), onClick: () => value !== v && onChange(v), onKeyDown: (e) => move(e, i) }, l)))
}

function KeyField({ id, label, provider, info, note = '', onSave, onRemove }) {
  const [val, setVal] = useState('')
  const [show, setShow] = useState(false)
  const [busy, setBusy] = useState(false)
  const set = info && info.set
  const doSave = async () => { setBusy(true); try { if (await onSave(provider, val)) setVal('') } finally { setBusy(false) } }
  return h(Field, { label, htmlFor: id, stack: true, help: 'Stored in a masked folder on this machine. Never shown again; only the last four characters.' + note,
    pill: h('span', { className: 'vm-badge ' + (set ? 'ok' : 'off') }, set ? `Saved …${info.last4}` : 'Not set') },
    h('input', { id, className: 'vm-in key', type: show ? 'text' : 'password', autoComplete: 'off', spellCheck: false, value: val,
      placeholder: set ? 'paste a new key to replace' : 'paste key', 'aria-describedby': id + '-help', onChange: (e) => setVal(e.target.value) }),
    h('button', { type: 'button', className: 'vm-btn', 'aria-pressed': show, onClick: () => setShow(!show) }, show ? 'Hide' : 'Show'),
    h('button', { type: 'button', className: 'vm-btn primary', disabled: !val || busy, onClick: doSave }, 'Save key'),
    set && h('button', { type: 'button', className: 'vm-btn danger', onClick: () => onRemove(provider) }, 'Remove'))
}

export const IMPROVE_HELP = 'Before sending, a short text-model call turns your spoken words into a clear prompt. It sees only what you said, not the session. Off: your words are sent exactly as spoken.'

// Voice keys only: an Anthropic key alone (prompt cleanup for OpenAI) cannot start a conversation.
export const hasAnyKey = (keys) => !!keys && ['gemini', 'grok', 'openai'].some((p) => keys[p] && keys[p].set)
export const GETTING_STARTED = [
  'Add a Gemini, Grok or OpenAI API key below.',
  'Pick the provider and your languages.',
  'Open any chat session and click Talk in the bar under the message box. What you say goes to that session as your message.',
]

// Shown in full until a key is saved; after that one line with a "Show getting started" link.
export function GettingStarted({ keys, open, onToggle }) {
  const expanded = !hasAnyKey(keys) || open
  if (!expanded) {
    return h('div', { className: 'vm-sub' }, 'To talk to a session, click Talk in its composer bar. ',
      h('button', { type: 'button', className: 'vm-link', onClick: () => onToggle(true) }, 'Show getting started'))
  }
  return h('section', { className: 'vm-sec vm-gs', 'aria-label': 'Getting started' },
    h('h3', null, 'Getting started'),
    h('div', { className: 'vm-card' }, h('div', { className: 'vm-pad' },
      h('ol', null, GETTING_STARTED.map((s, i) => h('li', { key: i }, s))),
      hasAnyKey(keys) && h('button', { type: 'button', className: 'vm-link', style: { marginTop: 6 }, onClick: () => onToggle(false) }, 'Hide'))))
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
  const seg = (name, opts) => h(Segmented, { id: id(name), value: c[name], options: opts, onChange: (v) => save({ [name]: v }) })
  const num = (name) => h('input', { id: id(name), type: 'number', min: 0, className: 'vm-in sm', value: c[name], 'aria-describedby': id(name) + '-help', onChange: (e) => save({ [name]: Number(e.target.value) }) })
  return h('div', { className: 'vm-set' },
    h('style', null, CSS),
    err && h('div', { role: 'alert', className: 'vm-msg err' }, err),
    h('div', { role: 'status', 'aria-live': 'polite', className: 'vm-saved' }, saved),
    h(GettingStarted, { keys: settings.keys, open: gsOpen, onToggle: setGsOpen }),

    h(Section, { title: 'Provider and keys', sub: 'Audio and session excerpts are sent to the selected provider (Google, xAI or OpenAI) while voice is active. With OpenAI, the text of Improve my prompts goes to Anthropic.' },
      h(Field, { label: 'Default provider', group: id('provider'), help: 'Used when Talk starts without a choice.', info: 'The voice service that hears you and speaks back.' }, seg('provider', [['gemini', 'Gemini 4 Live'], ['grok', 'Grok Voice 3.0'], ['openai', 'OpenAI Realtime']])),
      h(KeyField, { id: id('gkey'), label: 'Gemini API key', provider: 'gemini', info: settings.keys.gemini, onSave: saveKey, onRemove: delKey }),
      h(Field, { label: 'Gemini key tier', info: 'Only changes the usage estimate and the free-tier warning. It does not change your key.', group: id('geminiTier'), help: 'Declare which tier the key is on; it only changes the usage estimate and the warning below.' }, seg('geminiTier', [['free', 'Free'], ['paid', 'Paid']])),
      c.geminiTier === 'free' && h('div', { className: 'vm-pad' }, h('div', { role: 'status', className: 'vm-msg warn' }, 'Free tier: Google may use audio and text to improve its products. Use a paid key before reading real sessions.')),
      h(KeyField, { id: id('xkey'), label: 'xAI API key', provider: 'grok', info: settings.keys.grok, onSave: saveKey, onRemove: delKey }),
      h(KeyField, { id: id('okey'), label: 'OpenAI API key', provider: 'openai', info: settings.keys.openai, onSave: saveKey, onRemove: delKey,
        note: ' Model: gpt-realtime-2.1. Not yet tested against the live OpenAI API.' }),
      h(KeyField, { id: id('akey'), label: 'Anthropic API key (OpenAI prompt cleanup)', provider: 'anthropic', info: settings.keys.anthropic, onSave: saveKey, onRemove: delKey,
        note: ' Used only for Improve my prompts when OpenAI is the provider: your spoken words go to Anthropic (claude-haiku-5-5). Not yet tested against the live Anthropic API.' }),
      c.provider === 'openai' && c.improvePrompts && !(settings.keys.anthropic && settings.keys.anthropic.set) && h('div', { className: 'vm-pad' },
        h('div', { role: 'status', className: 'vm-msg warn' }, 'OpenAI is selected and no Anthropic key is set: Improve my prompts is skipped and your words are sent exactly as spoken. Add an Anthropic key above to use it.'))),

    h(Section, { title: 'Languages', sub: `Languages ${PROVIDER_LABEL[c.provider] || 'the provider'} documents for live speech.` },
      h(LanguageFields, { id, c, save })),

    h(Section, { title: 'Audio' },
      h(OutputDeviceField, { id: id('outputDeviceId'), value: c.outputDeviceId || '', onSave: (v) => save({ outputDeviceId: v }) }),
      h(Field, { label: 'Echo handling', group: id('audioOutput'), info: 'Pick Speakers if the voice can hear itself.', help: 'Headset: you talk over the voice freely. Speakers: the voice is protected from hearing itself (half-duplex option on the Test voice tab).' },
        seg('audioOutput', [['headset', 'Headset'], ['speakers', 'Speakers']])),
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
      h(Field, { label: 'Idle auto-off (min)', info: 'Allowed range: 1 to 30 minutes.', htmlFor: id('idleMinutes'), help: 'Voice stops after this long without speech.' }, num('idleMinutes')),
      h(Field, { label: 'Daily cap (min)', info: 'Voice stops and will not start again today once this many minutes are used. Allowed range: 1 to 600.', htmlFor: id('dailyCapMinutes'), help: `Used today: ${settings.minutesToday} min.` }, num('dailyCapMinutes'))),

    h(UsagePanel, { api }),

    h(Section, { title: 'Diagnostics', sub: 'Checks the backend, gateway token and provider reachability without sending audio.' },
      h(Field, { label: 'Check this install', help: 'Nothing is recorded or sent to a provider.' },
        h('button', { type: 'button', className: 'vm-btn', onClick: runDiag }, 'Run diagnostics (plan step 1)')),
      diag && h('div', { className: 'vm-pad' }, h('pre', { className: 'vm-pre' }, JSON.stringify(diag, null, 2))),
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
  return h('div', { className: 'vm-row stack' },
    h('div', { className: 'vm-rl' },
      h('div', { className: 'vm-lblline' }, h('span', { className: 'vm-lbl' }, 'Report a problem')),
      h('p', { className: 'vm-help' }, 'The bundle has versions, OS, non-secret settings and recent log lines, redacted: no API keys, tokens, transcripts, session titles, e-mail addresses or your user name. Review it before posting.')),
    h('div', { className: 'vm-ctl' },
      h('button', { type: 'button', className: 'vm-btn', onClick: copy }, 'Copy diagnostics for a bug report'),
      h('button', { type: 'button', className: 'vm-btn', onClick: save }, 'Download .txt'),
      h('button', { type: 'button', className: 'vm-btn', onClick: where }, 'Show log location'),
      h('a', { className: 'vm-btn', href: NEW_ISSUE_URL, target: '_blank', rel: 'noopener noreferrer', style: { textDecoration: 'none' } }, 'Report a bug')),
    msg && h('div', { role: 'status', className: 'vm-help', style: { flex: '1 1 100%' } }, msg),
    path && h('div', { className: 'vm-help', style: { flex: '1 1 100%' } }, 'Log file: ',
      h('code', { style: { userSelect: 'all', wordBreak: 'break-all' } }, path.logPath),
      h('div', null, 'Shared as ' + path.logPathShort + ' in the bundle.')))
}

// -- usage (estimate) --------------------------------------------------------------------------------------------
const MODEL_LABEL = { 'gemini/gemini-4-live': 'Gemini 4 Live', 'grok/grok-voice-3.0': 'Grok Voice 3.0',
  'gemini/gemini-3.5-flash-lite': 'Gemini 3.5 Flash-Lite (prompt cleanup)', 'grok/grok-4.20-0309-non-reasoning': 'Grok 4.20 (prompt cleanup)',
  'openai/gpt-realtime-2.1': 'OpenAI Realtime 2.1', 'openai/gpt-4o-mini': 'GPT-4o mini (prompt cleanup, old)', 'anthropic/claude-haiku-5-5': 'Claude Haiku 5.5 (prompt cleanup)',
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
  return h(Section, { title: 'Usage per model (estimate)' }, h('div', { className: 'vm-pad' },
    u.pricesStale && h('div', { role: 'status', className: 'vm-msg warn', style: { marginBottom: 8 } },
      `Prices last checked ${u.pricesChecked} (over ${u.staleAfterDays} days ago); verify against the vendor pricing pages: `,
      link(u.sources.gemini, 'Gemini'), ', ', link(u.sources.grok, 'xAI'), ', ', link(u.sources.openai, 'OpenAI'), ', ', link(u.sources.anthropic, 'Anthropic')),
    u.geminiTier === 'free' && h('p', { className: 'vm-sub', style: { padding: 0 } }, 'Gemini key is declared free tier: no charge; the estimate shows paid-tier prices.'),
    keys.length === 0 ? h('p', { className: 'vm-sub', style: { padding: 0 } }, 'No usage recorded yet.') :
      h('div', { className: 'vm-tblwrap', tabIndex: 0, role: 'region', 'aria-label': 'Usage per model, scrollable table' }, h('table', { className: 'vm-tbl' },
        h('thead', null, h('tr', null, ['Model', 'Today', 'This month', 'Total'].map((x) => h('th', { key: x, scope: 'col' }, x)))),
        h('tbody', null, keys.map((k) => h('tr', { key: k },
          h('th', { scope: 'row' }, MODEL_LABEL[k] || k),
          period(u.models[k].today, k), period(u.models[k].month, k), period(u.models[k].total, k)))))),
    h('p', { className: 'vm-sub', style: { marginTop: 8, padding: 0 } }, u.tooltip, ' Real totals: ',
      link(u.vendorUsagePages.gemini, 'AI Studio Usage'), ', ', link(u.vendorUsagePages.grok, 'xAI Console'), ', ', link(u.vendorUsagePages.openai, 'OpenAI Usage'), ', ', link(u.vendorUsagePages.anthropic, 'Anthropic Console'), '. ',
      `Prices dated ${u.pricesChecked}.`)))
}
