// Resolve hook: bare host modules -> stubs; with VM_STALE_STORE=1, session-control's ./voice-store.mjs -> stale copy.
const here = new URL('./', import.meta.url).href
const MAP = { react: 'react.mjs', '@tanstack/react-query': 'react-query.mjs', '@kirocrew/app-sdk': 'app-sdk.mjs' }
export async function resolve(spec, ctx, next) {
  if (MAP[spec]) return { url: here + MAP[spec], shortCircuit: true }
  if (process.env.VM_STALE_STORE === '1' && spec.startsWith('./voice-store.mjs') && ctx.parentURL && ctx.parentURL.endsWith('/session-control.mjs')) {
    return { url: here + 'stale-store.mjs', shortCircuit: true }
  }
  return next(spec, ctx)
}
