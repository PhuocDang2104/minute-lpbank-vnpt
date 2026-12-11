from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.security import get_current_user_id
from app.db.session import get_db
from app.schemas.meeting import MeetingCreate
from app.services import lesson_chat, meeting_service, transcript_service, youtube_service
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


def _lesson(db, meeting_id, user):
    row = db.execute(text("""
        SELECT y.*, m.title, m.project_id, p.name AS project_name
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
    try:
        video, playlist = youtube_service.parse_link(payload.url)
    except ValueError:
        raise HTTPException(422, "invalid_youtube_link")
    if not video:
        try:
            return youtube_service.playlist_page(playlist, payload.page)
        except youtube_service.MediaError as exc:
            raise HTTPException(422, exc.code)
    project = str(payload.project_id) if payload.project_id else None
    if project and not db.execute(text("""
        SELECT 1 FROM project p WHERE p.id=:id AND (
          p.owner_id=:user OR EXISTS (SELECT 1 FROM project_member WHERE project_id=p.id AND user_id=:user)
          OR (p.owner_id IS NULL AND NOT EXISTS (SELECT 1 FROM project_member WHERE project_id=p.id))
        )
    """), {"id": project, "user": user}).scalar():
        raise HTTPException(403, "project_access")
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


@router.get("/{meeting_id}")
def get_lesson(meeting_id: UUID, user: str = Depends(get_current_user_id), db: Session = Depends(get_db)):
    return _lesson(db, meeting_id, user)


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
def get_chat(meeting_id: UUID, user: str = Depends(get_current_user_id), db: Session = Depends(get_db)):
    _lesson(db, meeting_id, user)
    return lesson_chat.history(db, meeting_id, user)


@router.post("/{meeting_id}/chat")
def ask(meeting_id: UUID, payload: Question, user: str = Depends(get_current_user_id), db: Session = Depends(get_db)):
    _lesson(db, meeting_id, user)
    if not payload.question.strip():
        raise HTTPException(422, "empty_question")
    return lesson_chat.answer(db, meeting_id, user, payload.question.strip(), payload.language, payload.request_id)
