import { useCallback, useEffect, useRef, useState } from 'react'

interface CropSupport {
  CropTarget?: { fromElement(element: Element): Promise<unknown> }
}
type Croppable = MediaStreamTrack & { cropTo?(target: unknown): Promise<void> }

export function usePlayerFrame() {
  const screen = useRef<HTMLDivElement>(null)
  const capture = useRef<HTMLVideoElement | null>(null)
  const [sharing, setSharing] = useState(false)
  const [error, setError] = useState(false)
  const [starting, setStarting] = useState(false)
  const mounted = useRef(true)
  const stop = useCallback(() => {
    const stream = capture.current?.srcObject as MediaStream | null
    stream?.getTracks().forEach(track => track.stop())
    capture.current = null
    if (mounted.current) setSharing(false)
  }, [])
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false; stop() }
  }, [stop])
  const crop = (window as Window & CropSupport).CropTarget
  async function start() {
    if (!crop || !screen.current || starting) return
    setStarting(true)
    setError(false)
    let stream: MediaStream | undefined
    try {
      const options = { video: { displaySurface: 'browser' }, audio: false, preferCurrentTab: true, selfBrowserSurface: 'include' }
      stream = await navigator.mediaDevices.getDisplayMedia(options)
      const track = stream.getVideoTracks()[0] as Croppable
      if (!track.cropTo || !mounted.current || !screen.current) throw Error()
      await track.cropTo(await crop.fromElement(screen.current))
      if (!mounted.current) throw Error()
      const video = document.createElement('video')
      video.muted = true
      video.srcObject = stream
      capture.current = video
      track.onended = stop
      await video.play()
      if (!video.videoWidth || video.readyState < 2) await new Promise<void>((resolve,reject) => {
        const timeout = window.setTimeout(() => reject(Error('frame_timeout')), 4000)
        video.addEventListener('loadeddata', () => { clearTimeout(timeout); resolve() }, {once:true})
      })
      if (!mounted.current) throw Error()
      setSharing(true)
      return frame()
    } catch {
      stream?.getTracks().forEach(track => track.stop())
      stop()
      if (mounted.current) setError(true)
    } finally { if (mounted.current) setStarting(false) }
  }
  function frame() {
    const video = capture.current
    if (!video || !video.videoWidth || !video.videoHeight) return undefined
    const canvas = document.createElement('canvas')
    const scale = Math.min(1, 1440 / Math.max(video.videoWidth, video.videoHeight))
    canvas.width = Math.max(1, Math.round(video.videoWidth * scale))
    canvas.height = Math.max(1, Math.round(video.videoHeight * scale))
    const ctx = canvas.getContext('2d')
    if (!ctx) return undefined
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height)
    const jpeg = canvas.toDataURL('image/jpeg', 0.85)
    return jpeg.length < 900000 ? jpeg : canvas.toDataURL('image/jpeg',0.55)
  }
  return { screen, supported: !!crop && !!navigator.mediaDevices?.getDisplayMedia, sharing, starting, error, start, stop, frame }
}
