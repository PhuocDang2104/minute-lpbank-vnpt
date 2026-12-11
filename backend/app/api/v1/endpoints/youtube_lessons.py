import hmac
import time
import requests
from datetime import date
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.security import get_current_user_id
from app.db.session import get_db
from app.schemas.meeting import MeetingCreate
from app.services import lesson_chat, meeting_service, transcript_service, youtube_service
from app.services import study_media, study_translation, course_agent, study_planner, course_workspace
from app.workers.youtube_worker import wake

router = APIRouter()


class ImportRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    project_id: UUID | None = None
    page: int = Field(default=1, ge=1, le=1000)


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    language: Literal["vi", "en"] = "vi"
    request_id: UUID | None = None
    session_id: UUID | None = None
    seconds: float | None = Field(default=None, ge=0, le=86400, allow_inf_nan=False)
    frame: str | None = Field(default=None, max_length=900000, pattern=r"^data:image/jpeg;base64,[A-Za-z0-9+/]+=*$")


class TranslationWindow(BaseModel):
    start: int = Field(ge=0, le=1000000)
    language: Literal["vi", "en"] = "vi"


class PlanRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=5000)
    clarification_answer: str | None = Field(default=None, min_length=1, max_length=1500)
    request_id: UUID
    previous_id: UUID | None = None
    project_id: UUID | None = None
    playlist_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{2,100}$")
    language: Literal["vi", "en"] = "vi"


def _lesson(db, meeting_id, user):
    row = db.execute(text("""
        SELECT y.*, m.title, m.project_id, m.organizer_id, p.name AS project_name
        FROM youtube_lesson y JOIN meeting m ON m.id=y.meeting_id LEFT JOIN project p ON p.id=m.project_id
        WHERE y.meeting_id=:id AND (
          m.organizer_id=:user OR p.owner_id=:user OR EXISTS (
            SELECT 1 FROM project_member WHERE project_id=m.project_id AND user_id=:user
          ) OR EXISTS (
            SELECT 1 FROM meeting_participant WHERE meeting_id=m.id AND user_id=:user
          )
        )
    """), {"id": meeting_id, "user": user}).mappings().first()
    if not row:
        raise HTTPException(404, "lesson_not_found")
    return dict(row)


@router.post("")
def import_link(payload: ImportRequest, user: str = Depends(get_current_user_id), db: Session = Depends(get_db)):
    request = payload.url.strip()
    _check_project(db,user,payload.project_id)
    if " " in request and "://" not in request and len(request) <= 400:
        try:
            playlist = course_agent.resolve(request)
            course = youtube_service.playlist_page(playlist, payload.page)
        except youtube_service.MediaError as exc:
            raise HTTPException(422, exc.code) from exc
        project = course_workspace.folder(db,user,playlist,course["title"],payload.project_id)
        course["project_id"] = project
        db.commit()
        batch = course
        total = 0
        while True:
            for item in batch["videos"]:
                opened = _import_video(db, user, project, item["video_id"], playlist)
                item["meeting_id"] = opened["meeting_id"]
            total += len(batch["videos"])
            if payload.page != 1 or not batch["has_more"]:
                break
            try:
                batch = youtube_service.playlist_page(playlist, batch["page"] + 1)
            except youtube_service.MediaError as exc:
                raise HTTPException(422, exc.code) from exc
        course["prepared_count"] = total
        course["prepared"] = True
        return course
    try:
        video, playlist = youtube_service.parse_link(payload.url)
    except ValueError:
        raise HTTPException(422, "invalid_youtube_link")
    if not video:
        try:
            page = youtube_service.playlist_page(playlist, payload.page)
            page["project_id"] = course_workspace.folder(db,user,playlist,page["title"],payload.project_id)
            db.commit()
            return page
        except youtube_service.MediaError as exc:
            raise HTTPException(422, exc.code)
    project = payload.project_id
    if playlist and not course_workspace.binding(db, project):
        try:
            course = youtube_service.playlist_page(playlist,1)
        except youtube_service.MediaError as exc:
            raise HTTPException(422,exc.code) from exc
        project = course_workspace.folder(db,user,playlist,course["title"],project)
    elif playlist and course_workspace.binding(db, project) != playlist:
        raise HTTPException(409, "course_scope_mismatch")
    return _import_video(db, user, project, video, playlist)


def _check_project(db, user, project):
    if project and not db.execute(text("""
        SELECT 1 FROM project p WHERE p.id=:id AND (
          p.owner_id=:user OR EXISTS (SELECT 1 FROM project_member WHERE project_id=p.id AND user_id=:user)
          OR (p.owner_id IS NULL AND NOT EXISTS (SELECT 1 FROM project_member WHERE project_id=p.id))
        )
    """), {"id": project, "user": user}).scalar():
        raise HTTPException(403, "project_access")


