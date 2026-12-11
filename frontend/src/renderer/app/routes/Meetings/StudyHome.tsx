import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { ArrowRight, BookOpen, ChevronLeft, ChevronRight, Folder, Link2, ListVideo, Loader2, Play } from 'lucide-react'
import { useLocaleText } from '../../../i18n/useLocaleText'
import { projectsApi } from '../../../lib/api/projects'
import { clockTime, lessonPath, folderPath, stanfordPlaylist, studyApi, studyError, studyPath, type Playlist, type CourseFolder } from '../../../lib/api/youtubeStudy'
import { CoursePlanner } from '../../../features/meetings/components/CoursePlanner'
import type { Project } from '../../../shared/dto/project'
import '../../../styles/study.css'

export default function StudyHome() {
  const { lt } = useLocaleText()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const initialUrl = params.get('url') || ''
  const initialProject = params.get('project') || ''
  const mode = params.get('mode')
  const inFolder = mode === 'course'
  const unit = params.get('unit')
  const [courses,setCourses] = useState<CourseFolder[]>([])
  const [libraryReady,setLibraryReady] = useState(false)
  const course = courses.find(c=>c.project_id===initialProject)
  const openOnArrival = params.get('open') === '1'
  const at = Number(params.get('at'))
  const [url, setUrl] = useState(initialUrl)
  const [project, setProject] = useState(initialProject)
  const [projects, setProjects] = useState<Project[]>([])
  const [playlist, setPlaylist] = useState<Playlist | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const generation = useRef(0)
  useEffect(() => {
    let active = true
    const load = () => studyApi.courses().then(rows => { if(active) {setCourses(rows);setLibraryReady(true)} }).catch(e=>{if(active) setError(e)})
    void load()
    window.addEventListener('minute-course-updated',load)
    return () => {active=false;window.removeEventListener('minute-course-updated',load)}
  }, [initialProject,mode])
  useEffect(() => {
    let active = true
    projectsApi.list({ limit: 100 }).then(r => { if (active) setProjects(r.projects) }).catch(() => {})
    return () => { active = false }
  }, [])
  useEffect(() => {
    setUrl(initialUrl)
    setProject(initialProject)
    setPlaylist(null)
    setError(null)
    setBusy(false)
    if (unit) {
      const seq = ++generation.current
      setBusy(true)
      studyApi.openSession(unit).then(r => {
        if(seq===generation.current) navigate(lessonPath(r.meeting_id)+'?unit='+unit+(r.at!=null?'&at='+r.at:''),{replace:true})
      }).catch(e=>{if(seq===generation.current){setError(e);setBusy(false)}})
      return () => { generation.current++ }
    }
    let isPlaylist = false
    try { isPlaylist = new URL(initialUrl).pathname === '/playlist' } catch { /* Empty import form */ }
    if (initialUrl && (isPlaylist || openOnArrival)) void open(initialUrl, 1, initialProject)
    return () => { generation.current++ }
  }, [initialUrl, initialProject, openOnArrival,unit])

  async function open(link: string, page = 1, folder = project) {
    const request = ++generation.current
    setBusy(true)
    setError(null)
    try {
      const result = await studyApi.open(link.trim(), folder, page)
      if (request !== generation.current) return
      if (result.kind === 'lesson') navigate(lessonPath(result.meeting_id) + (link === initialUrl && at > 0 && Number.isFinite(at) ? '?at='+at : ''))
      else { setPlaylist(result); setUrl(link); if (result.project_id) setProject(result.project_id);window.dispatchEvent(new Event('minute-course-updated')) }
    } catch (e) {
      if (request === generation.current) setError(e)
    } finally {
      if (request === generation.current) setBusy(false)
    }
  }

  return <div className="study-page study-home">
    <nav className="study-crumb"><Link to="/app/meetings">{lt('Không gian làm việc', 'Workspace')}</Link><ChevronRight size={14}/><Link to="/app/study">{lt('Học từ YouTube', 'Learn from YouTube')}</Link>{inFolder && course && <><ChevronRight size={14}/>{course.title}</>}</nav>
    <header className="study-intro">
      <BookOpen aria-hidden="true" size={29}/>
      <h1>{inFolder && course ? course.title : lt('Học từ YouTube', 'Learn from YouTube')}</h1>
      {!inFolder && <>
      <p>{lt('Mang bài giảng vào dự án của bạn. Đọc transcript theo mốc thời gian và hỏi trợ giảng ngay khi học.', 'Bring a lecture into your workspace. Follow its transcript and ask questions as you learn.')}</p>
      <Link className="study-back" to={playlist?.project_id ? folderPath(playlist.project_id) : '/app/study?mode=planner'}><BookOpen size={16}/>{lt('Soạn giáo án với Minute AI','Plan a course with Minute AI')}</Link>
      </>}
    </header>
    {!inFolder && <form className="study-import" onSubmit={e => { e.preventDefault(); void open(url) }}>
      <label className="study-field"><span>{lt('Link YouTube hoặc tên khóa muốn học', 'YouTube link or course request')}</span>
        <span className="study-input"><Link2 size={18}/><input required value={url} onChange={e => setUrl(e.target.value)} placeholder={lt('Tôi muốn học 3Blue1Brown series Neural Networks', 'I want to study the 3Blue1Brown neural networks series')} autoComplete="off"/></span>
      </label>
      <label className="study-field"><span>{lt('Lưu vào', 'Save to')}</span>
        <span className="study-input"><Folder size={17}/><select value={project} onChange={e => setProject(e.target.value)}>
          <option value="">{lt('Không gian cá nhân', 'Personal workspace')}</option>
          {initialProject && !projects.some(p => p.id === initialProject) && <option value={initialProject}>{lt('Dự án hiện tại', 'Current project')}</option>}
          {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select></span>
      </label>
      <button className="study-action" disabled={busy || !url.trim()}>{busy ? <Loader2 className="study-spin" size={17}/> : <Play size={16}/>} {lt('Mở bài học', 'Open lesson')}</button>
    </form>}
    {error != null && <p className="study-error" role="alert">{studyError(error, lt)}</p>}
    {mode==='planner' && <div className="study-folder-planner"><CoursePlanner key={'new:'+initialProject} project={initialProject || undefined}/></div>}
    {mode==='course' && (course ? <section className="study-folder-planner">
      <header><Link to={'/app/projects/'+course.project_id}>{lt('Thư mục workspace','Workspace folder')} › {course.title}</Link>
      <Link to={studyPath('https://www.youtube.com/playlist?list='+course.playlist_id,course.project_id)}>{lt('Danh sách video','Lecture list')}</Link></header>
      <CoursePlanner key={course.project_id} project={course.project_id} playlist={course.playlist_id} insideFolder/>
    </section> : libraryReady && <p>{lt('Thư mục khóa học chưa khả dụng.','Course folder unavailable.')}</p>)}
    {!inFolder && !!courses.length && <section className="study-course-library"><h2>{lt('Khóa học trong workspace','Workspace courses')}</h2>
      {courses.map(c=><Link key={c.project_id} to={folderPath(c.project_id)}><Folder size={19}/><span><strong>{c.title}</strong><small>{c.sessions} {lt('buổi theo giáo án','planned sessions')} · {c.lectures} {lt('video đã mở','imported lectures')}</small></span><ChevronRight size={16}/></Link>)}
    </section>}
    {playlist ? <section className="study-outline" aria-busy={busy}>
      <header><div><ListVideo size={20}/><h2>{playlist.title}</h2></div></header>
      {playlist.prepared && <p className="study-status">{lt('Đã thêm vào không gian học', 'Added to your workspace')} · {playlist.prepared_count ?? playlist.videos.length} {lt('bài. Chọn một bài để bắt đầu.', 'lessons. Select a lesson to start.')}</p>}
      {!playlist.videos.length && <p>{lt('Playlist này chưa có video công khai trên trang này.', 'There are no public videos on this page.')}</p>}
      {playlist.videos.map((v, i) => <button type="button" key={v.video_id + i} className="study-lesson-row" disabled={busy}
        onClick={() => void open('https://www.youtube.com/watch?v=' + v.video_id + '&list=' + playlist.playlist_id)}>
        <img loading="lazy" src={'https://i.ytimg.com/vi/' + v.video_id + '/mqdefault.jpg'} alt=""/>
        <span>{v.title}</span>{v.duration_seconds != null && <small>{clockTime(v.duration_seconds)}</small>}<ChevronRight size={17}/>
      </button>)}
      {(playlist.page > 1 || playlist.has_more) && <footer className="study-paging">
        <button type="button" disabled={busy || playlist.page <= 1} onClick={() => void open('https://www.youtube.com/playlist?list=' + playlist.playlist_id, playlist.page - 1)}><ChevronLeft size={16}/>{lt('Trước', 'Previous')}</button>
        <span>{playlist.page}</span><button type="button" disabled={busy || !playlist.has_more} onClick={() => void open('https://www.youtube.com/playlist?list=' + playlist.playlist_id, playlist.page + 1)}>{lt('Tiếp', 'Next')}<ChevronRight size={16}/></button>
      </footer>}
    </section> : !inFolder && <section className="study-featured">
      <h2>{lt('Khóa học gợi ý', 'Featured course')}</h2>
      <button type="button" className="study-course-card" disabled={busy} onClick={() => void open(stanfordPlaylist)}>
        <img src="https://i.ytimg.com/vi/2fq9wYslV0A/hqdefault.jpg" alt=""/>
        <span><small>Stanford Online · CS231N</small><strong>Deep Learning for Computer Vision</strong><span className="study-course-link">{lt('Xem danh sách bài giảng', 'Browse lectures')} <ArrowRight size={16}/></span></span>
      </button>
    </section>}
  </div>
}
