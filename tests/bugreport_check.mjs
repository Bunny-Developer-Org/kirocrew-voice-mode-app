// Loads the REAL ui/dist/settings.mjs (host modules stubbed) and drives the bug-report helpers. Exit 0 = ok.
import assert from 'node:assert/strict'

const st = await import('../ui/dist/settings.mjs')
assert.equal(st.NEW_ISSUE_URL, 'https://github.com/Bunny-Developer-Org/kirocrew-voice-mode-app/issues/new/choose')

let asked = ''
const api = { get: async (u) => { asked = u; return { text: 'bundle text', logPath: '/x/backend.log', logPathShort: '~/backend.log' } } }
const b = await st.fetchBundle(api)
assert.equal(asked, '/apps/voice-mode/api/diagnostics')
assert.equal(b.text, 'bundle text')
await assert.rejects(st.fetchBundle({ get: async () => ({}) }), /unexpected response/)

// download: a text Blob through an <a download> click, the object URL revoked afterwards
const made = []
const doc = { body: { appendChild: (a) => made.push(a) }, createElement: () => ({ click() { this.clicked = true }, remove() { this.removed = true } }) }
let revoked = ''
const urlApi = { createObjectURL: (blob) => { assert.equal(blob.type, 'text/plain'); return 'blob:1' }, revokeObjectURL: (u) => { revoked = u } }
st.downloadText('hello', 'voice-mode-diagnostics.txt', doc, urlApi)
assert.equal(made[0].download, 'voice-mode-diagnostics.txt'); assert.equal(made[0].href, 'blob:1')
assert.ok(made[0].clicked && made[0].removed)
await new Promise((r) => setTimeout(r, 1100))
assert.equal(revoked, 'blob:1')
console.log('bugreport checks ok')
