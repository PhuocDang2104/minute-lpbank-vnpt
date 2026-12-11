import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ArrowLeft, ArrowUp, BookOpen, Captions, ChevronRight, Clock, ExternalLink, ListVideo, Loader2, MessageSquare, Play, Search } from 'lucide-react'
import { MarkdownRenderer } from '../../../components/MarkdownRenderer'
import { YouTubePlayer, type LessonPlayback } from '../../../features/meetings/components/YouTubePlayer'
import { useLocaleText } from '../../../i18n/useLocaleText'
import { clockTime, studyApi, studyError, studyPath, type Lesson, type Segment, type Turn } from '../../../lib/api/youtubeStudy'
import '../../../styles/study.css'

function LessonView({ id }: { id: string }) {
  const { lt, language } = useLocaleText()
  const [lesson, setLesson] = useState<Lesson | null>(null)
  const [segments, setSegments] = useState<Segment[]>([])
  const [loadError, setLoadError] = useState<unknown>(null)
  const [reload, setReload] = useState(0)
  const [tab, setTab] = useState<'transcript' | 'chat'>('transcript')
  const [filter, setFilter] = useState('')
  const [turns, setTurns] = useState<Turn[]>([])
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState('')
  const [chatError, setChatError] = useState<unknown>(null)
  const [retrying, setRetrying] = useState(false)
  const [blocked, setBlocked] = useState(false)
  const [playhead, setPlayhead] = useState(-1)
  const player = useRef<LessonPlayback>(null)
  const chatLog = useRef<HTMLDivElement>(null)
  const composer = useRef<HTMLInputElement>(null)
  const lastRequest = useRef<{ question: string; id: string } | null>(null)
  const onPlayerError = useCallback(() => setBlocked(true), [])

  useEffect(() => {
    let active = true
    let timer: number | undefined
    let cursor = -1
    setLoadError(null)
    setSegments([])
    async function poll() {
      try {
        const value = await studyApi.get(id)
        if (!active) return
        setLesson(value)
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
  }, [id, reload])
  useEffect(() => {
    let active = true
    studyApi.history(id).then(items => { if (active) setTurns(items) }).catch(e => { if (active) setChatError(e) })
    return () => { active = false }
  }, [id])
  useEffect(() => {
    if (tab === 'chat' && chatLog.current) chatLog.current.scrollTop = chatLog.current.scrollHeight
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
    if (lastRequest.current?.question !== question) lastRequest.current = { question, id: crypto.randomUUID() }
    setPending(question)
    setDraft('')
    setChatError(null)
    try {
      const { messages } = await studyApi.ask(id, question, language, lastRequest.current.id)
      setTurns(old => [...old.filter(m => !messages.some(next => next.id === m.id)), ...messages])
      lastRequest.current = null
    } catch (e) { setChatError(e); setDraft(question) }
    finally { setPending(''); composer.current?.focus() }
  }

  const loadNotice = loadError != null && <div className="study-error" role="alert">{studyError(loadError, lt)} <button onClick={() => setReload(n => n + 1)}>{lt('Tải lại', 'Reload')}</button></div>
  if (!lesson) return <div className="study-page"><Link className="study-back" to="/app/study"><ArrowLeft size={16}/>{lt('Học tập', 'Learning')}</Link>{loadNotice || <p className="study-status" role="status"><Loader2 className="study-spin" size={18}/>{lt('Đang mở bài học…', 'Opening lesson…')}</p>}</div>
  const external = lesson.embeddable === false || blocked
  const url = 'https://www.youtube.com/watch?v=' + lesson.video_id
  const processing = lesson.status === 'processing' || lesson.status === 'queued'
  const visible = segments.filter(s => s.text.toLocaleLowerCase().includes(filter.trim().toLocaleLowerCase()))
  const source = lesson.source === 'whisper' ? 'Whisper' : lesson.source === 'automatic'
    ? lt('Phụ đề tự động', 'Automatic captions') : lt('Phụ đề của video', 'Video captions')

  function timestamp(seconds: number, label?: string) {
    const title = (external ? lt('Mở YouTube tại ', 'Open YouTube at ') : lt('Phát từ ', 'Play from ')) + clockTime(seconds)
    return external ? <a className="study-stamp" aria-label={title} title={title} href={url + '&t=' + Math.floor(seconds) + 's'} target="_blank" rel="noreferrer">{label || clockTime(seconds)}</a>
      : <button type="button" className="study-stamp" aria-label={title} title={title} onClick={() => player.current?.seek(seconds)}>{label || clockTime(seconds)}</button>
  }
  return <article className="study-page study-room">
    <nav className="study-crumb"><Link to="/app/study">{lt('Học tập', 'Learning')}</Link><ChevronRight size={14}/>
      {lesson.project_id && <><Link to={'/app/projects/' + lesson.project_id}>{lesson.project_name}</Link><ChevronRight size={14}/></>}{lt('Phiên học', 'Lesson')}</nav>
    <header className="study-title"><h1>{lesson.title}</h1><div className="study-meta">
      {lesson.author && <span><BookOpen size={16}/>{lesson.author}</span>}
      {!!lesson.duration_seconds && <span><Clock size={16}/>{clockTime(lesson.duration_seconds)}</span>}
      {lesson.language && <span><Captions size={17}/>{lesson.language}</span>}
    </div></header>
    {loadNotice}
    <div className="study-columns">
      <section className="study-watch" aria-label={lt('Video bài giảng', 'Lecture video')}>
        <div className="study-screen">
          {external ? <a className="study-poster" href={url} target="_blank" rel="noreferrer">
            <img src={'https://i.ytimg.com/vi/' + lesson.video_id + '/hqdefault.jpg'} alt=""/>
            <span><span className="study-play"><Play size={25} fill="currentColor"/></span>{lt('Xem trên YouTube', 'Watch on YouTube')} <ExternalLink size={15}/></span>
          </a> : <YouTubePlayer ref={player} video={lesson.video_id} onError={onPlayerError} onTime={setPlayhead}/>}
        </div>
        <div className="study-watch-note">{external
          ? <p>{lesson.embeddable === false ? lt('Kênh phát bài giảng này trên YouTube. Chọn một mốc trong transcript để mở đúng đoạn.', 'The channel plays this lecture on YouTube. Select a transcript time to open that passage.') : lt('Bạn có thể xem video trên YouTube và tiếp tục học tại đây.', 'Watch on YouTube and continue studying here.')}</p>
          : <a href={url} target="_blank" rel="noreferrer">YouTube <ExternalLink size={14}/></a>}</div>
        {lesson.playlist_id && <Link className="study-course-nav" to={studyPath('https://www.youtube.com/playlist?list=' + lesson.playlist_id, lesson.project_id || '')}><ListVideo size={21}/><span>{lt('Danh sách bài trong khóa', 'Course lectures')}</span><ChevronRight size={17}/></Link>}
      </section>
      <section className="study-panel" aria-label={lt('Công cụ học tập', 'Learning tools')}>
        <div className="study-tabs">
          <button type="button" aria-pressed={tab === 'transcript'} onClick={() => setTab('transcript')}><Captions size={18}/>Transcript</button>
          <button type="button" aria-pressed={tab === 'chat'} onClick={() => setTab('chat')}><MessageSquare size={17}/>{lt('Hỏi đáp', 'Ask the tutor')}</button>
        </div>
        {processing && <div className="study-status" role="status"><Loader2 size={16} className="study-spin"/>{lesson.source === 'whisper'
          ? lt('Whisper đang chép lời', 'Whisper is transcribing') + ' · ' + clockTime(lesson.processed_seconds)
          : lt('Đang lấy transcript…', 'Preparing transcript…')}</div>}
        {lesson.status === 'failed' && <div className="study-error" role="alert">{studyError(lesson.error_code, lt)} <button disabled={retrying} onClick={retry}>{lt('Thử lại', 'Retry')}</button></div>}
        {tab === 'transcript' ? <>
          <div className="study-transcript-tools"><label className="study-input"><Search size={16}/><input aria-label={lt('Tìm trong transcript', 'Search transcript')} placeholder={lt('Tìm trong transcript', 'Search transcript')} value={filter} onChange={e => setFilter(e.target.value)}/></label>
            {!!segments.length && <small>{source} · {segments.length} {lt('đoạn', 'passages')}</small>}
          </div>
          <div className="study-scroll" tabIndex={0} aria-label="Transcript">
            {visible.map(s => <div key={s.index} className={'study-cue' + (!external && playhead >= s.start && playhead < s.end ? ' is-current' : '')}>{timestamp(s.start)}<p>{s.text}</p></div>)}
            {filter && !visible.length && <p className="study-muted">{lt('Không tìm thấy đoạn phù hợp.', 'No matching passages.')}</p>}
          </div>
        </> : <>
          <div ref={chatLog} className="study-discussion" role="log" aria-live="polite">
            {!turns.length && !pending && <div className="study-chat-start"><MessageSquare size={24}/><h2>{lt('Bạn muốn hiểu rõ phần nào?', 'What would you like to understand?')}</h2><p>{lt('Trợ giảng dùng transcript của bài này và dẫn về đoạn có câu trả lời.', 'The tutor uses this lesson’s transcript and links to the relevant passages.')}</p></div>}
            {turns.map(m => <div key={m.id} className={'study-message ' + m.role}><small>{m.role === 'user' ? lt('Bạn', 'You') : lt('Trợ giảng', 'Tutor')}</small>
              <MarkdownRenderer content={m.content}/>
              {!!m.citations.length && <div className="study-citations">{m.citations.map(c => <span key={c.index}>{timestamp(c.seconds)}</span>)}</div>}
            </div>)}
            {pending && <><div className="study-message user"><small>{lt('Bạn', 'You')}</small><p>{pending}</p></div><p className="study-status"><Loader2 size={15} className="study-spin"/>{lt('Đang đọc transcript…', 'Reading transcript…')}</p></>}
            {chatError != null && <p className="study-error" role="alert">{studyError(chatError, lt)}</p>}
          </div>
          <form className="study-composer" onSubmit={ask}><input ref={composer} value={draft} maxLength={2000} aria-label={lt('Câu hỏi về bài học', 'Question about this lesson')} placeholder={segments.length ? lt('Hỏi về bài học…', 'Ask about the lesson…') : lt('Đang chờ transcript…', 'Waiting for transcript…')} onChange={e => setDraft(e.target.value)} disabled={!segments.length || !!pending}/>
            <button type="submit" aria-label={lt('Gửi câu hỏi', 'Send question')} disabled={!segments.length || !draft.trim() || !!pending}><ArrowUp size={20}/></button></form>
        </>}
      </section>
    </div>
  </article>
}

export default function StudyLesson() {
  const { meetingId } = useParams()
  return meetingId ? <LessonView key={meetingId} id={meetingId}/> : null
}
