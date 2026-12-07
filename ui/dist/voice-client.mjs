// Voice client: ticket -> loopback WebSocket -> mic capture + playback worklets.
// Plain ESM, no framework, no build step. `api` is the host's scoped client (useAppApi()).
//
// Wire protocol: see backend/voice_session.py. Up: PCM16 16 kHz binary + JSON text.
// Down: PCM16 24 kHz binary + JSON text.

import { applySink } from './audio-devices.mjs?v=0.2.0+dev.20261207.5'

const BASE = '/apps/voice-mode/api'
const CAPTURE_URL = new URL('./capture-worklet.js', import.meta.url).href
const PLAYBACK_URL = new URL('./playback-worklet.js', import.meta.url).href
const MAX_BUFFERED = 1024 * 1024 // drop uplink frames rather than build latency
const VOICED_RMS = 600 // Int16 RMS above which a frame counts as speech (approximate)

export class VoiceClient {
  constructor({ api, onEvent }) {
    this.api = api
    this.onEvent = onEvent
    this.ws = null
    this.mic = null // { stream, ctx, node, settings }
    this.play = null // { ctx, node }
    this.lastVoiced = 0
    this.awaitingFirst = false
    this.bytesUp = 0
    this.mutedUntil = 0
    this.outputDeviceId = ''
    this.sink = 'default'
  }

  emit(e) {
    try { this.onEvent(e) } catch (_) { /* a UI error must not break the audio path */ }
  }

  // -- connection -----------------------------------------------------------
  async connect() {
    if (this.ws && this.ws.readyState <= 1) return
    const { port, ticket } = await this.api.post(`${BASE}/ws-ticket`)
    const ws = new WebSocket(`ws://127.0.0.1:${port}/ws`, ['vm.v1', `vm-ticket.${ticket}`])
    ws.binaryType = 'arraybuffer'
    await new Promise((resolve, reject) => {
      ws.onopen = () => resolve()
      ws.onerror = () => reject(new Error('could not open the voice socket (CSP, port or ticket)'))
    })
    ws.onmessage = (m) => this.onMessage(m)
    ws.onclose = (ev) => { this.emit({ t: 'socket_closed', code: ev && ev.code }); this.teardownAudio() }
    this.ws = ws
    await this.ensurePlayback()
  }

  sendJson(obj) {
    if (this.ws && this.ws.readyState === 1) this.ws.send(JSON.stringify(obj))
  }

  onMessage(m) {
    if (typeof m.data !== 'string') {
      if (this.awaitingFirst) {
        this.awaitingFirst = false
        // Approximate time to first audio: last voiced uplink frame -> first playback bytes.
        // Includes the vendor's end-of-speech silence window, so it is an upper bound.
        this.emit({ t: 'ttfa', ms: Math.round(performance.now() - this.lastVoiced) })
      }
      if (this.play) this.play.node.port.postMessage(m.data, [m.data])
      return
    }
    let msg
    try { msg = JSON.parse(m.data) } catch (_) { return }
    if (msg.t === 'interrupted' && this.play) this.play.node.port.postMessage({ flush: true })
    // S1: the backend ended the session (idle, cap, model request, provider closed): release the mic now.
    if (msg.t === 'closed') { this.stopMic(); this.flushPlayback() }
    this.emit(msg)
  }

  // -- audio ---------------------------------------------------------------
  async ensurePlayback() {
    if (this.play) return
    const ctx = new AudioContext({ sampleRate: 24000 })
    if (ctx.state === 'suspended') await ctx.resume().catch(() => {}) // N5: user activation may have lapsed
    await ctx.audioWorklet.addModule(PLAYBACK_URL)
    const node = new AudioWorkletNode(ctx, 'vm-playback', { outputChannelCount: [1] })
    node.port.onmessage = (e) => {
      if (e.data && e.data.idle) this.sendJson({ t: 'playback', idle: true })
      else if (e.data && e.data.level) this.emit({ t: 'level', out: e.data.level })
    }
    node.connect(ctx.destination)
    this.play = { ctx, node }
    // Chosen output device (Settings). 'fallback' = the device is gone or refused: the system default plays.
    this.sink = await applySink(ctx, this.outputDeviceId)
    if (this.sink === 'fallback' || this.sink === 'unsupported') this.emit({ t: 'sink', result: this.sink })
  }

