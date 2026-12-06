// Runs the REAL ui/dist/clientlog.mjs under node: payload shape, caps, queue-until-api, rate limit, never throws.
import assert from 'node:assert/strict'

const m = await import('../ui/dist/clientlog.mjs')
const b = await import('../ui/dist/build.mjs')

const err = new Error('x'.repeat(500) + '\u0007bell')
const p = m.buildPayload({ module: 'session-control', event: 'error', error: err, storeBuild: 'none', keys: Array.from({ length: 60 }, (_, i) => 'k' + i) })
assert.equal(p.build, b.BUILD)
assert.equal(p.page, b.PAGE_ID)
assert.equal(p.msg.length, m.MAX_MSG)
assert.ok(!/[\u0000-\u001f]/.test(p.msg), 'control characters removed')
assert.ok(p.stack.length <= m.MAX_FRAMES && p.stack.length > 0)
assert.equal(p.keys.length, m.MAX_KEYS)
assert.deepEqual(Object.keys(p).sort(), ['build', 'event', 'keys', 'module', 'msg', 'page', 'stack', 'storeBuild'])
assert.ok(JSON.stringify(p).length < 4096, 'fits the backend body cap')

// queued before an api exists, flushed on setApi
assert.equal(m.clientLog({ module: 't', event: 'load' }), false)
const posts = []
m.setApi({ post: async (url, body) => { posts.push([url, body]) } })
assert.equal(posts.length, 1)
assert.equal(posts[0][0], '/apps/voice-mode/api/clientlog')
assert.equal(posts[0][1].event, 'load')

// rate limit per minute
for (let i = 0; i < 50; i++) m.clientLog({ module: 't', event: 'spam' })
assert.equal(posts.length, m.MAX_PER_MINUTE, 'at most MAX_PER_MINUTE posts a minute')

// a throwing or rejecting api never surfaces
const m2 = await import('../ui/dist/clientlog.mjs?fresh=1')
m2.setApi({ post: () => { throw new Error('boom') } })
assert.doesNotThrow(() => m2.clientLog({ module: 't', event: 'x' }))
const m3 = await import('../ui/dist/clientlog.mjs?fresh=2')
m3.setApi({ post: () => Promise.reject(new Error('net')) })
assert.doesNotThrow(() => m3.clientLog({ module: 't', event: 'x' }))
await new Promise((r) => setTimeout(r, 10))
console.log('clientlog checks ok')