def _import_video(db, user, project_id, video, playlist):
    project = str(project_id) if project_id else None
    _check_project(db, user, project)
    # Reopening the same video in a folder returns the existing session, including after a retried POST.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
               {"key": f"lesson-import:{user}:{project}:{video}"})
    existing = db.execute(text("""
        SELECT m.id FROM youtube_lesson y JOIN meeting m ON m.id=y.meeting_id
        WHERE m.organizer_id=:user AND m.project_id IS NOT DISTINCT FROM CAST(:project AS uuid) AND y.video_id=:video
    """), {"user": user, "project": project, "video": video}).scalar()
    if existing:
        if playlist:
            db.execute(text("UPDATE youtube_lesson SET playlist_id=COALESCE(playlist_id,:list) WHERE meeting_id=:id"),
                       {"list": playlist, "id": existing})
        db.commit()
        return {"kind": "lesson", "meeting_id": existing}
    meeting = meeting_service.create_meeting(db, MeetingCreate(title=f"YouTube · {video}", meeting_type="study_session",
                                             organizer_id=user, project_id=project, session_date=date.today()), commit=False)
    db.execute(text("UPDATE meeting SET recording_url=:url, phase='in' WHERE id=:id"),
               {"url": youtube_service.watch_url(video), "id": meeting.id})
    db.execute(text("INSERT INTO youtube_lesson (meeting_id,video_id,playlist_id) VALUES (:id,:video,:playlist)"),
               {"id": meeting.id, "video": video, "playlist": playlist})
    db.commit()
    wake.set()
    return {"kind": "lesson", "meeting_id": meeting.id}


@router.get("/courses")
def courses(user: str = Depends(get_current_user_id), db: Session = Depends(get_db)):
    return course_workspace.library(db,user)


@router.post("/sessions/{session_id}/open")
def open_session(session_id: UUID, user: str = Depends(get_current_user_id), db: Session = Depends(get_db)):
    slot = course_workspace.session_context(db,user,session_id)
    opened = _import_video(db,user,slot["project_id"],slot["video_id"],slot["details"].get("source_playlist") or slot["playlist_id"])
    return {**opened,"session_id":session_id,"at":slot["details"].get("start")}


@router.post("/planner")
def plan(payload: PlanRequest, user: str = Depends(get_current_user_id), db: Session = Depends(get_db)):
    _check_project(db, user, payload.project_id)
    try:
        return study_planner.create(db, user, payload, _import_video)
    except study_media.MediaError as exc:
        raise HTTPException(503, exc.code) from exc


@router.get("/planner")
def plan_history(project_id: UUID | None = None, playlist_id: str | None = None, user: str = Depends(get_current_user_id),
                 db: Session = Depends(get_db)):
    _check_project(db, user, project_id)
    return study_planner.history(db, user, project_id, playlist_id)


@router.get("/{meeting_id}/word-timings")
def word_timings(meeting_id: UUID, user: str = Depends(get_current_user_id), db: Session = Depends(get_db)):
    lesson = _lesson(db, meeting_id, user)
    db.commit()
    try:
        return youtube_service.publisher_words(lesson["video_id"])
    except (ValueError, TypeError, requests.RequestException):
        return []


@router.get("/{meeting_id}")
def get_lesson(meeting_id: UUID, user: str = Depends(get_current_user_id), db: Session = Depends(get_db), session_id: UUID | None = None):
    row = _lesson(db, meeting_id, user)
    row["folder_playlist_id"] = course_workspace.binding(db,row["project_id"])
    row["course_folder"] = bool(row["folder_playlist_id"])
    if session_id:
        row["planned_session"] = course_workspace.session_context(db,user,session_id,row)["details"]
    row["can_attach"] = str(row.pop("organizer_id")) == str(user) and not row["media_id"]
    row["playback_query"] = study_media.playback_params(meeting_id, row["media_id"], user) if row["media_id"] else None
    return row


