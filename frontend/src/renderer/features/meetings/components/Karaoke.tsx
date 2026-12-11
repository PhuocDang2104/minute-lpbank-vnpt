import { useMemo, useSyncExternalStore } from 'react'
import type { Segment, TimedWord } from '../../../lib/api/youtubeStudy'

export function playbackClock() {
  let time = -1
  const listeners = new Set<() => void>()
  return {
    read: () => time,
    update: (value: number) => { if (time !== value) { time = value; listeners.forEach(fn => fn()) } },
    subscribe: (fn: () => void) => { listeners.add(fn); return () => { listeners.delete(fn) } },
  }
}

function firstWord(words: TimedWord[], start: number) {
  let low = 0, high = words.length
  while (low < high) {
    const mid = (low + high) >>> 1
    if (words[mid][1] < start - 0.045) low = mid + 1
    else high = mid
  }
  return low
}

function schedule(cue: Segment, line: string, words: TimedWord[]) {
  const tokens = line.trim().split(/\s+/u)
  if (line === cue.text && words.length) {
    const index = firstWord(words, cue.start)
    const source = words.slice(index,index+tokens.length)
    if (source.length === tokens.length && source[source.length-1][1] < cue.end &&
        source.every((w,i) => w[0].toLowerCase() === tokens[i].toLowerCase()))
      return { tokens, starts: source.map(w => w[1]), exact: true }
  }
  const weights = tokens.map(w => Math.max(2,Array.from(w).length))
  const total = weights.reduce((a,b) => a+b,0)
  let pos = cue.start
  const starts = weights.map(weight => { const value = pos; pos += (cue.end-cue.start)*weight/total; return value })
  return { tokens, starts, exact: false }
}

export function Karaoke({ cue,line,words,clock,estimatedLabel,sourceLabel,showTiming }: {cue: Segment;line:string;words:TimedWord[];
  clock: ReturnType<typeof playbackClock>;estimatedLabel:string;sourceLabel:string;showTiming?:boolean}) {
  const time = useSyncExternalStore(clock.subscribe,clock.read)
  const timings = useMemo(() => schedule(cue,line,words),[cue,line,words])
  const current = Math.min(timings.tokens.length-1, timings.starts.filter(t => t <= time).length-1)
  return <span className="study-karaoke" title={timings.exact ? sourceLabel : estimatedLabel} data-timing={timings.exact ? 'source' : 'estimated'}>
    {timings.tokens.map((w,i) => <span key={i} className={i===current?'karaoke-active':i<current?'karaoke-done':undefined}>{w}{i+1<timings.tokens.length?' ':''}</span>)}
    {showTiming && <small className="karaoke-timing">{timings.exact ? sourceLabel : estimatedLabel}</small>}
  </span>
}
