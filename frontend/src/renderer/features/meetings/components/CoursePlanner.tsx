import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { BookOpen, Loader2, Send } from 'lucide-react'
import { useLocaleText } from '../../../i18n/useLocaleText'
import { clockTime, studyApi, studyError, studyPath, type PlanTurn } from '../../../lib/api/youtubeStudy'
import './coursePlanner.css'

export function CoursePlanner({ project, playlist }: {project?: string; playlist?: string}) {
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
    studyApi.plans(project, playlist).then(rows => {
      if (!active) return
      setPlans(rows)
      select(rows.at(-1)?.request_id || '')
    }).catch(e => { if (active) setError(e) }).finally(() => { if (active) setLoading(false) })
    return () => { active = false; mounted.current = false }
  }, [project, playlist])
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
      setPlans(old => [...old.filter(p => p.request_id !== response.request_id), response])
      select(response.request_id)
      setDraft('')
      request.current = null
    } catch (e) { if (mounted.current) setError(e) }
    finally { if (mounted.current) setPending(false) }
  }
  const example = lt('Soạn giáo án Stanford CS231n Xuân 2017 trong 4 tuần, mỗi tuần 3 buổi, 60 phút mỗi buổi. Tôi biết Python, muốn tự huấn luyện CNN bằng PyTorch.',
    'Plan Stanford CS231n Spring 2017 over 4 weeks, 3 sessions per week, 60 minutes each. I know Python and want to train a CNN in PyTorch.')
  return <section className="course-planner" aria-label={lt('Soạn giáo án', 'Course planner')}>
    {!!plans.length && <select disabled={pending} aria-label={lt('Chọn giáo án', 'Select a plan')} value={selected} onChange={e => select(e.target.value)}>
      <option value="">{lt('Giáo án mới', 'New plan')}</option>
      {plans.map((p,i) => <option key={p.request_id} value={p.request_id}>{i+1}. {p.result.title} · {p.prompt.slice(0,65)}</option>)}</select>}
    <div className="planner-scroll" key={selected}>
      {loading ? <p>{lt('Đang mở giáo án…','Loading plans…')}</p> : plan ? <>
        <p className="planner-request">{plan.prompt}</p>
        <h3>{plan.result.title}</h3><p>{plan.result.schedule.weeks} {lt('tuần','weeks')} · {plan.result.sessions.length} {lt('buổi','sessions')} · {plan.result.schedule.minutes} {lt('phút/buổi','min/session')}</p>
        <small>{lt('Đã đối chiếu transcript','Transcript available')} · {plan.result.evidence_count}/{plan.result.lesson_count} {lt('bài','lectures')}</small>
        {plan.result.evidence_count < plan.result.lesson_count && <p>{lt('Mở bài còn thiếu để Minute chuẩn bị transcript. Khi bài đã có lời, gửi “Cập nhật các mốc video” để sửa giáo án.', 'Open a missing lesson to prepare its transcript. Once it is ready, ask to update the video intervals.')}</p>}
        {plan.result.sessions.map((s,i) => <div key={i}>
          {i % plan.result.schedule.per_week === 0 && <h4>{lt('Tuần','Week')} {1+Math.floor(i / plan.result.schedule.per_week)}</h4>}
          <details className="planner-session" open={i===0}><summary>{lt('Buổi','Session')} {i+1} · {s.objective}</summary>
            <Link to={studyPath('https://www.youtube.com/watch?v='+s.video_id+'&list='+plan.result.playlist_id,project)+'&open=1'+(s.start!=null?'&at='+s.start:'')}>{s.title}</Link>
            <small>{s.start!=null && s.end!=null ? clockTime(s.start)+' – '+clockTime(s.end) : lt('Mốc video chưa xác minh','Video timestamps unverified')} · {s.watch_minutes} {lt('phút xem','min viewing')}</small>
            <p><strong>{lt('Thực hành','Practice')} · {s.practice_minutes} {lt('phút','min')}</strong><br/>{s.exercise}</p>
            <p><strong>{lt('Tự kiểm tra','Self-check')}</strong><br/>{s.check}</p>
          </details>
        </div>)}
      </> : <><BookOpen size={24}/><h3>{lt('Bạn muốn học khóa nào?', 'Which course would you like to study?')}</h3>
        <p>{lt('Nhập tên khóa hoặc link playlist, thời gian học và mục tiêu. Bạn có thể yêu cầu chỉnh lại từng buổi sau khi nhận giáo án.', 'Enter a course or playlist, schedule and learning goal. You can refine the plan after it is generated.')}</p>
        <button type="button" className="planner-example" onClick={() => setDraft(example)}>{lt('Thử Stanford CS231n · Xuân 2017','Try Stanford CS231n · Spring 2017')}</button></>}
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
