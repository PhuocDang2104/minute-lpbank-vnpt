import api, { ApiError } from '../apiClient'
import { API_URL } from '../../config/env'

export interface Lesson {
  folder_playlist_id?: string | null
  course_folder?: boolean
  planned_session?: PlannedSession
  meeting_id: string
  video_id: string
  playlist_id: string | null
  title: string
  author: string | null
  project_id: string | null
  project_name: string | null
  embeddable: boolean | null
  playback_query?: string | null
  can_attach?: boolean
  duration_seconds: number | null
  status: 'queued' | 'processing' | 'failed' | 'ready'
  processed_seconds: number
  segment_count: number
  source: 'captions' | 'automatic' | 'whisper' | 'openai_asr' | null
  language: string | null
  error_code: string | null
}

export interface Segment { index: number; start: number; end: number; text: string }
export interface Turn { id: string; role: 'assistant' | 'user'; content: string; citations: { index: number; seconds: number | null; kind?: string; lesson_id?: string }[] }
export interface Playlist {
  project_id?: string
  prepared?: boolean
  prepared_count?: number
  kind: 'playlist'
  playlist_id: string
  title: string
  videos: { video_id: string; title: string; duration_seconds: number | null }[]
  page: number
  has_more: boolean
}

const root = '/study/youtube'
export interface PlannedSession {
  stage?: string
  source_playlist?: string
  session_id?: string
  video_id: string; title: string; objective: string; exercise: string; check: string
  start: number | null; end: number | null; watch_minutes: number; practice_minutes: number
}
export interface PlanTurn {
  request_id: string; prompt: string
  result: { title: string; project_id: string; playlist_id: string; schedule: { weeks: number; per_week: number; minutes: number };
    assumptions?: string[]; stages?: string[]; sources?: {playlist_id: string; title: string; channel?: string}[]
    milestones?: {stage:string; skill:string; pass_check:string}[]
    evidence_count: number; lesson_count: number; sessions: PlannedSession[] }
}
export interface PlanClarification { kind:'clarification'; request_id:string; prompt:string; question:string }
export type TimedWord = [string, number, number]
export interface CourseFolder { project_id:string; title:string; playlist_id:string; sessions:number; lectures:number }
export const folderPath = (id: string) => '/app/study?project='+encodeURIComponent(id)+'&mode=course'
export const studyApi = {
  courses: () => api.get<CourseFolder[]>(root+'/courses'),
  openSession: (id:string) => api.post<{meeting_id:string;session_id:string;at:number|null}>(root+'/sessions/'+id+'/open'),
  words: (id: string) => api.get<TimedWord[]>(root + '/' + id + '/word-timings'),
  plans: (project?: string, playlist?: string) => api.get<PlanTurn[]>(root + '/planner', { project_id: project, playlist_id: playlist }),
  plan: (prompt: string, language: string, requestId: string, project?: string, playlist?: string, previous?: string, reply?: string) =>
    api.post<PlanTurn | PlanClarification>(root + '/planner', { prompt, language, request_id: requestId, project_id: project, playlist_id: playlist, previous_id: previous, clarification_answer:reply }),
  open: (url: string, project?: string | null, page = 1) =>
    api.post<Playlist | { kind: 'lesson'; meeting_id: string }>(root, { url, project_id: project || null, page }),
  get: (id: string,unit?:string) => api.get<Lesson>(root + '/' + id,{session_id:unit}),
  transcript: (id: string, after = -1) => api.get<Segment[]>(root + '/' + id + '/transcript', { after }),
  history: (id: string, session?:string) => api.get<Turn[]>(root + '/' + id + '/chat',{session_id:session}),
  ask: (id: string, question: string, language: string, requestId: string, seconds: number | null, frame?: string, session?:string) =>
    api.post<{ messages: Turn[] }>(root + '/' + id + '/chat', { question, language, request_id: requestId, seconds, frame, session_id:session }),
  translations: (id: string, start: number, language: string) =>
    api.post<{ index: number; translation: string }[]>(root + '/' + id + '/translations', { start, language }),
  playback: (id: string, query: string) => API_URL + '/api/v1' + root + '/' + id + '/recording?' + query,
  attach: (id: string, file: File) => {
    const data = new FormData()
    data.append('file', file)
    return api.post<Lesson>(root + '/' + id + '/recording', data)
  },
  retry: (id: string) => api.post<Lesson>(root + '/' + id + '/retry'),
}

export const stanfordPlaylist = 'https://www.youtube.com/playlist?list=PLoROMvodv4rOmsNzYBMe0gJY2XS8AQg16'
export function studyPath(url = '', project = '') {
  const query = new URLSearchParams()
  if (url) query.set('url', url)
  if (project) query.set('project', project)
  return '/app/study' + (query.size ? '?' + query.toString() : '')
}
export const lessonPath = (id: string) => '/app/meetings/' + id + '/study'
export function clockTime(seconds: number) {
  const s = Math.max(0, Math.floor(seconds))
  const pair = (n: number) => String(n).padStart(2, '0')
  return (s >= 3600 ? Math.floor(s / 3600) + ':' + pair(Math.floor(s / 60) % 60) : Math.floor(s / 60)) + ':' + pair(s % 60)
}

