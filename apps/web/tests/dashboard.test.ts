import assert from 'node:assert/strict'
import test from 'node:test'
import { Failure, keyed, request, setSession } from '../src/api.ts'
import { blank, check, connect, layout, remove, rename, review, registration } from '../src/graph.ts'
import { append, terminal, retryDelay } from '../src/events.ts'
import type { Agent, Entry, Role, Session } from '../src/types.ts'

const session: Session = {
  csrf_token: 'per-session',
  user: { id: 'example', email: 'owner@example.org', role: 'owner' },
  expires_at: new Date().toISOString(),
}
test('only signed-in writes send CSRF and preserve revision and idempotency headers', async (t) => {
  t.after(() => setSession(null))
  const calls: RequestInit[] = []
  t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    assert.ok(url.startsWith('/api/v1/'))
    calls.push(init)
    return new Response(null, { status: 204 })
  })
  await request('/auth/login', 'POST', {})
  setSession(session)
  await request('/auth/me')
  await request('/workflows/w/start', 'POST', undefined, keyed('launch', 3))
  assert.ok(calls.every((o) => o.credentials === 'same-origin'))
  const headers = calls.map((c) => new Headers(c.headers))
  assert.deepEqual(
    headers.map((h) => h.get('X-CSRF-Token')),
    [null, null, session.csrf_token],
  )
  assert.equal(headers[2].get('If-Match'), '"3"')
  assert.equal(headers[2].get('Idempotency-Key'), 'launch')
})

test('revocation expires the current session once and stale failures cannot log out a new user', async (t) => {
  const events = new EventTarget()
  let count = 0
  events.addEventListener('session-expired', () => count++)
  Object.defineProperty(globalThis, 'window', { configurable: true, value: events })
  t.after(() => {
    setSession(null)
    Reflect.deleteProperty(globalThis, 'window')
  })
  t.mock.method(globalThis, 'fetch', async () =>
    Response.json(
      { error: { code: 'UNAUTHENTICATED', message: 'Authentication required.' } },
      { status: 401 },
    ),
  )
  setSession(session)
  const old = request('/auth/me')
  setSession({ ...session, csrf_token: 'fresh' })
  await assert.rejects(old, Failure)
  assert.equal(count, 0)
  await Promise.all([1, 2].map(() => assert.rejects(request('/overview'), /Authentication required/)))
  assert.equal(count, 1)
})

function agent(role: Role): Agent {
  return {
    ...registration(role),
    id: role,
    current: true,
    enabled: true,
    config: { available: true, scope: 'fixture' },
  }
}
const graph = review({
  planner: agent('planner'),
  analysis: agent('analysis'),
  verifier: agent('verifier'),
  synthesis: agent('synthesis'),
})
test('template fan-out and join survive rename, disconnect and reconnect', () => {
  check({ ...blank(), graph })
  const { positions, blocked } = layout(
    graph.nodes.map((n) => n.key),
    graph.edges,
  )
  assert.deepEqual(blocked, [])
  assert.equal(positions.architecture.x, positions.dependencies.x)
  assert.ok(positions.verify.x > positions.performance.x)
  const renamed = rename(graph, 'verify', 'audit')
  assert.equal(renamed.edges.filter((e) => e.child === 'audit').length, 3)
  const cut = remove(renamed, 'audit')
  assert.equal(cut.edges.length, 3)
  assert.throws(() => check({ ...blank(), graph: cut }), /verifier/)
  const connected = connect(renamed, 'plan', 'report')
  assert.equal(connected.edges.length, 8)
  assert.equal(graph.edges.length, 7)
})
test('editor rejects duplicate dependencies, self-links, cycles and ambiguous task names', () => {
  assert.throws(() => connect(graph, 'plan', 'absent'), /exist/)
  assert.throws(() => connect(graph, 'report', 'plan'), /cycle/)
  assert.throws(() => connect(graph, 'verify', 'verify'), /itself/)
  assert.throws(() => connect(graph, 'plan', 'performance'), /exists/)
  assert.throws(() => rename(graph, 'verify', 'plan'), /unique/)
  assert.throws(() => check(blank()), /at least one task/)
})

const event = (seq: number): Entry => ({
  seq,
  kind: 'task.ready',
  data: {},
  created_at: '2026-01-01T00:00:00Z',
})
test('overlapping replay pages cannot duplicate events, skip gaps or advance an incomplete cursor', () => {
  const first = append([], { items: [event(1)], high_watermark: 2, next_after: 1 })
  const page = { items: [event(1), event(2)], high_watermark: 2, next_after: null }
  const full = append(first, page)
  assert.deepEqual(
    full.map((e) => e.seq),
    [1, 2],
  )
  assert.equal(append(full, page), full)
  assert.throws(() => append([], { ...page, items: [event(2)] }), /interrupted/)
  assert.throws(() => append(first, { ...page, items: [] }), /incomplete/)
  assert.equal(first.length, 1)
})
test('retry waiting and cancellation in progress stay live with bounded reconnect delays', () => {
  for (const s of ['QUEUED', 'RUNNING', 'RETRY_WAIT', 'CANCELLING']) assert.ok(!terminal(s))
  for (const s of ['COMPLETED', 'FAILED', 'CANCELLED']) assert.ok(terminal(s))
  assert.deepEqual([0, 1, 3, 1000].map(retryDelay), [1000, 2000, 8000, 30000])
})