  async startMic({ deviceId = '', echoCancellation = true, noiseSuppression = true, autoGainControl = true } = {}) {
    if (this.mic) return this.mic.settings
    const audio = { channelCount: 1, echoCancellation, noiseSuppression, autoGainControl }
    if (deviceId) audio.deviceId = { exact: deviceId }
    const stream = await navigator.mediaDevices.getUserMedia({ audio })
    const track = stream.getAudioTracks()[0]
    const settings = track ? track.getSettings() : {}
    const ctx = new AudioContext({ sampleRate: 16000 })
    if (ctx.state === 'suspended') await ctx.resume().catch(() => {}) // N5
    await ctx.audioWorklet.addModule(CAPTURE_URL)
    const src = ctx.createMediaStreamSource(stream)
    const node = new AudioWorkletNode(ctx, 'vm-capture', { numberOfOutputs: 0 })
    node.port.onmessage = (e) => this.onCaptured(e.data)
    src.connect(node)
    this.mic = { stream, ctx, node, settings }
    this.emit({ t: 'mic', echoCancellation: settings.echoCancellation, noiseSuppression: settings.noiseSuppression,
      autoGainControl: settings.autoGainControl, sampleRate: ctx.sampleRate })
    return settings
  }

  onCaptured(buf) {
    const ws = this.ws
    if (!ws || ws.readyState !== 1 || ws.bufferedAmount > MAX_BUFFERED) return
    if (performance.now() < this.mutedUntil) return // a sound cue is playing: it must never reach the provider as speech
    const pcm = new Int16Array(buf)
    let sum = 0
    for (let i = 0; i < pcm.length; i++) sum += pcm[i] * pcm[i]
    if (Math.sqrt(sum / pcm.length) > VOICED_RMS) { this.lastVoiced = performance.now(); this.awaitingFirst = true }
    this.bytesUp += buf.byteLength
    ws.send(buf)
  }

  // Drop uplink frames for `ms` (cue length + a tail for the room), so a cue is never heard as the owner speaking.
  muteUplink(ms) { this.mutedUntil = performance.now() + ms }

  stopMic() {
    if (!this.mic) return
    this.mic.stream.getTracks().forEach((t) => t.stop())
    this.mic.node.disconnect()
    this.mic.ctx.close()
    this.mic = null
  }

  flushPlayback() {
    if (this.play) this.play.node.port.postMessage({ flush: true })
  }

  teardownAudio() {
    this.stopMic()
    if (this.play) { this.play.ctx.close(); this.play = null }
  }

  // -- session ---------------------------------------------------------------
  async start({ provider, sessionKey, halfDuplex, audio }) {
    this.outputDeviceId = (audio && audio.outputDeviceId) || ''
    await this.connect()
    await this.startMic(audio)
    this.sendJson({ t: 'start', provider, sessionKey: sessionKey || '', halfDuplex: !!halfDuplex })
  }

  stop() {
    this.sendJson({ t: 'stop' })
    this.stopMic()
    this.flushPlayback()
  }

  confirm(pending, event) {
    // Only a real user click releases a send; a script-dispatched event is ignored.
    if (!event || event.isTrusted !== true) return false
    this.sendJson({ t: 'confirm', pendingId: pending.pendingId, nonce: pending.nonce })
    return true
  }

  reject(pending) { this.sendJson({ t: 'reject', pendingId: pending.pendingId }) }
  ptt(down) { this.sendJson({ t: 'ptt', down }) }
  tone() { this.sendJson({ t: 'tone' }) }

  close() {
    this.teardownAudio()
    if (this.ws) { this.ws.close(); this.ws = null }
  }
}

export const apiBase = BASE
