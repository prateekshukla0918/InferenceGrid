import { useEffect, useState, useCallback, useRef } from 'react'
import { hosted } from './hosted'
import { describe, Failure } from './api'

export function useData<T>(key: string | null, load: () => Promise<T>, interval = 0) {
  const [snap, set] = useState<{ key: string; value?: T; error?: string }>()
  const [revision, bump] = useState(0)
  const refresh = useCallback(() => bump((i) => i + 1), [])
  const fn = useRef(load)
  useEffect(() => {
    fn.current = load
  })
  useEffect(() => {
    if (!key) return
    let active = true,
      timer: number
    const tick = async () => {
      let delay = interval
      try {
        const value = await fn.current()
        if (active) set({ key, value })
      } catch (e) {
        if (active)
          set((old) => ({ key, value: old?.key === key ? old.value : undefined, error: describe(e) }))
        if (e instanceof Failure && e.status === 429) delay = 60000
      }
      if (!hosted && active && interval) timer = window.setTimeout(tick, delay)
    }
    void tick()
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [key, revision, interval])
  return {
    value: key === snap?.key ? snap?.value : undefined,
    error: key === snap?.key ? snap?.error : undefined,
    refresh,
  }
}
export function useNow(enabled: boolean) {
  const [, set] = useState(Date.now)
  useEffect(() => {
    if (enabled) {
      const timer = setInterval(() => set(Date.now()), 1000)
      return () => clearInterval(timer)
    }
  }, [enabled])
  return Date.now()
}
