// Audio output devices: list (navigator.mediaDevices.enumerateDevices, kind 'audiooutput'), reveal labels with a
// one-time mic grant, and route playback with AudioContext.setSinkId where the browser has it. Never throws.
// Chromium has AudioContext.setSinkId since 110; the desktop app bundles Electron 44 / Chrome 152 (binary strings),
// but whether its dashboard webview allows speaker selection is checked at run time, not assumed.

export const DEFAULT_ID = ''

export async function listOutputs(md = globalThis.navigator && globalThis.navigator.mediaDevices) {
  if (!md || typeof md.enumerateDevices !== 'function') return { supported: false, devices: [], labelled: false }
  try {
    const all = await md.enumerateDevices()
    const outs = all.filter((d) => d.kind === 'audiooutput' && d.deviceId && d.deviceId !== 'default')
    return {
      supported: true,
      labelled: outs.some((d) => !!d.label),
      devices: outs.map((d, i) => ({ id: d.deviceId, label: d.label || `Output device ${i + 1}` })),
    }
  } catch (_) { return { supported: false, devices: [], labelled: false } }
}

// Labels need a media permission: ask once for the mic, stop the tracks at once, then list again.
export async function revealLabels(md = globalThis.navigator && globalThis.navigator.mediaDevices) {
  if (!md || typeof md.getUserMedia !== 'function') return listOutputs(md)
  try {
    const s = await md.getUserMedia({ audio: true })
    s.getTracks().forEach((t) => t.stop())
  } catch (_) { /* denied: names stay generic */ }
  return listOutputs(md)
}

export const sinkSupported = (ctx) => !!ctx && typeof ctx.setSinkId === 'function'

// Route an AudioContext to `id`; '' means system default. Returns 'default' | 'applied' | 'unsupported' |
// 'fallback' (the device is gone or refused: playback stays on the system default).
export async function applySink(ctx, id) {
  if (!id) return 'default'
  if (!sinkSupported(ctx)) return 'unsupported'
  try {
    await ctx.setSinkId(id)
    return 'applied'
  } catch (_) {
    try { await ctx.setSinkId('') } catch (__) { /* already on default */ }
    return 'fallback'
  }
}

export function isPresent(id, devices) {
  return !id || (devices || []).some((d) => d.id === id)
}
