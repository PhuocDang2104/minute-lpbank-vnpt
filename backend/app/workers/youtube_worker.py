"""Process durable lesson jobs outside the HTTP request pool."""
import logging
import json
from contextlib import contextmanager
from threading import Event, Thread

import requests
from sqlalchemy import text
from sqlalchemy.orm import Session
from youtube_transcript_api import YouTubeTranscriptApiException

from app.db.session import engine
from app.schemas.transcript import TranscriptChunkCreate
from app.services import youtube_service as youtube
from app.services import study_ai, study_media
from app.services.transcript_service import create_batch_transcript_chunks

logger = logging.getLogger(__name__)
wake = Event()


def _save(db, job, cues, language, source, seconds, *, ready=False):
    start = job["segment_count"]
    chunks = [TranscriptChunkCreate(meeting_id=str(job["meeting_id"]), chunk_index=start + i,
                                    start_time=c.start, end_time=c.end, text=c.text, language=language)
              for i, c in enumerate(cues)]
    create_batch_transcript_chunks(db, str(job["meeting_id"]), chunks, commit=False)
    count = start + len(chunks)
    db.execute(text("""
        UPDATE youtube_lesson SET source=:source, language=:lang, segment_count=:count,
            processed_seconds=:seconds, status=:status WHERE meeting_id=:id
    """), {"id": job["meeting_id"], "source": source, "lang": language, "count": count,
           "seconds": seconds, "status": "ready" if ready else "processing"})
    db.commit()
    job.update(segment_count=count, processed_seconds=seconds)


def _process(db, job):
    video = job["video_id"]
    # A supplied master remains playable and transcribable when the publisher is offline.
    meta = {} if job.get("media_id") else youtube.metadata(video)
    if meta:
        db.execute(text("""
            UPDATE youtube_lesson SET author=:author, duration_seconds=:duration, embeddable=:embeddable
            WHERE meeting_id=:id
        """), {**meta, "id": job["meeting_id"]})
        if meta.get("title"):
            db.execute(text("UPDATE meeting SET title=:title WHERE id=:id AND title=:placeholder"),
                       {"id": job["meeting_id"], "title": meta["title"], "placeholder": f"YouTube · {video}"})
        db.commit()
    if not job.get("media_id"):
        recording = youtube.fetch_recording(video)
        if recording:
            media_id, duration = recording
            db.execute(text("UPDATE youtube_lesson SET media_id=:media, duration_seconds=:duration WHERE meeting_id=:id"),
                       {"id": job["meeting_id"], "media": media_id, "duration": round(duration)})
            db.commit()
            job["media_id"] = media_id
    if not job["processed_seconds"] and not job.get("media_id"):
        cache = db.execute(text("""
            SELECT language, source, passages FROM study_public_captions
            WHERE video_id=:video AND fetched_at > now() - interval '30 days'
        """), {"video": video}).mappings().first() if meta.get("title") else None
        if cache:
            cues = [youtube.Cue(*item) for item in cache["passages"]]
            language, source = cache["language"], cache["source"]
        else:
            try:
                cues, language, source = youtube.captions(video)
            except (YouTubeTranscriptApiException, requests.RequestException):
                cues = []
            if cues:
                db.execute(text("""
                    INSERT INTO study_public_captions(video_id,language,source,passages) VALUES (:video,:lang,:source,CAST(:cues AS jsonb))
                    ON CONFLICT(video_id) DO UPDATE SET language=EXCLUDED.language,source=EXCLUDED.source,
                        passages=EXCLUDED.passages,fetched_at=now()
                """), {"video": video, "lang": language, "source": source,
                       "cues": json.dumps([[c.start, c.end, c.text] for c in cues])})
        if cues:
            _save(db, job, cues, language, source, max(c.end for c in cues), ready=True)
            return
    source = "openai_asr" if study_ai.enabled() else "whisper"
    db.execute(text("UPDATE youtube_lesson SET source=:source WHERE meeting_id=:id"),
               {"id": job["meeting_id"], "source": source})
    db.commit()
    language = job["language"]
    recording = study_media.path(job["media_id"]) if job.get("media_id") else None
    for cues, language, seconds in youtube.audio_batches(video, job["processed_seconds"], language, recording):
        _save(db, job, cues, language, source, seconds)
    if not job["segment_count"]:
        raise youtube.MediaError("no_speech")
    _save(db, job, [], language, source, job["processed_seconds"], ready=True)


def process_next():
    # A connection-scoped lock survives checkpoint commits and is released if this worker dies.
    with engine.connect() as connection, Session(bind=connection) as db:
        ids = db.execute(text("""
            SELECT meeting_id FROM youtube_lesson WHERE status IN ('queued','processing') ORDER BY created_at LIMIT 12
        """)).scalars().all()
        for meeting_id in ids:
            key = {"id": meeting_id, "lock": f"minute:youtube:{meeting_id}"}
            if not db.execute(text("SELECT pg_try_advisory_lock(hashtextextended(:lock, 0))"), key).scalar():
                continue
            try:
                row = db.execute(text("""
                    UPDATE youtube_lesson SET status='processing', error_code=NULL
                    WHERE meeting_id=:id AND status IN ('queued','processing') RETURNING *
                """), key).mappings().first()
                db.commit()
                if row:
                    _process(db, dict(row))
                    return True
            except Exception as exc:
                db.rollback()
                code = exc.code if isinstance(exc, youtube.MediaError) else "transcription_failed"
                logger.warning("Lesson %s failed: %s (%s)", meeting_id, code, type(exc).__name__)
                db.execute(text("UPDATE youtube_lesson SET status='failed', error_code=:code WHERE meeting_id=:id"),
                           {"id": meeting_id, "code": code})
                db.commit()
                return True
            finally:
                db.execute(text("SELECT pg_advisory_unlock(hashtextextended(:lock, 0))"), key)
                db.commit()
        return False


def _run(stop):
    while not stop.is_set():
        try:
            if process_next():
                continue
        except Exception as exc:
            logger.warning("YouTube lesson queue unavailable (%s)", type(exc).__name__)
            stop.wait(20)
        wake.wait(4)
        wake.clear()


@contextmanager
def lesson_workers():
    stop = Event()
    threads = [Thread(target=_run, args=(stop,), name=f"youtube-lesson-{i}", daemon=True) for i in range(2)]
    for thread in threads:
        thread.start()
    try:
        yield
    finally:
        stop.set()
        wake.set()
        for thread in threads:
            thread.join(timeout=1)
