// Functions that run INSIDE the page (via page.evaluate), so each one is self-contained: no imports, no closures.

// Contrast of the text of one element against what is behind it, in the element's current state (hover, focus, ...).
// Any CSS colour (including color-mix and oklab results) is resolved to sRGB by painting it on a canvas pixel.
export function measureContrast(sel) {
  const el = document.querySelector(sel)
  if (!el) return null
  const cv = document.createElement('canvas'); cv.width = cv.height = 1
  const cx = cv.getContext('2d', { willReadFrequently: true })
  const rgba = (css) => { cx.clearRect(0, 0, 1, 1); cx.fillStyle = '#000'; cx.fillStyle = css; cx.fillRect(0, 0, 1, 1); const d = cx.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255] }
  // Paint over a pixel instead of un-premultiplying: exact enough (1/255) and handles alpha anywhere.
  const over = (top, under) => { const a = top[3]; return [0, 1, 2].map((i) => top[i] * a + under[i] * (1 - a)).concat(1) }
  const mix = (a, b, t) => [0, 1, 2].map((i) => a[i] * t + b[i] * (1 - t)).concat(1)
  const stack = (n) => { // opaque colour behind (and including) the background of n
    const layers = []
    for (let x = n; x; x = x.parentElement) { const c = rgba(getComputedStyle(x).backgroundColor); if (c[3] > 0) { layers.push(c); if (c[3] === 1) break } }
    return layers.reduceRight((acc, l) => over(l, acc), [255, 255, 255, 1])
  }
  const lum = (c) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4 }; return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]) }
  const cs = getComputedStyle(el)
  const under = el.parentElement ? stack(el.parentElement) : [255, 255, 255, 1]
  let bg = over(rgba(cs.backgroundColor), under)
  let fg = over(rgba(cs.color), bg)
  const o = parseFloat(cs.opacity)
  if (o < 1) { bg = mix(bg, under, o); fg = mix(fg, under, o) }
  const hi = Math.max(lum(fg), lum(bg)), lo = Math.min(lum(fg), lum(bg))
  const hex = (c) => '#' + c.slice(0, 3).map((v) => Math.round(v).toString(16).padStart(2, '0')).join('')
  return { ratio: (hi + 0.05) / (lo + 0.05), fg: hex(fg), bg: hex(bg), opacity: o }
}

// Resolved background colour of an element as #rrggbb (for "stays the accent background" checks).
export function resolveColor({ sel, prop }) {
  const el = document.querySelector(sel)
  const cv = document.createElement('canvas'); cv.width = cv.height = 1
  const cx = cv.getContext('2d', { willReadFrequently: true })
  const conv = (css) => { cx.clearRect(0, 0, 1, 1); cx.fillStyle = css; cx.fillRect(0, 0, 1, 1); const d = cx.getImageData(0, 0, 1, 1).data; return '#' + [d[0], d[1], d[2]].map((v) => v.toString(16).padStart(2, '0')).join('') }
  return conv(prop === 'token:accent' ? getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()
    : prop === 'token:accent-fg' ? getComputedStyle(document.documentElement).getPropertyValue('--accent-fg').trim()
      : getComputedStyle(el)[prop])
}

// Tags every visible control and text pill with data-ut="<n>" and describes it.
export function tagTargets() {
  const visible = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' }
  const out = []
  document.querySelectorAll('[data-ut]').forEach((e) => e.removeAttribute('data-ut'))
  const nodes = [...document.querySelectorAll('button, a[href], [role=tab], .vm-badge, .vm-msg, .vm-saved')].filter(visible)
  nodes.forEach((e, i) => {
    e.setAttribute('data-ut', String(i))
    const kind = e.matches('.vm-badge, .vm-msg, .vm-saved') ? 'pill' : e.matches('[role=switch]') ? 'switch' : 'control'
    out.push({ i, kind, disabled: !!e.disabled, desc: `${e.tagName.toLowerCase()}${e.id ? '' : ''}.${[...e.classList].join('.')} "${(e.getAttribute('aria-label') || e.textContent || '').trim().slice(0, 40)}"` })
  })
  return out
}

