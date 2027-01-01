import type { Session, Page } from './types.ts'
let session: Session | null = null
export function setSession(next: Session | null) {
  session = next
}
export const base = '/api/v1'
export class Failure extends Error {
  status: number
  code: string
  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}
export function describe(error: unknown) {
  return error instanceof Error ? error.message : 'Request failed. Try again.'
}
export function expire() {
  setSession(null)
  window.dispatchEvent(new Event('session-expired'))
}
export async function request<T>(
  path: string,
  method = 'GET',
  body?: unknown,
  headers: Record<string, string> = {},
): Promise<T> {
  const caller = session
  const options = new Headers(headers)
  if (method !== 'GET' && caller) options.set('X-CSRF-Token', caller.csrf_token)
  if (body !== undefined) options.set('Content-Type', 'application/json')
  let response: Response
  try {
    response = await fetch(base + path, {
      method,
      credentials: 'same-origin',
      headers: options,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(path.endsWith('/execute') ? 90000 : 12000),
    })
  } catch {
    throw new Failure(0, 'UNREACHABLE', 'Cannot reach the API. Check the connection and try again.')
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    const err = data?.error
    if (caller && caller === session && (response.status === 401 || err?.code === 'CSRF_FAILED'))
      expire()
    const message = err?.fields?.length
      ? err.fields
          .map((f: { path: string; reason: string }) => f.path + ' · ' + f.reason.replaceAll('_', ' '))
          .join(', ')
      : err?.message
    throw new Failure(
      response.status,
      err?.code || 'HTTP_ERROR',
      response.status === 429
        ? 'Request limit reached. Wait a minute and try again.'
        : message || 'Request failed (' + response.status + ').',
    )
  }
  return response.status === 204 ? (undefined as T) : response.json()
}
export function keyed(key: string, revision?: number): Record<string, string> {
  return {
    'Idempotency-Key': key,
    ...(revision === undefined ? {} : { 'If-Match': '"' + revision + '"' }),
  }
}
export async function allPages<T>(path: string) {
  const items: T[] = []
  let cursor: string | null = null
  do {
    const page: Page<T> = await request(
      path + '?limit=100' + (cursor ? '&cursor=' + encodeURIComponent(cursor) : ''),
    )
    items.push(...page.items)
    cursor = page.next_cursor
  } while (cursor)
  return items
}
