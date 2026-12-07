// Loads the REAL ui/dist catalog.mjs, audio-devices.mjs and settings.mjs (host modules stubbed by node_stubs/hooks.mjs)
// and drives the picker logic. Only browser APIs (mediaDevices, AudioContext) are faked. Exit 0 = all checks passed.
import assert from 'node:assert/strict'

const cat = await import('../ui/dist/catalog.mjs')
const dev = await import('../ui/dist/audio-devices.mjs')

if (process.argv[2] === '--dump') {
  console.log(JSON.stringify({ VOICES: cat.VOICES, LANGUAGES: cat.LANGUAGES }))
  process.exit(0)
}

// names, no codes
assert.equal(cat.languageName('pl'), 'Polish')
assert.equal(cat.languageName('en-US'), 'English (United States)')
assert.equal(cat.languageName('zh-Hans'), 'Chinese (Simplified)')
for (const p of ['gemini', 'grok', 'openai']) {
  for (const o of cat.languageOptions(p)) assert.ok(o.name && o.name !== o.code, `${p} ${o.code} has a name`)
}
// migration of stored codes onto each provider's list
assert.equal(cat.matchLanguage('en-US', 'gemini'), 'en-US')
assert.equal(cat.matchLanguage('pl-PL', 'gemini'), 'pl')
assert.equal(cat.matchLanguage('en-US', 'grok'), 'en')
assert.equal(cat.matchLanguage('pl-PL', 'grok'), '', 'Polish is not documented for Grok')
assert.equal(cat.matchLanguage('pl-PL', 'openai'), 'pl')
assert.equal(cat.matchLanguage('en-US', 'openai'), 'en')
assert.equal(cat.matchLanguage('es', 'grok'), 'es-MX', 'base match picks the first regional entry')
// other-languages toggle: cap, no duplicates, never the default language
let o = cat.toggleOther([], 'pl', true, 'en-US')
assert.deepEqual(o, ['pl'])
o = cat.toggleOther(o, 'de', true, 'en-US'); o = cat.toggleOther(o, 'fr', true, 'en-US'); o = cat.toggleOther(o, 'it', true, 'en-US')
assert.deepEqual(o, ['pl', 'de', 'fr'], 'capped at MAX_OTHER_LANGUAGES')
assert.deepEqual(cat.toggleOther(o, 'de', false, 'en-US'), ['pl', 'fr'])
assert.deepEqual(cat.toggleOther(['en-US'], 'pl', true, 'en-US'), ['pl'], 'the default language is dropped')
// voices
assert.equal(cat.voiceOptions('grok')[1].label, 'Eve (energetic and upbeat)')
assert.ok(cat.voiceOptions('gemini').some((v) => v.id === 'Kore'))
assert.deepEqual(cat.voiceOptions('openai').map((v) => v.id).slice(-2), ['marin', 'cedar'])

// devices: list, labels after a grant, sink apply / unsupported / fallback
const fakeMd = (labelled) => ({
  granted: labelled,
  async enumerateDevices() {
    return [{ kind: 'audioinput', deviceId: 'mic1', label: this.granted ? 'Mic' : '' },
      { kind: 'audiooutput', deviceId: 'default', label: this.granted ? 'Default' : '' },
      { kind: 'audiooutput', deviceId: 'spk1', label: this.granted ? 'AirPods' : '' }]
  },
  async getUserMedia() { this.granted = true; return { getTracks: () => [{ stop() {} }] } },
})
const md = fakeMd(false)
let s = await dev.listOutputs(md)
assert.deepEqual(s, { supported: true, labelled: false, devices: [{ id: 'spk1', label: 'Output device 1' }] })
s = await dev.revealLabels(md)
assert.equal(s.labelled, true); assert.equal(s.devices[0].label, 'AirPods')
assert.deepEqual(await dev.listOutputs(undefined), { supported: false, devices: [], labelled: false })
assert.equal(dev.isPresent('spk1', s.devices), true); assert.equal(dev.isPresent('gone', s.devices), false); assert.equal(dev.isPresent('', []), true)
const calls = []
assert.equal(await dev.applySink({ setSinkId: async (id) => { calls.push(id) } }, 'spk1'), 'applied')
assert.equal(await dev.applySink({}, 'spk1'), 'unsupported')
assert.equal(await dev.applySink({ setSinkId: async () => {} }, ''), 'default')
assert.equal(await dev.applySink({ setSinkId: async (id) => { calls.push(id); if (id) throw new Error('NotFoundError') } }, 'gone'), 'fallback')
assert.deepEqual(calls, ['spk1', 'gone', ''], 'a missing device falls back to the default sink')

// settings.mjs: the real components run with the stubbed React (effects run at once)
Object.defineProperty(globalThis, 'navigator', { value: { mediaDevices: fakeMd(true) }, configurable: true })
const st = await import('../ui/dist/settings.mjs')
const saves = []
const save = (p) => { saves.push(p) }
const id = (n) => 'x-' + n
const c = { provider: 'gemini', language: 'en-US', transcriptionLanguages: ['pl-PL'], followSpokenLanguage: true,
  voiceName: { gemini: '', grok: 'eve' }, outputDeviceId: 'spk1', audioOutput: 'headset' }
assert.doesNotThrow(() => st.LanguageFields({ id, c, save }))
assert.doesNotThrow(() => st.LanguageFields({ id, c: { ...c, provider: 'grok' }, save }))
assert.doesNotThrow(() => st.OutputDeviceField({ id: 'x', value: 'spk1', onSave: save }))
assert.equal(st.VoiceField({ id: 'x', provider: 'test', voiceName: {}, onSave: save }), null)
assert.doesNotThrow(() => st.VoiceField({ id: 'x', provider: 'grok', voiceName: c.voiceName, onSave: save }))
assert.doesNotThrow(() => st.Settings({ api: { get: async () => ({}) }, settings: { config: c, keys: { gemini: {}, grok: {} }, minutesToday: 0 }, reload: async () => {} }))

// cues and voice-client import the device helper with the build query (one instance per page)
await import('../ui/dist/cues.mjs')
await import('../ui/dist/voice-client.mjs')
console.log('settings pickers checks ok')
