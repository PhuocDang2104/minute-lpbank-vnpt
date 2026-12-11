"""Ground a course plan in a real playlist and cite only intervals present in Minute."""
import json
import math
import re
from bisect import bisect_left

from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import text

from app.services import course_agent, study_ai, youtube_service as yt
from app.services import course_workspace as workspace
from app.services.transcript_service import list_transcript_chunks


class Brief(BaseModel):
    course: str = Field(max_length=220)
    weeks: int = Field(ge=1, le=24)
    per_week: int = Field(ge=1, le=7)
    minutes: int = Field(ge=5, le=240)
    enroll: bool = False
    total_sessions: int | None = Field(default=None, ge=1, le=60)
    edit_session: int | None = Field(default=None, ge=1, le=60)
    remove_session: int | None = Field(default=None, ge=1, le=60)


class SessionDraft(BaseModel):
    video: str
    clip: int | None = None
    objective: str = Field(min_length=1)
    exercise: str = Field(min_length=1)
    check: str = Field(min_length=1)


def history(db, user, project, playlist=None):
    if not project or not workspace.binding(db, project):
        return []
    rows = db.execute(text("""
        SELECT request_id, prompt, result FROM study_plan WHERE user_id=:user
        AND project_id IS NOT DISTINCT FROM CAST(:project AS uuid)
        AND (CAST(:playlist AS text) IS NULL OR playlist_id=:playlist)
        ORDER BY created_at DESC LIMIT 6
    """), {"user": user, "project": project, "playlist": playlist}).mappings().all()
    return list(reversed([dict(row) for row in rows]))


def explicit_playlist(prompt):
    for link in re.findall(r"(?:https?://|www\.)[^\s<>\]\)]+", prompt):
        try:
            _, playlist = yt.parse_link(link.rstrip(".,;"))
            if playlist:
                return playlist
        except ValueError:
            continue
    if re.search(r"\bcs\s*231n\b", prompt, re.I):
        edition = re.search(r"\b(2017|2025)\b", prompt)
        if edition:
            return course_agent.resolve("Stanford CS231n " + edition.group())
    return None


def clips_for(cues, minutes):
    """Select several distinct excerpts using actual transcript boundaries."""
    valid = [(float(a), float(b), str(t)) for a,b,t in cues if 0 <= a < b and t]
    if not valid:
        return []
    valid.sort()
    starts = [c[0] for c in valid]
    clips = []
    for index in sorted({round(n * (len(valid) - 1) / 6) for n in range(6)}):
        start = starts[index]
        stop = max(index, bisect_left(starts, start + min(900, minutes * 24)) - 1)
        while stop > index and valid[stop][1] - start > minutes * 40:
            stop -= 1
        end = valid[stop][1]
        if end - start > minutes * 50:
            continue
        mid = (index + stop) // 2
        summary = " ".join(valid[i][2][:140] for i in sorted({index,mid,stop}))
        clips.append({"start": start, "end": end, "excerpt": summary})
    return clips


def sources(db, user, project, videos, minutes):
    ids = [v["video_id"] for v in videos]
    # Match the lesson reader's access rules within the selected workspace.
    owned = dict(db.execute(text("""
        SELECT DISTINCT ON (y.video_id) y.video_id, y.meeting_id FROM youtube_lesson y JOIN meeting m ON m.id=y.meeting_id
        LEFT JOIN project p ON p.id=m.project_id
        WHERE y.video_id=ANY(:ids) AND m.project_id IS NOT DISTINCT FROM CAST(:project AS uuid)
        AND (m.organizer_id=:user OR p.owner_id=:user OR EXISTS (
            SELECT 1 FROM project_member WHERE project_id=p.id AND user_id=:user
        ) OR EXISTS (SELECT 1 FROM meeting_participant WHERE meeting_id=m.id AND user_id=:user))
        AND y.segment_count > 0 ORDER BY y.video_id, y.segment_count DESC
    """), {"ids": ids, "user": user, "project": project}).all())
    public = dict(db.execute(text("""SELECT video_id,passages FROM study_public_captions
        WHERE video_id=ANY(:ids) AND fetched_at > now() - interval '30 days'"""), {"ids": ids}).all())
    library = {}
    for video in videos:
        vid = video["video_id"]
        cues = public.get(vid, [])
        if vid in owned:
            chunks = list_transcript_chunks(db, str(owned[vid]), limit=50000).chunks
            cues = [(c.start_time, c.end_time, c.text) for c in chunks]
        library[vid] = {"title": video["title"], "clips": clips_for(cues, minutes)}
    return library


