// Capture worklet: Float32 mic samples -> Int16 LE, 100 ms frames, posted as ArrayBuffer.
// The AudioContext is created with sampleRate 16000, so Chromium resamples before this runs.
// Loaded from /apps/voice-mode/ui/dist/ (the dashboard CSP has no blob: script-src).
class CaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super()
    this.frame = new Int16Array(1600) // 100 ms at 16 kHz
    this.fill = 0
  }

  process(inputs) {
    const ch = inputs[0] && inputs[0][0]
    if (!ch) return true
    for (let i = 0; i < ch.length; i++) {
      const s = Math.max(-1, Math.min(1, ch[i]))
      this.frame[this.fill++] = s < 0 ? s * 0x8000 : s * 0x7fff
      if (this.fill === this.frame.length) {
        const out = this.frame.buffer.slice(0)
        this.port.postMessage(out, [out])
        this.fill = 0
      }
    }
    return true
  }
}
registerProcessor('vm-capture', CaptureProcessor)
