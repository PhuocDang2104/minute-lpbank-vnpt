import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { ArrowLeft, ArrowUp, BookOpen, Captions, ChevronRight, Clock, ExternalLink, ListVideo, Loader2, MessageSquare, Play, Search } from 'lucide-react'
import { YouTubePlayer, type LessonPlayback } from '../../../features/meetings/components/YouTubePlayer'
import { useStudyTranslation } from '../../../features/meetings/components/useStudyTranslation'
import { usePlayerFrame } from '../../../features/meetings/components/usePlayerFrame'
import { folderPath } from '../../../lib/api/youtubeStudy'
import { Karaoke, playbackClock } from '../../../features/meetings/components/Karaoke'
import type { TimedWord } from '../../../lib/api/youtubeStudy'
import { useLocaleText } from '../../../i18n/useLocaleText'
import { clockTime, studyApi, studyError, studyPath, type Lesson, type Segment, type Turn } from '../../../lib/api/youtubeStudy'
import '../../../styles/study.css'

const TutorAnswer = lazy(() => import('../../../features/meetings/components/TutorAnswer').then(m=>({default:m.TutorAnswer})))

function LessonView({ id }: { id: string }) {
  const { lt, language } = useLocaleText()
  const [lesson, setLesson] = useState<Lesson | null>(null)
  const [segments, setSegments] = useState<Segment[]>([])
  const [loadError, setLoadError] = useState<unknown>(null)
  const [reload, setReload] = useState(0)
  const [tab, setTab] = useState<'transcript' | 'chat' | 'planner'>('transcript')
  const [search] = useSearchParams()
  const unit = search.get('unit') || undefined
  const initialAt = Math.max(0, Number(search.get('at')) || 0)
  const [filter, setFilter] = useState('')
  const [turns, setTurns] = useState<Turn[]>([])
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState('')
  const [chatError, setChatError] = useState<unknown>(null)
  const [retrying, setRetrying] = useState(false)
  const [blocked, setBlocked] = useState(false)
  const [clock] = useState(playbackClock)
  const [playhead, renderPlayhead] = useState(-1)
  const [wordTimes, setWordTimes] = useState<TimedWord[]>([])
  const [karaoke, setKaraoke] = useState(true)
  const cueBounds = useRef({ start: -1, end: -1 })
  const setPlayhead = useCallback((value: number) => {
    const old = clock.read()
    clock.update(value)
    const { start, end } = cueBounds.current
    if (Math.floor(old)!==Math.floor(value) || value < start || value >= end || old < start || old >= end) renderPlayhead(value)
  }, [clock])
  const [target, setTarget] = useState<string>(language)
  const [follow, setFollow] = useState(true)
  const [reading, setReading] = useState(0)
  const [uploading, setUploading] = useState(false)
  const [snapshot, setSnapshot] = useState<{ url: string; seconds: number | null } | null>(null)
  const [pictureError, setPictureError] = useState(false)
  const [selectedTime, setSelectedTime] = useState('')
  const native = useRef<HTMLVideoElement>(null)
  const capture = usePlayerFrame()
  const scroll = useRef<HTMLDivElement>(null)
  const current = segments.find(s => playhead >= s.start && playhead < s.end)
  cueBounds.current = current || { start: -1, end: -1 }
  const focusIndex = follow && current ? current.index : reading
  const { translated, error: translationError, retry: retryTranslation } = useStudyTranslation(id, target, focusIndex, segments.length)
  const player = useRef<LessonPlayback>(null)
  const chatLog = useRef<HTMLDivElement>(null)
  const composer = useRef<HTMLInputElement>(null)
  const lastRequest = useRef<{ question: string; id: string; seconds: number | null; frame?: string } | null>(null)
  const onPlayerError = useCallback(() => { setBlocked(true); setPlayhead(-1) }, [])
  const video = lesson?.video_id
  const external = !!lesson && !lesson.playback_query && (lesson.embeddable === false || blocked)
  useEffect(() => {
    if (!video || !initialAt) return
    if (external) { setPlayhead(initialAt); return }
    player.current?.seek(initialAt)
  }, [video,initialAt,external,setPlayhead])
  useEffect(() => {
    let active = true
    studyApi.words(id).then(words => {if(active) setWordTimes(words)}).catch(() => {})
    return () => { active=false }
  }, [id])

  useEffect(() => {
    if (!follow || filter || tab !== 'transcript' || !scroll.current || current === undefined) return
    const panel = scroll.current
    const cue = panel.querySelector<HTMLElement>(`[data-cue="${current.index}"]`)
    if (!cue) return
    const delta = cue.getBoundingClientRect().top - panel.getBoundingClientRect().top
    if (delta < 0 || delta + cue.offsetHeight > panel.clientHeight) panel.scrollTop += delta - panel.clientHeight * 0.2
  }, [current?.index, follow, filter, tab])

  useEffect(() => {
    let active = true
    let timer: number | undefined
    let cursor = -1
    setLoadError(null)
    setSegments([])
    async function poll() {
      try {
        const value = await studyApi.get(id,unit)
        if (!active) return
        setLesson(old => {
          const expiry = Number(new URLSearchParams(old?.playback_query || '').get('expires'))
          return old?.playback_query && value.playback_query && expiry > Date.now() / 1000 + 60
            ? { ...value, playback_query: old.playback_query } : value
        })
        while (cursor + 1 < value.segment_count) {
          const batch = await studyApi.transcript(id, cursor)
          if (!active) return
          if (!batch.length) break
          cursor = batch[batch.length - 1].index
          setSegments(old => [...old, ...batch])
        }
        if (value.status === 'queued' || value.status === 'processing') timer = window.setTimeout(poll, 2200)
      } catch (e) { if (active) setLoadError(e) }
    }
    void poll()
    return () => { active = false; clearTimeout(timer) }
  }, [id, unit, reload])
  useEffect(() => {
    let active = true
    setTurns([])
    studyApi.history(id,unit).then(items => { if (active) setTurns(items) }).catch(e => { if (active) setChatError(e) })
    return () => { active = false }
  }, [id,unit])
  useEffect(() => {
    const panel = chatLog.current
    if (tab !== 'chat' || !panel) return
    const last = panel.querySelector<HTMLElement>('.study-message.assistant:last-child')
    if (!pending && last && last.offsetHeight > panel.clientHeight) {
      panel.scrollTop += last.getBoundingClientRect().top - panel.getBoundingClientRect().top
    } else panel.scrollTop = panel.scrollHeight
  }, [turns, pending, tab])

  async function retry() {
    setRetrying(true)
    try { await studyApi.retry(id); setReload(n => n + 1) } catch (e) { setLoadError(e) }
    finally { setRetrying(false) }
  }
  async function ask(event: React.FormEvent) {
    event.preventDefault()
    const question = draft.trim()
    if (!question || pending) return
    setPending(question)
    setChatError(null)
    try {
      const image = snapshot?.url || capture.frame()
      const currentTime = clock.read()
      if (!snapshot && !external && currentTime < 0) throw 'player_not_ready'
      const at = snapshot ? snapshot.seconds : clock.read() >= 0 ? clock.read() : null
      if (lastRequest.current?.question !== question || lastRequest.current.seconds !== at || lastRequest.current.frame !== image)
        lastRequest.current = { question, id: crypto.randomUUID(), seconds: at, frame:image }
      const { messages } = await studyApi.ask(id, question, language, lastRequest.current.id, at, image,unit)
      setTurns(old => [...old.filter(m => !messages.some(next => next.id === m.id)), ...messages])
      setDraft('')
      lastRequest.current = null
      setSnapshot(null)
    } catch (e) { setChatError(e); setDraft(question) }
    finally { setPending(''); composer.current?.focus() }
  }

  async function attach(file?: File) {
    if (!file) return
    setLoadError(null)
    if (file.size > 512 * 1024 * 1024) { setLoadError('recording_too_large'); return }
    setUploading(true)
    try { setLesson(await studyApi.attach(id, file)); setPlayhead(0); setReload(n => n + 1) }
    catch (e) { setLoadError(e) } finally { setUploading(false) }
  }
  async function attachImage(file?: File) {
    if (!file) return
    const seconds = clock.read() >= 0 ? clock.read() : initialAt || null
    setPictureError(false)
    try {
      if (file.size > 16 * 1024 * 1024) throw Error()
      const bitmap = await createImageBitmap(file)
      const ratio = Math.min(1, 1440 / Math.max(bitmap.width, bitmap.height))
      const canvas = document.createElement('canvas')
      canvas.width = Math.max(1, Math.round(bitmap.width * ratio))
      canvas.height = Math.max(1, Math.round(bitmap.height * ratio))
      const context = canvas.getContext('2d')
      if (!context) throw Error()
      context.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
      bitmap.close()
      const jpeg = canvas.toDataURL('image/jpeg', 0.86)
      setSnapshot({ url: jpeg.length <= 900000 ? jpeg : canvas.toDataURL('image/jpeg', 0.55), seconds })
    } catch { setPictureError(true) }
  }

  const loadNotice = loadError != null && <div className="study-error" role="alert">{studyError(loadError, lt)} <button onClick={() => setReload(n => n + 1)}>{lt('Tải lại', 'Reload')}</button></div>
  if (!lesson) return <div className="study-page"><Link className="study-back" to="/app/study"><ArrowLeft size={16}/>{lt('Học tập', 'Learning')}</Link>{loadNotice || <p className="study-status" role="status"><Loader2 className="study-spin" size={18}/>{lt('Đang mở bài học…', 'Opening lesson…')}</p>}</div>
  const activeLine = (cue: Segment, showTiming = false) => {
    const line = translated(cue.index) || cue.text
    return current?.index === cue.index && karaoke && !external
      ? <Karaoke cue={cue} line={line} words={wordTimes} clock={clock} showTiming={showTiming}
          sourceLabel={lt('Mốc từ của tác giả','Publisher word timings')} estimatedLabel={lt('Nhịp từ ước lượng theo đoạn','Estimated word timing')}/>
      : line
  }
  const url = 'https://www.youtube.com/watch?v=' + lesson.video_id
  const processing = lesson.status === 'processing' || lesson.status === 'queued'
  const visible = segments.filter(s => !filter || (s.text + ' ' + (translated(s.index) || '')).toLocaleLowerCase().includes(filter.trim().toLocaleLowerCase()))
  const source = lesson.source === 'openai_asr' ? 'OpenAI ASR' : lesson.source === 'whisper' ? 'Whisper' : lesson.source === 'automatic'
    ? lt('Phụ đề tự động', 'Automatic captions') : lt('Phụ đề của video', 'Video captions')

  function timestamp(seconds: number, label?: string) {
    const title = (external ? lt('Mở YouTube tại ', 'Open YouTube at ') : lt('Phát từ ', 'Play from ')) + clockTime(seconds)
    return external ? <a className="study-stamp" aria-label={title} title={title} onClick={() => setPlayhead(seconds)} href={url + '&t=' + Math.floor(seconds) + 's'} target="_blank" rel="noreferrer">{label || clockTime(seconds)}</a>
      : <button type="button" className="study-stamp" aria-label={title} title={title} onClick={() => {
        setPlayhead(seconds)
        if (native.current) { native.current.currentTime = seconds; void native.current.play().catch(() => {}) }
        else player.current?.seek(seconds)
      }}>{label || clockTime(seconds)}</button>
  }
  return <article className="study-page study-room">
    <nav className="study-crumb"><Link to="/app/study">{lt('Học tập', 'Learning')}</Link><ChevronRight size={14}/>
      {lesson.project_id && <><Link to={'/app/projects/' + lesson.project_id}>{lesson.project_name}</Link><ChevronRight size={14}/></>}{lt('Phiên học', 'Lesson')}</nav>
    <header className="study-title"><h1>{lesson.planned_session?.objective || lesson.title}</h1>{lesson.planned_session && <p>{lesson.title}</p>}<div className="study-meta">
      {lesson.author && <span><BookOpen size={16}/>{lesson.author}</span>}
      {!!lesson.duration_seconds && <span><Clock size={16}/>{clockTime(lesson.duration_seconds)}</span>}
      {lesson.language && <span><Captions size={17}/>{lesson.language}</span>}
    </div></header>
    {loadNotice}
    <div className="study-columns">
      <section className="study-watch" aria-label={lt('Video bài giảng', 'Lecture video')}>
        <div className="study-screen" ref={capture.screen}>
          {lesson.playback_query ? <video ref={native} controls playsInline preload="metadata" className="study-native"
            src={studyApi.playback(id, lesson.playback_query)} onLoadedMetadata={() => { if(native.current && initialAt) native.current.currentTime=Math.min(initialAt,native.current.duration); setPlayhead(native.current?.currentTime ?? 0) }}
            onTimeUpdate={e => setPlayhead(e.currentTarget.currentTime)} onError={() => setLoadError('playback_failed')}/> : external ? <a className="study-poster" href={url} target="_blank" rel="noreferrer">
            <img src={'https://i.ytimg.com/vi/' + lesson.video_id + '/hqdefault.jpg'} alt=""/>
            <span><span className="study-play"><Play size={25} fill="currentColor"/></span>{lt('Xem trên YouTube', 'Watch on YouTube')} <ExternalLink size={15}/></span>
          </a> : <YouTubePlayer ref={player} video={lesson.video_id} onError={onPlayerError} onTime={setPlayhead}/>}
        </div>
        {current && <div className="study-subtitle"><small>{clockTime(current.start)}</small>{activeLine(current,true)}</div>}
        <div className="study-watch-note">{external
          ? <p>{lesson.embeddable === false ? lt('Kênh phát bài giảng này trên YouTube. Chọn một mốc trong transcript để mở đúng đoạn.', 'The channel plays this lecture on YouTube. Select a transcript time to open that passage.') : lt('Bạn có thể xem video trên YouTube và tiếp tục học tại đây.', 'Watch on YouTube and continue studying here.')}</p>
          : <a href={url} target="_blank" rel="noreferrer">YouTube <ExternalLink size={14}/></a>}
          {lesson.can_attach && <label className="study-file">{uploading ? lt('Đang tải lên cloud…', 'Uploading…') : lt('Gắn bản MP4 gốc để phát trên Minute', 'Add original MP4 for Minute playback')}
            <input type="file" accept="video/mp4" disabled={uploading} onChange={e => { void attach(e.target.files?.[0]); e.target.value = '' }}/></label>}
          {lesson.video_id === 'HOfdboHvshg' && lesson.playback_query && <p>© Blender Foundation · <a href="https://durian.blender.org/sharing/" target="_blank" rel="noreferrer">Sintel · CC BY 3.0</a></p>}
        </div>
        {lesson.playlist_id && <Link className="study-course-nav" to={lesson.project_id && lesson.folder_playlist_id && lesson.folder_playlist_id !== lesson.playlist_id ? folderPath(lesson.project_id) : studyPath('https://www.youtube.com/playlist?list=' + lesson.playlist_id, lesson.project_id || '')}><ListVideo size={21}/><span>{lt('Danh sách bài trong khóa', 'Course lectures')}</span><ChevronRight size={17}/></Link>}
      </section>
      <section className="study-panel" aria-label={lt('Công cụ học tập', 'Learning tools')}>
        <div className="study-tabs">
          <button type="button" aria-pressed={tab === 'transcript'} onClick={() => setTab('transcript')}><Captions size={18}/>Transcript</button>
          <button type="button" aria-pressed={tab === 'chat'} onClick={() => setTab('chat')}><MessageSquare size={17}/>{lt('Hỏi đáp', 'Ask the tutor')}</button>
          <button type="button" aria-pressed={tab === 'planner'} onClick={() => setTab('planner')}><BookOpen size={17}/>{lt('Soạn giáo án','Course planner')}</button>
        </div>
        {processing && <div className="study-status" role="status"><Loader2 size={16} className="study-spin"/>{lesson.source === 'whisper' || lesson.source === 'openai_asr'
          ? source + ' · ' + lt('Đã xử lý ', 'Processed ') + clockTime(lesson.processed_seconds)
          : lt('Đang lấy transcript…', 'Preparing transcript…')}</div>}
        {lesson.status === 'failed' && <div className="study-error" role="alert">{studyError(lesson.error_code, lt)} <button disabled={retrying} onClick={retry}>{lt('Thử lại', 'Retry')}</button></div>}
        {tab === 'planner' ? <div className="study-chat-start planner-folder-link"><BookOpen size={22}/><h2>{lt('Giáo án của khóa','Course plan')}</h2>
          <Link to={lesson.project_id && lesson.course_folder ? folderPath(lesson.project_id) : '/app/study'}>{lt('Mở thư mục để xem và chỉnh giáo án','Open the course folder to view or revise its plan')}</Link></div> : tab === 'transcript' ? <>
          <div className="study-transcript-tools"><label className="study-input"><Search size={16}/><input aria-label={lt('Tìm trong transcript', 'Search transcript')} placeholder={lt('Tìm trong transcript', 'Search transcript')} value={filter} onChange={e => setFilter(e.target.value)}/></label>
            <div className="study-language"><select aria-label={lt('Ngôn ngữ transcript', 'Transcript language')} value={target} onChange={e => setTarget(e.target.value as typeof target)}>
              <option value="vi">Tiếng Việt</option><option value="en">English</option><option value="original">{lt('Nguyên văn', 'Original')}</option>
            </select><label><input type="checkbox" checked={follow} onChange={e => setFollow(e.target.checked)}/>{lt('Theo video', 'Follow video')}</label>
            {!external && <label><input type="checkbox" checked={karaoke} onChange={e => setKaraoke(e.target.checked)}/>Karaoke</label>}</div>
            {!!segments.length && <small>{source} · {segments.length} {lt('đoạn', 'passages')}{target !== 'original' && !translated(focusIndex) && !translationError && lt(' · Đang dịch…', ' · Translating…')}</small>}
            {translationError != null && <small role="alert">{studyError(translationError, lt)} <button onClick={retryTranslation}>{lt('Dịch lại', 'Retry translation')}</button></small>}
          </div>
          <div className="study-scroll" ref={scroll} tabIndex={0} aria-label="Transcript"
            onWheel={() => { if (current) setFollow(false) }} onTouchMove={() => { if (current) setFollow(false) }} onScroll={e => {
            const box = e.currentTarget.getBoundingClientRect()
            const row = document.elementFromPoint(box.left + 20, box.top + 8)?.closest<HTMLElement>('[data-cue]')
            if (row) setReading(Number(row.dataset.cue))
          }}>
            {visible.map(s => <div key={s.index} data-cue={s.index} className={'study-cue' + (current?.index === s.index ? ' is-current' : '')}>{timestamp(s.start)}<div><p>{activeLine(s)}</p>
              {translated(s.index) && translated(s.index) !== s.text && <details><summary>{lt('Nguyên văn', 'Original')}</summary>{s.text}</details>}
              {external && <button className="study-select-cue" onClick={() => { setPlayhead(s.start); setTab('chat') }}>{lt('Hỏi đoạn này', 'Ask about this passage')}</button>}</div></div>)}
            {filter && !visible.length && <p className="study-muted">{lt('Không tìm thấy đoạn phù hợp.', 'No matching passages.')}</p>}
          </div>
        </> : <>
          <div ref={chatLog} className="study-discussion" role="log" aria-live="polite">
            {!turns.length && !pending && <div className="study-chat-start"><MessageSquare size={24}/><h2>{lt('Bạn muốn hiểu rõ phần nào?', 'What would you like to understand?')}</h2><p>{lt('Hỏi về lời giảng hoặc slide. Minute lấy khung hình tại mốc đang xem và dùng phần lời đã có ở gần đó.', 'Ask about the lecture or slide. Minute reads the frame at your current time alongside the available transcript.')}</p></div>}
            {turns.map(m => <div key={m.id} className={'study-message ' + m.role}><small>{m.role === 'user' ? lt('Bạn', 'You') : lt('Trợ giảng', 'Tutor')}</small>
              {m.role === 'assistant' ? <Suspense fallback={<p>{m.content}</p>}><TutorAnswer content={m.content}/></Suspense> : <p>{m.content}</p>}
              {!!m.citations.length && <div className="study-citations">{m.citations.map(c => <span key={c.index}>{c.seconds == null ? lt('Ảnh đính kèm', 'Attached image') : c.lesson_id && c.lesson_id !== id ? <Link to={'/app/meetings/'+c.lesson_id+'/study?at='+c.seconds}>{lt('Bài trước', 'Previous lecture')} · {clockTime(c.seconds)}</Link> : timestamp(c.seconds, c.kind === 'frame' ? lt('Khung hình','Frame') + ' · ' + clockTime(c.seconds) : undefined)}</span>)}</div>}
            </div>)}
            {pending && <><div className="study-message user"><small>{lt('Bạn', 'You')}</small><p>{pending}</p></div><p className="study-status"><Loader2 size={15} className="study-spin"/>{lt('Đang chuẩn bị ngữ cảnh của đoạn này…', 'Preparing context for this moment…')}</p></>}
            {chatError != null && <p className="study-error" role="alert">{studyError(chatError, lt)}</p>}
          </div>
          <div className="study-question-context">
            {playhead >= 0 && <span>{external ? lt('Đoạn đã chọn', 'Selected passage') : lt('Đang xem', 'Watching')} · {clockTime(playhead)}</span>}
            {external && <form className="study-manual-time" onSubmit={e=>{
              e.preventDefault()
              const field=e.currentTarget.querySelector('input')!
              const seconds=selectedTime.split(':').reduce((total,part)=>total*60+Number(part),0)
              if (lesson.duration_seconds && seconds>lesson.duration_seconds) {
                field.setCustomValidity(lt('Mốc này vượt thời lượng video.','This time exceeds the video duration.'));field.reportValidity();return
              }
              setPlayhead(seconds);setSelectedTime('')
            }}>
              <input required aria-label={lt('Mốc đang xem trên YouTube','Current time on YouTube')} placeholder="mm:ss" pattern="([0-9]{1,2}:)?[0-9]{1,3}:[0-5][0-9]" value={selectedTime}
                onChange={e=>{e.currentTarget.setCustomValidity('');setSelectedTime(e.target.value)}}/>
              <button type="submit" className="study-select-cue">{lt('Chọn mốc','Set time')}</button>
            </form>}
            {processing && playhead > lesson.processed_seconds + 1 && <span>{lt('Lời chưa tới đây · ASR','Transcript pending here · ASR')} {clockTime(lesson.processed_seconds)}</span>}
            {lesson.playback_query && !snapshot ? <span>{lt('Kèm khung hình video', 'Includes video frame')}</span> : <label className="study-file">{lt('Đính kèm ảnh slide', 'Attach slide image')}<input type="file" accept="image/*" disabled={!!pending} onChange={e => { void attachImage(e.target.files?.[0]); e.target.value = '' }}/></label>}
            {!external && !lesson.playback_query && capture.supported && <button type="button" className="study-select-cue" disabled={capture.starting}
              onClick={() => capture.sharing ? capture.stop() : void capture.start()}>{capture.sharing ? lt('Tắt gửi khung hình', 'Stop sharing frames') : lt('Dùng khung hình từ tab này', 'Use frames from this tab')}</button>}
            {capture.error && <span role="status">{lt('Hãy chọn chính tab Minute hoặc đính kèm ảnh slide.', 'Select this Minute tab, or attach a slide image.')}</span>}
            {snapshot && <button type="button" onClick={() => setSnapshot(null)}><img src={snapshot.url} alt=""/> ×</button>}
            {pictureError && <span role="alert">{lt('Chọn ảnh dưới 16 MiB.', 'Choose an image under 16 MiB.')}</span>}
          </div>
          <form className="study-composer" onSubmit={ask}><input ref={composer} value={draft} maxLength={2000} aria-label={lt('Câu hỏi về bài học', 'Question about this lesson')} placeholder={lt('Hỏi về đoạn này…', 'Ask about this moment…')} onChange={e => setDraft(e.target.value)} disabled={!!pending}/>
            <button type="submit" aria-label={lt('Gửi câu hỏi', 'Send question')} disabled={!draft.trim() || !!pending}><ArrowUp size={20}/></button></form>
        </>}
      </section>
    </div>
  </article>
}

export default function StudyLesson() {
  const { meetingId } = useParams()
  const [params] = useSearchParams()
  return meetingId ? <LessonView key={meetingId+':'+(params.get('unit') || '')} id={meetingId}/> : null
}