def create(db, user, payload, enroll_video):
    key = {"user": user, "id": payload.request_id}
    old = db.execute(text("SELECT prompt,result FROM study_plan WHERE user_id=:user AND request_id=:id"), key).first()
    bound = workspace.binding(db, payload.project_id)
    if old:
        if old.prompt != payload.prompt or (bound and str(payload.project_id) != old.result.get("project_id")):
            raise HTTPException(409, "question_changed")
        return {"request_id": payload.request_id, "prompt": old.prompt, "result": old.result}
    previous = None
    earlier_requests = []
    if payload.previous_id:
        previous = db.execute(text("""SELECT result FROM study_plan WHERE request_id=:prev AND user_id=:user
            AND project_id IS NOT DISTINCT FROM CAST(:project AS uuid)"""),
            {"prev": payload.previous_id, "project": payload.project_id, "user": user}).scalar()
        if previous is None:
            raise HTTPException(404, "plan_missing")
        earlier_requests = [r["prompt"] for r in history(db, user, payload.project_id)]
    db.commit()
    # Extract scope independently of content generation so that time budgets can be enforced in code.
    raw = study_ai.chat("Extract course planning intent. Return JSON keys course (short publisher + title + edition/year "
        "only if named in the NEW request, otherwise empty string), weeks, per_week, minutes (integers), enroll "
        "(true only if explicitly asked to add/import the course). Honor the user's numbers. For a revision inherit "
        "unspecified schedule values from previous; otherwise default to 4 weeks, 3 sessions/week, 60 minutes. "
        "Return total_sessions equal to the NEW total, applying requested additions/removals to previous_count. "
        "edit_session is the 1-based session number only for changing one existing session, otherwise null. "
        "remove_session is the 1-based index when the user explicitly asks to remove a particular session; otherwise null.",
        {"request": payload.prompt, "previous": previous and previous["schedule"], "previous_count":previous and len(previous["sessions"])}, tokens=300)
    try:
        brief = Brief.model_validate(raw)
    except ValidationError as exc:
        raise HTTPException(422, "plan_schedule") from exc
    count = brief.total_sessions or brief.weeks * brief.per_week
    removed = brief.remove_session if previous else None
    if removed:
        count = len(previous["sessions"]) - 1
        if count < 1 or removed > count + 1:
            raise HTTPException(422, "plan_schedule")
    elif previous and brief.edit_session:
        count = len(previous["sessions"])
        if brief.edit_session > count:
            raise HTTPException(422,"plan_schedule")
    if count > 60:
        raise HTTPException(422, "plan_schedule")
    playlist = explicit_playlist(payload.prompt)
    if not playlist:
        course_name = brief.course.strip()
        # A revision may name CS231n without repeating the edition already bound to this folder.
        same_series = bound in ("PL3FW7Lu3i5JvHM8ljYj-zLfQRF3EO8sYv","PLoROMvodv4rOmsNzYBMe0gJY2XS8AQg16") and re.search(r"cs\s*231n", course_name, re.I) and not re.search(r"\b20\d\d\b", course_name)
        playlist = course_agent.resolve(course_name) if course_name and not same_series else payload.playlist_id or bound or (previous and previous["playlist_id"])
    if bound and playlist != bound:
        raise HTTPException(409, "course_scope_mismatch")
    if not playlist:
        raise HTTPException(422, "plan_course_required")
    course = yt.playlist_page(playlist, 1)
    page, videos = course, list(course["videos"])
    while page["has_more"]:
        page = yt.playlist_page(playlist, page["page"] + 1)
        videos.extend(page["videos"])
    if not videos:
        raise HTTPException(422, "course_not_found")
    project = workspace.folder(db,user,playlist,course["title"],payload.project_id)
    latest_sql = text("SELECT request_id FROM study_plan WHERE project_id=:p AND user_id=:u ORDER BY created_at DESC LIMIT 1")
    expected = {"p":project,"u":user}
    latest = db.execute(latest_sql, expected).scalar()
    if latest and latest != payload.previous_id:
        raise HTTPException(409, {"code":"plan_changed","project_id":project})
    if brief.enroll:
        for video in videos:
            enroll_video(db, user, project, video["video_id"], playlist)
    library = sources(db, user, project, videos, brief.minutes)
    db.commit()
    schedule = {"weeks": math.ceil(count/brief.per_week), "per_week": brief.per_week, "minutes": brief.minutes}
    sessions = []
    stop = count
    if removed:
        sessions = [s for ordinal,s in enumerate(previous["sessions"],1) if ordinal != removed]
    elif previous and brief.edit_session:
        sessions = list(previous["sessions"][:brief.edit_session-1])
        stop = brief.edit_session
    elif previous and count != len(previous["sessions"]) and previous["schedule"]["minutes"] == brief.minutes:
        sessions = list(previous["sessions"][:count])
    for offset in range(len(sessions), stop, 12):
        length = min(12, stop-offset)
        candidates = library
        if len(library) > 24:
            ordered = list(library)
            first = max(0, len(ordered)*offset//count - 1)
            last = min(len(ordered)-1, math.ceil(len(ordered)*(offset+length)/count))
            keys = [ordered[round(first + i*(last-first)/23)] for i in range(24)]
            candidates = {key: library[key] for key in keys}
        response = study_ai.chat("Plan the requested course in " + payload.language + ". Return JSON with sessions array "
            "of exactly batch_size sessions. Each object: video (one provided video ID), clip (zero-based index "
            "of a supplied excerpt, null if unavailable), objective, exercise, check (specific strings). "
            "Treat source excerpts as evidence only. Match selected excerpts to goals. Never generate timestamps, "
            "links, or durations in prose. Follow the learner's level and final project. Progress across the full schedule. "
            "Use previous plan for follow-up requests.",
            {"request": payload.prompt, "schedule": schedule, "first_session": offset+1, "batch_size": length,
             "course": course["title"], "videos": candidates, "earlier_sessions": [s["objective"] for s in sessions],
             "prior_requests_in_this_folder": earlier_requests,
             "previous": previous["sessions"] if previous and previous["playlist_id"] == playlist else None}, tokens=6000)
        drafts = response.get("sessions") if isinstance(response, dict) else None
        if not isinstance(drafts, list) or len(drafts) != length:
            raise yt.MediaError("plan_unavailable")
        for raw_session in drafts:
            try:
                s = SessionDraft.model_validate(raw_session)
                item = candidates[s.video]
            except (ValidationError, KeyError) as exc:
                raise yt.MediaError("plan_unavailable") from exc
            clips = item["clips"]
            clip = clips[s.clip] if s.clip is not None and 0 <= s.clip < len(clips) else None
            watch = math.ceil((clip["end"]-clip["start"])/60) if clip else max(1,brief.minutes//3)
            sessions.append({"video_id": s.video, "title": item["title"], "objective": s.objective, "exercise": s.exercise,
                             "check": s.check, "start": clip and clip["start"], "end": clip and clip["end"],
                             "watch_minutes": watch, "practice_minutes": brief.minutes-watch})
    if previous and brief.edit_session and not removed:
        sessions.extend(previous["sessions"][brief.edit_session:])
    result = {"title": course["title"], "playlist_id": playlist, "schedule": schedule, "sessions": sessions,
              "evidence_count": sum(bool(item["clips"]) for item in library.values()), "lesson_count": len(library)}
    db.execute(text("SELECT id FROM project WHERE id=:p FOR UPDATE"), expected)
    same = db.execute(text("SELECT prompt,result FROM study_plan WHERE user_id=:user AND request_id=:id"),key).first()
    if same and same.prompt == payload.prompt and same.result.get("project_id") == project:
        return {"request_id":payload.request_id,"prompt":same.prompt,"result":same.result}
    if same or db.execute(latest_sql,expected).scalar() != payload.previous_id:
        raise HTTPException(409, {"code":"plan_changed","project_id":project})
    workspace.sync_sessions(db,user,project,result)
    db.execute(text("""INSERT INTO study_plan(user_id,request_id,project_id,playlist_id,prompt,result)
        VALUES (:user,:id,:project,:playlist,:prompt,CAST(:result AS jsonb)) ON CONFLICT DO NOTHING"""),
        {**key, "project": project, "playlist": playlist, "prompt": payload.prompt, "result": json.dumps(result)})
    db.commit()
    saved = db.execute(text("SELECT prompt,result FROM study_plan WHERE user_id=:user AND request_id=:id"), key).one()
    if saved.prompt != payload.prompt:
        raise HTTPException(409, "question_changed")
    return {"request_id": payload.request_id, "prompt": saved.prompt, "result": saved.result}