@router.post("/{meeting_id}/recording")
def attach_recording(meeting_id: UUID, file: UploadFile, user: str = Depends(get_current_user_id), db: Session = Depends(get_db)):
    row = _lesson(db, meeting_id, user)
    if str(row["organizer_id"]) != str(user):
        raise HTTPException(403, "project_access")
    if row["media_id"]:
        raise HTTPException(409, "recording_exists")
    if (file.size or 0) > study_media.MAX_BYTES:
        raise HTTPException(413, "recording_too_large")
    db.commit()
    media_id = uuid4()
    path = study_media.path(media_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    stored = False
    try:
        size = 0
        with path.open("xb") as dest:
            while data := file.file.read(1024 * 1024):
                size += len(data)
                if size > study_media.MAX_BYTES:
                    raise HTTPException(413, "recording_too_large")
                dest.write(data)
        seconds = study_media.duration(path)
        if row["duration_seconds"] and abs(row["duration_seconds"] - seconds) > 3:
            raise HTTPException(422, "recording_duration_mismatch")
        params = {"id": meeting_id, "media": media_id, "duration": round(seconds), "lock": f"minute:youtube:{meeting_id}"}
        if not db.execute(text("SELECT pg_try_advisory_xact_lock(hashtextextended(:lock,0))"), params).scalar():
            raise HTTPException(409, "recording_busy")
        changed = db.execute(text("""
            UPDATE youtube_lesson SET media_id=:media, duration_seconds=COALESCE(duration_seconds,:duration),
                status=CASE WHEN status='failed' THEN 'queued' ELSE status END, error_code=NULL
            WHERE meeting_id=:id AND media_id IS NULL
        """), params).rowcount
        if not changed:
            raise HTTPException(409, "recording_exists")
        db.commit()
        stored = True
        wake.set()
    finally:
        if not stored:
            path.unlink(missing_ok=True)
    return get_lesson(meeting_id, user, db)


@router.get("/{meeting_id}/recording")
def playback(meeting_id: UUID, user: UUID, expires: int, request: Request,
             sig: str = Query(pattern=r"^[0-9a-f]{64}$"), db: Session = Depends(get_db)):
    if expires < time.time():
        raise HTTPException(403)
    row = _lesson(db, meeting_id, str(user))
    media_id = row["media_id"]
    if not media_id or not hmac.compare_digest(study_media.ticket(meeting_id, media_id, user, expires), sig):
        raise HTTPException(403)
    path = study_media.path(media_id)
    if not path.is_file():
        raise HTTPException(404)
    db.commit()
    size = path.stat().st_size
    value = request.headers.get("range")
    start, end = study_media.byte_range(value, size)
    headers = {"Accept-Ranges": "bytes", "Content-Length": str(end - start + 1), "Cache-Control": "private, no-store"}
    if value:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return StreamingResponse(study_media.blocks(path, start, end), status_code=206 if value else 200,
                             media_type="video/mp4", headers=headers)


@router.post("/{meeting_id}/translations")
def translate(meeting_id: UUID, payload: TranslationWindow, user: str = Depends(get_current_user_id), db: Session = Depends(get_db)):
    _lesson(db, meeting_id, user)
    try:
        start = payload.start - payload.start % study_translation.WINDOW
        return study_translation.window(db, meeting_id, start, payload.language)
    except study_media.MediaError as exc:
        raise HTTPException(503, exc.code) from exc


@router.post("/{meeting_id}/retry")
def retry(meeting_id: UUID, user: str = Depends(get_current_user_id), db: Session = Depends(get_db)):
    _lesson(db, meeting_id, user)
    db.execute(text("UPDATE youtube_lesson SET status='queued', error_code=NULL WHERE meeting_id=:id AND status='failed'"),
               {"id": meeting_id})
    db.commit()
    wake.set()
    return _lesson(db, meeting_id, user)


@router.get("/{meeting_id}/transcript")
def transcript(meeting_id: UUID, after: int = Query(-1, ge=-1), user: str = Depends(get_current_user_id),
               db: Session = Depends(get_db)):
    _lesson(db, meeting_id, user)
    page = transcript_service.list_transcript_chunks(db, str(meeting_id), from_index=after + 1, limit=500)
    return [{"index": c.chunk_index, "start": c.start_time, "end": c.end_time, "text": c.text} for c in page.chunks]


@router.get("/{meeting_id}/chat")
def get_chat(meeting_id: UUID, session_id: UUID | None = None, user: str = Depends(get_current_user_id), db: Session = Depends(get_db)):
    lesson = _lesson(db, meeting_id, user)
    if session_id:
        course_workspace.session_context(db,user,session_id,lesson)
    return lesson_chat.history(db, meeting_id, user, session_id=session_id)


@router.post("/{meeting_id}/chat")
def ask(meeting_id: UUID, payload: Question, user: str = Depends(get_current_user_id), db: Session = Depends(get_db)):
    lesson = _lesson(db, meeting_id, user)
    slot = course_workspace.session_context(db,user,payload.session_id,lesson) if payload.session_id else None
    if not payload.question.strip():
        raise HTTPException(422, "empty_question")
    try:
        return lesson_chat.answer(db, meeting_id, user, payload.question.strip(), payload.language, payload.request_id,
                                  seconds=payload.seconds, frame=payload.frame, media_id=lesson["media_id"],
                                  session_id=payload.session_id, context={"video_id":lesson["video_id"],"lecture":lesson["title"],"workspace":lesson["project_name"],
                                  "transcript_processed_seconds":lesson["processed_seconds"],"transcript_status":lesson["status"],
                                  "study_session":slot["details"] if slot else None})
    except study_media.MediaError as exc:
        raise HTTPException(503, exc.code) from exc
