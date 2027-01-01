import { hosted } from './hosted'
import { useState, useEffect } from 'react'
import { base, expire, request, Failure } from './api'
import { append, retryDelay } from './events'
import type { Entry, EventBatch } from './types'

export function useLive(path: string, refresh: () => void) {
  const [events, set] = useState<Entry[]>([]),
    [state, status] = useState('Connecting')
  useEffect(() => {
    let closed = false,
      history: Entry[] = [],
      failures = 0,
      lastRefresh = 0
    let socket: WebSocket | undefined,
      watchdog: number,
      reconnect: number,
      poll: number,
      update: number,
      polling = false
    const until = Date.now() + 80000
    const cursor = () => history.at(-1)?.seq || 0
    function apply(page: EventBatch) {
      if (closed) return
      const merged = append(history, page)
      if (merged === history) return
      history = merged
      set(history)
      clearTimeout(update)
      const end = ['workflow.completed', 'workflow.failed', 'workflow.cancelled'].includes(
        history.at(-1)!.kind,
      )
      // Coalesce bursts without starving the projection during long runs.
      const delay = end ? 0 : Math.max(0, lastRefresh + 2200 - Date.now())
      update = window.setTimeout(() => {
        lastRefresh = Date.now()
        refresh()
      }, delay)
      if (end) {
        closed = true
        clearTimeout(poll)
        clearTimeout(reconnect)
        clearTimeout(watchdog)
        socket?.close()
        status('Recorded')
      }
    }
    async function catchUp() {
      if (closed || polling || socket?.readyState === WebSocket.OPEN) return
      polling = true
      if (hosted && Date.now() >= until) {
        status('Polling paused')
        return
      }
      let delay = hosted ? 2000 : 5000
      try {
        let page: EventBatch
        do {
          page = await request<EventBatch>(path + '/events?limit=100&after=' + cursor())
          if (closed || socket?.readyState === WebSocket.OPEN) return
          apply(page)
        } while (!closed && page.next_after !== null)
        if (!closed) status('Polling')
      } catch (e) {
        if (closed) return
        if (e instanceof Failure && e.status === 404) {
          closed = true
          clearTimeout(reconnect)
          socket?.close()
          status('Unavailable')
          refresh()
          return
        }
        status('Disconnected')
        if (hosted) {
          closed = true
          return
        }
        if (e instanceof Failure && e.status === 429) delay = 60000
      } finally {
        polling = false
        if (!closed && socket?.readyState !== WebSocket.OPEN) poll = window.setTimeout(catchUp, delay)
      }
    }
    function retry() {
      if (closed) return
      status('Reconnecting')
      clearTimeout(poll)
      void catchUp()
      reconnect = window.setTimeout(connect, retryDelay(failures++))
    }
    function connect() {
      if (closed) return
      try {
        const url = new URL(base + path + '/stream?after=' + cursor(), location.href)
        url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
        const ws = new WebSocket(url)
        socket = ws
        const guard = () => {
          clearTimeout(watchdog)
          watchdog = window.setTimeout(() => ws.close(), 8000)
        }
        guard()
        ws.onmessage = (e) => {
          if (closed) return
          try {
            guard()
            clearTimeout(poll)
            status('Live')
            apply(JSON.parse(e.data))
            failures = 0
          } catch {
            ws.close()
          }
        }
        ws.onclose = (e) => {
          clearTimeout(watchdog)
          if (closed) return
          if (e.code === 4401) {
            expire()
            return
          }
          if (e.code === 4404) {
            status('Unavailable')
            refresh()
            return
          }
          retry()
        }
      } catch {
        retry()
      }
    }
    if (hosted) void catchUp()
    else connect()
    return () => {
      closed = true
      clearTimeout(reconnect)
      clearTimeout(watchdog)
      clearTimeout(poll)
      clearTimeout(update)
      socket?.close()
    }
  }, [path, refresh])
  return { events, state }
}
