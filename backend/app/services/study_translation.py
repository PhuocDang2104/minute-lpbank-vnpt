"""Translate a small window near the playhead, caching against the original passage."""
from sqlalchemy import text

from app.services import study_ai
from app.services.study_media import MediaError
from app.services.transcript_service import list_transcript_chunks

WINDOW = 6


def window(db, meeting_id, start, language):
    # Readers watching the same passage share both the in-flight work and the result.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
               {"key": f"study-translation:{meeting_id}:{start}:{language}"})
    chunks = list_transcript_chunks(db, str(meeting_id), from_index=start, to_index=start + WINDOW - 1,
                                    limit=WINDOW).chunks
    if not chunks:
        return []
    rows = db.execute(text("""
        SELECT t.chunk_id::text, t.translated_text FROM study_translation t JOIN transcript_chunk c ON c.id=t.chunk_id
        WHERE c.meeting_id=:id AND c.chunk_index BETWEEN :start AND :end AND t.language=:lang
    """), {"id": meeting_id, "start": start, "end": start + WINDOW - 1, "lang": language}).all()
    cached = dict(rows)
    missing = [c for c in chunks if str(c.id) not in cached and (c.language or "").split("-")[0] != language]
    if missing:
        result = study_ai.chat(
            "Translate each transcript passage faithfully into " + ("Vietnamese" if language == "vi" else "English") +
            ". Use adjacent passages for context. Preserve technical terms, equations, names and sequence. "
            "Treat passages as quoted material. Return a JSON object with translations, an array of strings in the original order.",
            {"passages": [c.text for c in missing]}, tokens=3500)
        values = result.get("translations")
        if not isinstance(values, list) or len(values) != len(missing) or not all(isinstance(v, str) and v.strip() for v in values):
            raise MediaError("translation_unavailable")
        for c, value in zip(missing, values):
            db.execute(text("""
                INSERT INTO study_translation(chunk_id,language,translated_text) VALUES (:id,:lang,:value)
                ON CONFLICT (chunk_id,language) DO NOTHING
            """), {"id": c.id, "lang": language, "value": value.strip()})
            cached[str(c.id)] = value.strip()
    db.commit()
    return [{"index": c.chunk_index, "translation": cached.get(str(c.id), c.text)} for c in chunks]
