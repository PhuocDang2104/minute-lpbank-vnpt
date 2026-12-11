import { useEffect, useState } from 'react'
import { studyApi } from '../../../lib/api/youtubeStudy'

export function useStudyTranslation(id: string, target: string, index: number, count: number) {
  const [values, setValues] = useState<Record<string, string>>({})
  const [error, setError] = useState<unknown>(null)
  const [attempt, setAttempt] = useState(0)
  const start = Math.max(0, Math.floor(index / 6) * 6)
  const end = Math.min(start + 6, count)
  const next = index >= start + 3 && end < count ? end : -1
  const missing = end > start && !values[target + (end - 1)]
  const prefetch = next >= 0 && !values[target + Math.min(next + 5, count - 1)]
  useEffect(() => {
    let active = true
    setError(null)
    if (target === 'original') return
    async function load() {
      for (const offset of [missing ? start : -1, prefetch ? next : -1]) {
        if (offset < 0) continue
        const rows = await studyApi.translations(id, offset, target)
        if (!active) return
        setValues(old => ({ ...old, ...Object.fromEntries(rows.map(row => [target + row.index, row.translation])) }))
      }
    }
    load().catch(e => { if (active) setError(e) })
    return () => { active = false }
  }, [id, target, start, end, next, missing, prefetch, attempt])
  return { translated: (i: number) => values[target + i], error, retry: () => setAttempt(n => n + 1) }
}
