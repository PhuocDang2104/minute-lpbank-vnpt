import { forwardRef, useEffect, useImperativeHandle, useRef } from 'react'

interface Player {
  destroy(): void
  seekTo(seconds: number, allowSeekAhead: boolean): void
  playVideo(): void
  getPlayerState(): number
  getCurrentTime(): number
}
interface Options {
  videoId: string
  playerVars: { playsinline: number; origin: string; rel: number }
  events: { onReady(): void; onError(): void }
}
interface PlayerApi { Player: new (node: HTMLElement, options: Options) => Player }
declare global {
  interface Window { YT?: PlayerApi; onYouTubeIframeAPIReady?: () => void }
}
let loading: Promise<PlayerApi> | undefined
function loadPlayer() {
  if (window.YT?.Player) return Promise.resolve(window.YT)
  if (!loading) {
    loading = new Promise<PlayerApi>((resolve, reject) => {
      const script = document.createElement('script')
      const previous = window.onYouTubeIframeAPIReady
      const fail = () => { clearTimeout(timer); script.remove(); loading = undefined; reject(new Error('player_unavailable')) }
      const timer = window.setTimeout(fail, 15000)
      window.onYouTubeIframeAPIReady = () => {
        previous?.()
        clearTimeout(timer)
        if (window.YT?.Player) resolve(window.YT)
        else fail()
      }
      script.src = 'https://www.youtube.com/iframe_api'
      script.onerror = fail
      document.head.appendChild(script)
    })
  }
  return loading
}

export interface LessonPlayback { seek(seconds: number): void }
interface Props { video: string; onError(): void; onTime(seconds: number): void }

export const YouTubePlayer = forwardRef<LessonPlayback, Props>(function YouTubePlayer({ video, onError, onTime }, ref) {
  const mount = useRef<HTMLDivElement>(null)
  const player = useRef<Player | null>(null)
  const ready = useRef(false)
  const pending = useRef<number | null>(null)
  useImperativeHandle(ref, () => ({
    seek(seconds) {
      if (ready.current && player.current) {
        player.current.seekTo(seconds, true)
        player.current.playVideo()
      } else pending.current = seconds
    },
  }), [])
  useEffect(() => {
    let active = true
    let timer: number | undefined
    const container = mount.current
    const node = document.createElement('div')
    container?.appendChild(node)
    void loadPlayer().then(api => {
      if (!active) return
      player.current = new api.Player(node, {
        videoId: video, playerVars: { playsinline: 1, origin: window.location.origin, rel: 0 },
        events: {
          onReady() {
            if (!active) return
            ready.current = true
            if (pending.current !== null) {
              player.current?.seekTo(pending.current, true)
              player.current?.playVideo()
              pending.current = null
            }
            timer = window.setInterval(() => {
              const activePlayer = player.current
              if (activePlayer && [0, 1, 2].includes(activePlayer.getPlayerState())) onTime(activePlayer.getCurrentTime())
            }, 160)
          },
          onError() { if (active) onError() },
        },
      })
    }).catch(() => { if (active) onError() })
    return () => {
      active = false
      clearInterval(timer)
      player.current?.destroy()
      player.current = null
      ready.current = false
      pending.current = null
      container?.replaceChildren()
    }
  }, [video, onError, onTime])
  return <div className="study-player-host" ref={mount}/>
})
