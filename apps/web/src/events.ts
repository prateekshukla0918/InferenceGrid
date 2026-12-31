import type { EventBatch, Entry } from './types.ts'

export const terminal = (s: string) => ['COMPLETED', 'FAILED', 'CANCELLED'].includes(s)
export const retryDelay = (n: number) => Math.min(30000, 1000 * 2 ** Math.min(n, 5))
export function append(history: Entry[], page: EventBatch) {
  let last = history.at(-1)?.seq || 0
  const fresh: Entry[] = []
  for (const event of page.items) {
    if (event.seq <= last) continue
    if (event.seq !== last + 1 || event.seq > page.high_watermark)
      throw new Error('Event sequence interrupted')
    last = event.seq
    fresh.push(event)
  }
  if (page.next_after === null && last < page.high_watermark)
    throw new Error('Event history incomplete')
  return fresh.length ? [...history, ...fresh] : history
}
