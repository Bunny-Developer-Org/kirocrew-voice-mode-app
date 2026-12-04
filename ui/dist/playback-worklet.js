// Playback worklet: ring buffer of Int16 LE PCM at the context rate (24 kHz).
// Messages in:  ArrayBuffer (PCM16 chunk) | {flush: true}
// Messages out: {idle: true} when the buffer drains after having had audio,
//               {level: n} roughly every 100 ms while audible.
class PlaybackProcessor extends AudioWorkletProcessor {
  constructor() {
    super()
    this.cap = 24000 * 10 // 10 s ring, as planned
    this.buf = new Float32Array(this.cap)
    this.r = 0
    this.w = 0
    this.n = 0
    this.hadAudio = false
    this.tick = 0
    this.port.onmessage = (e) => {
      const d = e.data
      if (d && d.flush) {
        this.r = this.w = this.n = 0 // empties within one render quantum
        if (this.hadAudio) this.port.postMessage({ idle: true })
        this.hadAudio = false
        return
      }
      if (d instanceof ArrayBuffer) {
        const pcm = new Int16Array(d)
        for (let i = 0; i < pcm.length; i++) {
          if (this.n === this.cap) { this.r = (this.r + 1) % this.cap; this.n-- } // drop oldest
          this.buf[this.w] = pcm[i] / 0x8000
          this.w = (this.w + 1) % this.cap
          this.n++
        }
        this.hadAudio = true
      }
    }
  }

  process(_in, outputs) {
    const out = outputs[0][0]
    let peak = 0
    for (let i = 0; i < out.length; i++) {
      if (this.n > 0) {
        out[i] = this.buf[this.r]
        this.r = (this.r + 1) % this.cap
        this.n--
        peak = Math.max(peak, Math.abs(out[i]))
      } else out[i] = 0
    }
    if (this.n === 0 && this.hadAudio) {
      this.hadAudio = false
      this.port.postMessage({ idle: true })
    }
    if (peak > 0 && ++this.tick % 13 === 0) this.port.postMessage({ level: peak })
    return true
  }
}
registerProcessor('vm-playback', PlaybackProcessor)
