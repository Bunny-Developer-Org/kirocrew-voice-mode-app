// Serves the harness and the REAL ui/dist files through Playwright request routing (no HTTP server, no port).
// URL layout mirrors the host: /apps/voice-mode/ui/dist/<file> for the app, /harness/<file> for the fake host.
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = path.dirname(fileURLToPath(import.meta.url))
const require = createRequire(import.meta.url)
export const UI_DIST = path.resolve(here, '..', '..', 'ui', 'dist')
export const ORIGIN = 'http://harness.test'
const TYPES = { '.mjs': 'text/javascript', '.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html' }
// The exports map hides umd/, so find the package directory through package.json and read the file from there.
const pkgDir = (name) => path.dirname(require.resolve(name + '/package.json'))
const REACT = { 'react.umd.js': () => path.join(pkgDir('react'), 'umd', 'react.development.js'), 'react-dom.umd.js': () => path.join(pkgDir('react-dom'), 'umd', 'react-dom.development.js') }

function resolveFile(pathname) {
  const app = '/apps/voice-mode/ui/dist/'
  if (pathname.startsWith(app)) return path.join(UI_DIST, path.basename(pathname))
  if (pathname === '/') return path.join(here, 'harness', 'index.html')
  if (pathname.startsWith('/harness/')) {
    const name = path.basename(pathname)
    return REACT[name] ? REACT[name]() : path.join(here, 'harness', name)
  }
  return null
}

export async function installHarness(context) {
  // Anything outside the harness origin (a stray external request) fails loudly instead of hitting the network.
  await context.route((url) => url.origin !== ORIGIN, (route) => route.abort('blockedbyclient'))
  await context.route(ORIGIN + '/**', async (route) => {
    const file = resolveFile(new URL(route.request().url()).pathname)
    if (!file || !fs.existsSync(file)) return route.fulfill({ status: 404, body: 'not found' })
    return route.fulfill({ body: fs.readFileSync(file), contentType: TYPES[path.extname(file)] || 'application/octet-stream' })
  })
}
