// Start/end sound cues, generated with WebAudio in the page: no asset download, no external host, CSP-safe.
// Start = rising two-note chirp, end = falling two-note chirp. Total < 400 ms, peak gain 0.06 (quiet).
// The cue runs in its OWN short-lived AudioContext, so it never touches the capture or playback graphs.
import { applySink } from './audio-devices.mjs?v=0.1.2+dev.20261206.4'

export const CUE_PEAK_GAIN = 0.06
const NOTE_S = 0.14
const GAP_S = 0.02
export const CUE_NOTES = { start: [660, 880], end: [660, 440] }

export function cueDurationMs() { return Math.round((NOTE_S * 2 + GAP_S) * 1000) }

// Returns the cue length in ms (0 when WebAudio is unavailable). Never throws: a cue is decoration.
export function playCue(kind, Ctx = typeof AudioContext !== 'undefined' ? AudioContext : null, sinkId = '') {
  const notes = CUE_NOTES[kind]
  if (!notes || !Ctx) return 0
  try {
    const ctx = new Ctx()
    if (sinkId) applySink(ctx, sinkId) // same output device as the voice; a missing device stays on default
    if (ctx.state === 'suspended' && ctx.resume) ctx.resume().catch(() => {})
    const t0 = ctx.currentTime + 0.01
    notes.forEach((hz, i) => {
      const start = t0 + i * (NOTE_S + GAP_S)
      const osc = ctx.createOscillator()
      const gain = ctx.createGain()
      osc.type = 'sine'
      osc.frequency.setValueAtTime(hz, start)
      gain.gain.setValueAtTime(0.0001, start)
      gain.gain.linearRampToValueAtTime(CUE_PEAK_GAIN, start + 0.015) // soft attack: no click
      gain.gain.linearRampToValueAtTime(0.0001, start + NOTE_S)
      osc.connect(gain)
      gain.connect(ctx.destination)
      osc.start(start)
      osc.stop(start + NOTE_S + 0.01)
    })
    const ms = cueDurationMs()
    setTimeout(() => { try { ctx.close() } catch (_) { /* already closed */ } }, ms + 150)
    return ms
  } catch (_) { return 0 }
}