// Elements that stick out of the viewport sideways, ignoring anything inside a deliberately scrollable box.
export function overflowReport() {
  const de = document.documentElement
  const w = de.clientWidth
  const bad = []
  const scrollBox = (e) => { for (let x = e; x && x !== document.body && x !== de; x = x.parentElement) { const s = getComputedStyle(x); if (/(auto|scroll|hidden)/.test(s.overflowX) && x.parentElement && x.parentElement !== document.body && !x.matches('#root > div')) return true } return false }
  document.querySelectorAll('body *').forEach((e) => {
    const r = e.getBoundingClientRect(); const s = getComputedStyle(e)
    if (r.width === 0 || s.display === 'none' || s.position === 'fixed') return
    if (r.right > w + 0.5 || r.left < -0.5) { if (!scrollBox(e.parentElement)) bad.push(`${e.tagName.toLowerCase()}.${[...e.classList].join('.')} left=${Math.round(r.left)} right=${Math.round(r.right)}`) }
  })
  const page = document.querySelector('#root > div')
  return { docScroll: de.scrollWidth, docClient: w, pageScroll: page ? page.scrollWidth : 0, pageClient: page ? page.clientWidth : 0, bad: bad.slice(0, 8) }
}

// Scrollable boxes (content wider or taller than the box) and whether the keyboard can reach them.
export function scrollableRegions() {
  const out = []
  document.querySelectorAll('body *').forEach((e) => {
    const s = getComputedStyle(e)
    const sx = /(auto|scroll)/.test(s.overflowX) && e.scrollWidth > e.clientWidth + 1
    const sy = /(auto|scroll)/.test(s.overflowY) && e.scrollHeight > e.clientHeight + 1
    if (!(sx || sy) || e === document.body || e === document.documentElement) return
    const focusable = e.tabIndex >= 0 || !!e.querySelector('a[href],button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),[tabindex]:not([tabindex="-1"])')
    out.push({ desc: `${e.tagName.toLowerCase()}.${[...e.classList].join('.')}`, focusable, tabindex: e.getAttribute('tabindex'), label: e.getAttribute('aria-label') || e.getAttribute('aria-labelledby') || '' })
  })
  return out
}

// What a keyboard user sees on the focused element: an outline (or box-shadow ring) and its contrast against the page.
export function focusIndicator() {
  const el = document.activeElement
  if (!el || el === document.body) return null
  const cs = getComputedStyle(el)
  const cv = document.createElement('canvas'); cv.width = cv.height = 1
  const cx = cv.getContext('2d', { willReadFrequently: true })
  const rgba = (css) => { cx.clearRect(0, 0, 1, 1); cx.fillStyle = '#000'; cx.fillStyle = css; cx.fillRect(0, 0, 1, 1); const d = cx.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255] }
  const over = (top, under) => [0, 1, 2].map((i) => top[i] * top[3] + under[i] * (1 - top[3])).concat(1)
  const lum = (c) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4 }; return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]) }
  const behind = (() => { const layers = []; for (let x = el.parentElement; x; x = x.parentElement) { const c = rgba(getComputedStyle(x).backgroundColor); if (c[3] > 0) { layers.push(c); if (c[3] === 1) break } } return layers.reduceRight((a, l) => over(l, a), [255, 255, 255, 1]) })()
  const ow = parseFloat(cs.outlineWidth) || 0
  const hasOutline = cs.outlineStyle !== 'none' && ow > 0
  const hasShadow = cs.boxShadow !== 'none'
  let ratio = null
  if (hasOutline) { const oc = over(rgba(cs.outlineColor === 'invertedColor' ? cs.color : cs.outlineColor), behind); const hi = Math.max(lum(oc), lum(behind)), lo = Math.min(lum(oc), lum(behind)); ratio = (hi + 0.05) / (lo + 0.05) }
  return { desc: `${el.tagName.toLowerCase()}.${[...el.classList].join('.')} ${(el.getAttribute('aria-label') || el.id || el.textContent || '').trim().slice(0, 30)}`, hasOutline, hasShadow, ratio, id: el.getAttribute('data-fid') || (() => { window.__fid = (window.__fid || 0) + 1; el.setAttribute('data-fid', String(window.__fid)); return String(window.__fid) })() }
}

// Everything the keyboard should be able to reach: visible, enabled, tabbable controls.
export function expectedTabStops() {
  const visible = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' }
  return [...document.querySelectorAll('a[href],button:not(:disabled),input:not(:disabled):not([type=hidden]),select:not(:disabled),textarea:not(:disabled),[tabindex]')]
    .filter((e) => e.tabIndex >= 0 && visible(e))
    .map((e) => `${e.tagName.toLowerCase()}.${[...e.classList].join('.')} ${(e.getAttribute('aria-label') || e.id || e.textContent || '').trim().slice(0, 30)}`)
}