type Localize = (vi: string, en: string) => string
export function studyError(error: unknown, lt: Localize) {
  const code = error instanceof ApiError ? (error.data as { detail?: string })?.detail : error
  switch (code) {
    case 'player_not_ready': return lt('Trình phát đang mở video. Khi thấy hình, hãy gửi lại câu hỏi.', 'The video is loading. Send your question when the picture appears.')
    case 'plan_changed': return lt('Giáo án đã được cập nhật. Hãy xem bản mới trước khi gửi lại yêu cầu.', 'The plan has changed. Review the latest version before retrying.')
    case 'frame_required': return lt('Minute chưa lấy được hình ở mốc này. Chọn một mốc, chia sẻ tab đang phát hoặc đính kèm ảnh slide rồi gửi lại.', 'A frame is unavailable at this time. Select a timestamp, share the playing tab, or attach a slide image and send again.')
    case 'frame_unclear': return lt('Chữ trong khung hình chưa đủ rõ. Dừng video ở slide hoặc đính kèm ảnh rõ hơn.', 'The frame is unclear. Pause on the slide or attach a clearer image.')
    case 'transcript_at_playhead_pending': return lt('ASR chưa tới đoạn đang xem. Bạn có thể hỏi về hình hoặc chờ lời của đoạn này.', 'ASR has not reached this moment. Ask about the frame or wait for this passage.')
    case 'course_scope_mismatch': return lt('Khóa này thuộc một thư mục khác. Mở khóa từ trang Học tập.', 'This course belongs to another folder. Open it from Learning.')
    case 'plan_course_required': return lt('Bạn muốn học chủ đề nào?', 'What would you like to learn?')
    case 'plan_schedule': return lt('Chọn tối đa 60 buổi, mỗi buổi từ 5 đến 240 phút.', 'Choose up to 60 sessions of 5–240 minutes each.')
    case 'plan_unavailable': return lt('Chưa tạo đủ các buổi. Hãy gửi lại yêu cầu.', 'The plan was incomplete. Please retry.')
    case 'course_not_found': return lt('Chưa tìm thấy playlist công khai phù hợp trên YouTube. Bạn có thể đổi từ khóa hoặc gửi nguồn mình thích.', 'No suitable public YouTube playlist was found. Try different keywords or share a preferred source.')
    case 'playback_failed': return lt('Trình phát chưa mở được bản ghi. Chọn Tải lại để lấy lại quyền phát.', 'The recording could not play. Reload to refresh playback access.')
    case 'openai_unconfigured': case 'openai_unavailable': case 'translation_unavailable':
      return lt('OpenAI chưa xử lý được đoạn này. Vui lòng thử lại.', 'OpenAI could not process this passage. Please try again.')
    case 'recording_too_large': return lt('Chọn tệp tối đa 512 MiB.', 'Choose a file up to 512 MiB.')
    case 'invalid_recording': return lt('Chọn video MP4 H.264 có âm thanh.', 'Choose an H.264 MP4 with audio.')
    case 'recording_duration_mismatch': return lt('Thời lượng tệp khác video YouTube. Hãy chọn bản gốc cùng phiên bản.', 'The duration differs from the YouTube video. Choose the matching original.')
    case 'recording_busy': return lt('Cloud đang xử lý bài này. Thử gắn bản gốc sau khi xử lý xong.', 'Try attaching the original after processing finishes.')
    case 'recording_exists': return lt('Bài này đã có bản gốc. Tải lại để xem.', 'This lesson already has a recording. Reload to watch.')
    case 'invalid_youtube_link': return lt('Hãy dán liên kết đến một video hoặc playlist YouTube.', 'Enter a YouTube video or playlist link.')
    case 'project_access': return lt('Bạn chưa có quyền thêm bài học vào dự án này.', 'You do not have access to add lessons to this project.')
    case 'video_unavailable': case 'youtube_unavailable': case 'audio_unavailable':
      return lt('YouTube chưa cho Minute đọc nội dung này. Kiểm tra quyền xem hoặc thử lại.', 'YouTube could not provide this content. Check its availability or try again.')
    case 'live_video': return lt('Video đang phát trực tiếp. Bạn có thể nhập lại khi bản ghi được công bố.', 'This stream is live. Import it when the recording becomes available.')
    case 'no_speech': return lt('Không tìm thấy lời nói trong video này.', 'No speech was found in this video.')
    case 'tutor_unavailable': return lt('Trợ giảng chưa trả lời được. Bạn có thể gửi lại câu hỏi.', 'The tutor could not answer. You can send your question again.')
    case 'lesson_not_found': return lt('Phiên học không tồn tại hoặc bạn chưa có quyền truy cập.', 'This lesson is missing or you do not have access.')
    case 'transcript_pending': return lt('Đang chờ đoạn transcript đầu tiên.', 'Waiting for the first transcript passage.')
    default: return lt('Chưa hoàn tất được yêu cầu. Vui lòng thử lại.', 'The request could not be completed. Please try again.')
  }
}
