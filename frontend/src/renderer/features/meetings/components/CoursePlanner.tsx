import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { BookOpen, Loader2, Send } from 'lucide-react'
import { useLocaleText } from '../../../i18n/useLocaleText'
import { clockTime, folderPath, studyApi, studyError, studyPath, type PlanTurn } from '../../../lib/api/youtubeStudy'
import { ApiError } from '../../../lib/apiClient'
import './coursePlanner.css'

export function CoursePlanner({ project, playlist, insideFolder=false }: {project?: string; playlist?: string;insideFolder?:boolean}) {
  const navigate = useNavigate()
  const { lt, language } = useLocaleText()
  const [plans, setPlans] = useState<PlanTurn[]>([])
  const [selected, select] = useState('')
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<unknown>(null)
  const request = useRef<{ prompt: string; id: string; parent: string } | null>(null)
  const mounted = useRef(true)
  const plan = plans.find(p => p.request_id === selected)
  useEffect(() => {
    mounted.current = true
    let active = true
    const history = project ? studyApi.plans(project, playlist) : Promise.resolve([])
    history.then(rows => {
      if (!active) return
      setPlans(rows)
      select(rows.at(-1)?.request_id || '')
    }).catch(e => { if (active) setError(e) }).finally(() => { if (active) setLoading(false) })
    return () => { active = false; mounted.current = false }
  }, [project, playlist, insideFolder])
  async function send() {
    const prompt = draft.trim()
    if (!prompt || pending) return
    if (request.current?.prompt !== prompt || request.current.parent !== selected)
      request.current = { prompt, id: crypto.randomUUID(), parent: selected }
    setPending(true)
    setError(null)
    try {
      const response = await studyApi.plan(prompt, language, request.current.id, project, playlist, selected || undefined)
      if (!mounted.current) return
      window.dispatchEvent(new Event('minute-course-updated'))
      if (!insideFolder || project !== response.result.project_id) {
        navigate(folderPath(response.result.project_id))
        return
      }
      setPlans(old => [...old.filter(p => p.request_id !== response.request_id), response])
      select(response.request_id)
      setDraft('')
      request.current = null
    } catch (e) {
      if (!mounted.current) return
      const detail = e instanceof ApiError ? (e.data as {detail?:{code?:string;project_id?:string}})?.detail : null
      if (detail?.code==='plan_changed' && detail.project_id) {
        if (!insideFolder || detail.project_id!==project) navigate(folderPath(detail.project_id))
        else {
          const rows = await studyApi.plans(project,playlist)
          setPlans(rows);select(rows.at(-1)?.request_id || '')
          setError('plan_changed')
        }
      } else setError(e)
    }
    finally { if (mounted.current) setPending(false) }
  }
  const example = lt('Soạn giáo án Stanford CS231n Xuân 2017 trong 4 tuần, mỗi tuần 3 buổi, 60 phút mỗi buổi. Tôi biết Python, muốn tự huấn luyện CNN bằng PyTorch.',
    'Plan Stanford CS231n Spring 2017 over 4 weeks, 3 sessions per week, 60 minutes each. I know Python and want to train a CNN in PyTorch.')
  return <section className="course-planner" aria-label={lt('Soạn giáo án', 'Course planner')}>
    <div className="planner-scroll" key={selected}>
      {loading ? <p>{lt('Đang mở giáo án…','Loading plans…')}</p> : plan ? <>
        <p className="planner-request">{plan.prompt}</p>
        {plans.length > 1 && <details><summary>{lt('Các yêu cầu trước trong thư mục này','Earlier requests in this folder')}</summary>
          <ol>{plans.filter(p=>p.request_id!==selected).map(p=><li key={p.request_id}>{p.prompt}</li>)}</ol></details>}
        <h3>{plan.result.title}</h3><p>{plan.result.schedule.weeks} {lt('tuần','weeks')} · {plan.result.sessions.length} {lt('buổi','sessions')} · {plan.result.schedule.minutes} {lt('phút/buổi','min/session')}</p>
        <small>{lt('Đã đối chiếu transcript','Transcript available')} · {plan.result.evidence_count}/{plan.result.lesson_count} {lt('bài','lectures')}</small>
        {plan.result.evidence_count < plan.result.lesson_count && <p>{lt('Mở bài còn thiếu để Minute chuẩn bị transcript. Khi bài đã có lời, gửi “Cập nhật các mốc video” để sửa giáo án.', 'Open a missing lesson to prepare its transcript. Once it is ready, ask to update the video intervals.')}</p>}
        {plan.result.sessions.map((s,i) => <div key={i}>
          {i % plan.result.schedule.per_week === 0 && <h4>{lt('Tuần','Week')} {1+Math.floor(i / plan.result.schedule.per_week)}</h4>}
          <details className="planner-session" open={i===0}><summary>{lt('Buổi','Session')} {i+1} · {s.objective}</summary>
            <Link to={s.session_id ? '/app/study?unit='+s.session_id : studyPath('https://www.youtube.com/watch?v='+s.video_id+'&list='+plan.result.playlist_id,project)+'&open=1'}>{s.title}</Link>
            <small>{s.start!=null && s.end!=null ? clockTime(s.start)+' – '+clockTime(s.end) : lt('Mốc video chưa xác minh','Video timestamps unverified')} · {s.watch_minutes} {lt('phút xem','min viewing')}</small>
            <p><strong>{lt('Thực hành','Practice')} · {s.practice_minutes} {lt('phút','min')}</strong><br/>{s.exercise}</p>
            <p><strong>{lt('Tự kiểm tra','Self-check')}</strong><br/>{s.check}</p>
          </details>
        </div>)}
      </> : <><BookOpen size={24}/><h3>{lt('Bạn muốn học khóa nào?', 'Which course would you like to study?')}</h3>
        <p>{lt('Nhập tên khóa hoặc link playlist, thời gian học và mục tiêu. Bạn có thể yêu cầu chỉnh lại từng buổi sau khi nhận giáo án.', 'Enter a course or playlist, schedule and learning goal. You can refine the plan after it is generated.')}</p>
        {insideFolder ? <button type="button" className="planner-example" onClick={() => setDraft(lt('Soạn giáo án cho khóa này trong 2 tuần, mỗi tuần 2 buổi, mỗi buổi 45 phút.','Plan this course over 2 weeks with two 45-minute sessions each week.'))}>{lt('Soạn giáo án 2 tuần cho khóa này','Plan two weeks for this course')}</button> :
          <button type="button" className="planner-example" onClick={() => setDraft(example)}>{lt('Thử Stanford CS231n · Xuân 2017','Try Stanford CS231n · Spring 2017')}</button>}</>}
    </div>
    {error != null && <p className="planner-feedback" role="alert">{studyError(error,lt)}</p>}
    {pending && <div className="planner-feedback" role="status"><Loader2 size={14} className="study-spin"/> {lt('Đang đọc nguồn và soạn các buổi học…','Checking sources and planning sessions…')}</div>}
    <form className="planner-form" onSubmit={e => {e.preventDefault(); void send()}}>
      <textarea maxLength={5000} aria-label={lt('Yêu cầu soạn giáo án','Course plan request')} placeholder={plan ? lt('Bạn muốn chỉnh giáo án thế nào?','How would you like to revise this plan?') : lt('Soạn giáo án cho tôi…','Plan my course…')} value={draft} disabled={pending} onChange={e => setDraft(e.target.value)}
        onKeyDown={e => { if(e.key==='Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {e.preventDefault(); void send()} }}/>
      <button type="submit" disabled={!draft.trim() || pending || loading} aria-label={lt('Gửi yêu cầu soạn giáo án','Send course plan request')}><Send size={17}/></button>
    </form>
  </section>
}
