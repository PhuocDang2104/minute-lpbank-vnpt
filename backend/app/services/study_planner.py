"""Ground a course plan in a real playlist and cite only intervals present in Minute."""
import json
import math
import re
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import text

from app.services import course_agent, study_ai, youtube_service as yt
from app.services import course_workspace as workspace
from app.services.transcript_service import list_transcript_chunks


class Milestone(BaseModel):
    stage: str
    skill: str
    pass_check: str


class Brief(BaseModel):
    course: str = Field(max_length=220)
    goal: str = Field(default="", max_length=400)
    title: str = Field(default="", max_length=160)
    queries: list[str] = Field(default_factory=list, max_length=3)
    assumptions: list[str] = Field(default_factory=list, max_length=4)
    stages: list[str] = Field(default_factory=list, max_length=8)
    milestones: list[Milestone] = Field(default_factory=list, max_length=8)
    language: str = Field(default="", max_length=20)
    weeks: int = Field(ge=1, le=24)
    per_week: int = Field(ge=1, le=7)
    minutes: int = Field(ge=5, le=240)
    enroll: bool = False
    total_sessions: int | None = Field(default=None, ge=1, le=60)
    edit_session: int | None = Field(default=None, ge=1, le=60)
    remove_session: int | None = Field(default=None, ge=1, le=60)


class SessionDraft(BaseModel):
    video: str
    stage: str = ""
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


def requested_count(prompt, brief):
    """Honor unambiguous totals, including spoken numbers. Distinguish a weekly frequency."""
    words = dict(zip("một hai ba bốn năm sáu bảy tám chín mười".split(), range(1,11)))
    words.update(zip("one two three four five six seven eight nine ten".split(),range(1,11)))
    number = r"(\d+|" + "|".join(words) + r")"
    value = prompt.casefold()
    total = re.search(r"\b(?:tổng cộng|tổng số|gồm|đúng|chỉ|exactly|a total of)\s+" + number +
                      r"\s+(?:buổi|sessions?)\b", value)
    if total and not re.search(r"(?:thêm|bớt|bỏ|add|remove|mỗi tuần|per week)\s*$",value[:total.start()]):
        frequency = re.match(r"\s*(?:/|mỗi\s+tuần|một\s+tuần|a\s+week|per\s+week|each\s+week)", value[total.end():])
        if not frequency:
            token = total.group(1)
            return int(token) if token.isdigit() else words[token]
    return brief.total_sessions or brief.weeks * brief.per_week


def load_sources(selected, roadmap):
    sources, videos, origins = [], [], {}
    for hit in selected:
        pid = hit["playlist_id"]
        try:
            page = yt.playlist_page(pid, 1)
        except yt.MediaError:
            if len(selected)==1:
                raise
            continue
        items = list(page["videos"])
        title = page["title"]
        while not roadmap and page["has_more"]:
            page = yt.playlist_page(pid, page["page"] + 1)
            items.extend(page["videos"])
        if not items:
            continue
        if roadmap and len(items)>16:
            items = [items[round(i*(len(items)-1)/15)] for i in range(16)]
        sources.append({**hit,"title":title})
        for item in items:
            if item["video_id"] not in origins:
                origins[item["video_id"]] = pid
                videos.append(item)
    if not videos:
        raise HTTPException(422,"course_not_found")
    return videos, sources, origins


def draft_batch(instructions, inputs, count, candidates):
    aliases = {f"v{i}":video for i,video in enumerate(candidates,1)}
    inputs = {**inputs,"videos":{key:candidates[video] for key,video in aliases.items()}}
    fields = {
        "video":{"type":"string","enum":list(aliases)},
        "clip":{"type":["integer","null"]},
        **{k:{"type":"string"} for k in ("stage","objective","exercise","check")},
    }
    row_schema = {"type":"object","properties":fields,"required":list(fields),"additionalProperties":False}
    schema = {"name":"course_sessions","strict":True,"schema":{"type":"object","properties":{
        "sessions":{"type":"array","items":row_schema,"minItems":count,"maxItems":count}
    },"required":["sessions"],"additionalProperties":False}}
    for attempt in range(2):
        data = study_ai.plan(instructions,inputs,tokens=max(1400,count*550),schema=schema)
        try:
            rows = data.get("sessions") if isinstance(data,dict) else None
            if not isinstance(rows,list) or len(rows)!=count:
                raise ValueError(f"Return exactly {count} sessions.")
            drafts = [SessionDraft.model_validate(item) for item in rows]
            if any(d.video not in aliases for d in drafts):
                raise ValueError("Use exact video IDs from the supplied list.")
            for draft in drafts:
                draft.video = aliases[draft.video]
            return drafts
        except (ValidationError, ValueError) as exc:
            if attempt:
                raise yt.MediaError("plan_unavailable") from exc
            inputs = {**inputs, "correction":str(exc)[:400]}


def create(db, user, payload, enroll_video):
    reply = (payload.clarification_answer or "").strip()
    prompt = payload.prompt if not reply else payload.prompt + "\n\n" + reply
    key = {"user": user, "id": payload.request_id}
    old = db.execute(text("SELECT prompt,result FROM study_plan WHERE user_id=:user AND request_id=:id"), key).first()
    bound = workspace.binding(db, payload.project_id)
    if old:
        if old.prompt != prompt or (bound and str(payload.project_id) != old.result.get("project_id")):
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
    raw = study_ai.plan("Interpret natural learning goals, including indirect remarks, exams, skills or practical problems. "
        "Return JSON keys course (specific named course or series with publisher and edition only; empty for a topic or exam), "
        "goal (actionable subject; empty ONLY if there is no identifiable subject, task or learner outcome), "
        "title (short learner-facing course title), language (vi or en based on the learner's writing or explicit preference), "
        "queries (up to 3 short high-recall YouTube queries; for a multilevel goal search separately for foundations, a distinct core skill, and advanced applied work. "
        "For an exam cover listening and reading if relevant, including timed higher-level tasks), stages (ordered short subject-specific level names), "
        "milestones (one per stage: stage, skill as a concrete performance outcome, pass_check giving a specific task and success threshold), "
        "assumptions (up to 3 concise learner-facing defaults affecting the plan). Treat any scores as practice goals rather than official guarantees. "
        "Write title, stages and assumptions in the learner's language. An exam name or broad field suffices. Infer time and level. "
        "For 'I want to learn something' with no context set goal and course to empty, without guessing. "
        "For 'a TOEIC roadmap at home, level by level', course is empty and goal is TOEIC self-study. "
        "After clarification always pick a workable goal, even if the user delegates. "
        "For revisions populate course only for an explicitly named course. Return weeks, per_week, minutes (integers), enroll "
        "(true only if explicitly asked to add/import the course). Honor the user's numbers. For a revision inherit "
        "unspecified schedule values from previous; otherwise default to 4 weeks, 3 sessions/week, 60 minutes. "
        "Return total_sessions equal to the NEW total, applying requested additions/removals to previous_count. "
        "edit_session is the 1-based session number only for changing one existing session, otherwise null. "
        "remove_session is the 1-based index when the user explicitly asks to remove a particular session; otherwise null.",
        {"request": prompt, "clarified": bool(reply), "ui_language":payload.language, "folder_course": previous and previous["title"],
         "previous": previous and previous["schedule"], "previous_count":previous and len(previous["sessions"])}, tokens=1400)
    try:
        brief = Brief.model_validate(raw)
    except ValidationError as exc:
        raise HTTPException(422, "plan_schedule") from exc
    count = requested_count(prompt, brief)
    removed = brief.remove_session if previous else None
    if removed:
        count = len(previous["sessions"]) - 1
        if count < 1 or removed > count + 1:
            raise HTTPException(422, "plan_schedule")
    elif previous and brief.edit_session:
        count = len(previous["sessions"])
        if brief.edit_session > count:
            raise HTTPException(422,"plan_schedule")
    if not 1 <= count <= 60:
        raise HTTPException(422, "plan_schedule")
    language = brief.language if brief.language in ("vi","en") else payload.language
    named = brief.course.strip()
    playlist = explicit_playlist(prompt)
    if not playlist and named and bound:
        same_series = bound in ("PL3FW7Lu3i5JvHM8ljYj-zLfQRF3EO8sYv","PLoROMvodv4rOmsNzYBMe0gJY2XS8AQg16") and re.search(r"cs\s*231n", named, re.I) and not re.search(r"\b20\d\d\b", named)
        playlist = bound if same_series else course_agent.resolve(named)
    playlist = playlist or payload.playlist_id or bound or (course_agent.known_playlist(named) if named else None)
    if bound and playlist != bound:
        raise HTTPException(409, "course_scope_mismatch")
    if not playlist and not brief.goal.strip() and not named and not reply:
        question = ("Bạn muốn học chủ đề nào hoặc làm được việc gì sau khóa học?" if language=="vi"
                    else "What topic would you like to study, or what would you like to be able to do?")
        return {"kind":"clarification","request_id":payload.request_id,"prompt":payload.prompt,"question":question}
    roadmap = previous.get("roadmap", False) if previous else not playlist and not named
    if previous and previous.get("sources"):
        selected = previous["sources"]
    elif playlist:
        selected = [{"playlist_id": playlist}]
    else:
        goal = named or brief.goal.strip() or ("Kỹ năng tự học" if language=="vi" else "Learning how to learn")
        selected = course_agent.discover(prompt, brief.queries or [goal], named=bool(named))
    videos, source_list, video_sources = load_sources(selected, roadmap)
    playlist = source_list[0]["playlist_id"]
    title = previous["title"] if previous else (brief.title.strip() if roadmap else "") or source_list[0]["title"]
    roadmap_id = payload.request_id if roadmap and not bound else None
    project = workspace.folder(db,user,playlist,title,payload.project_id,roadmap_id=roadmap_id,persist=brief.enroll)
    latest_sql = text("SELECT request_id FROM study_plan WHERE project_id=:p AND user_id=:u ORDER BY created_at DESC LIMIT 1")
    expected = {"p":project,"u":user}
    latest = db.execute(latest_sql, expected).scalar()
    if latest and latest != payload.previous_id:
        raise HTTPException(409, {"code":"plan_changed","project_id":project})
    if brief.enroll:
        for video in videos:
            enroll_video(db, user, project, video["video_id"], video_sources[video["video_id"]])
    library = sources(db, user, project, videos, brief.minutes)
    db.commit()
    schedule = {"weeks": math.ceil(count/brief.per_week), "per_week": brief.per_week, "minutes": brief.minutes}
    stages = (previous or {}).get("stages") or brief.stages
    milestones = (previous or {}).get("milestones") or [m.model_dump() for m in brief.milestones]
    sessions = []
    stop = count
    if removed:
        sessions = [s for ordinal,s in enumerate(previous["sessions"],1) if ordinal != removed]
    elif previous and brief.edit_session:
        sessions = list(previous["sessions"][:brief.edit_session-1])
        stop = brief.edit_session
    elif previous and count != len(previous["sessions"]) and previous["schedule"]["minutes"] == brief.minutes:
        sessions = list(previous["sessions"][:count])
    batches = []
    for offset in range(len(sessions), stop, 5):
        length = min(5, stop-offset)
        candidates = library
        if not roadmap and len(library) > 24:
            ordered = list(library)
            first = max(0, len(ordered)*offset//count - 1)
            last = min(len(ordered)-1, math.ceil(len(ordered)*(offset+length)/count))
            keys = [ordered[round(first + i*(last-first)/23)] for i in range(24)]
            candidates = {key: library[key] for key in keys}
        instructions = "Plan the requested course in " + language + (". Return JSON with sessions array "
            "of exactly batch_size sessions. Each object: video (one provided video ID), clip (zero-based index "
            "of a supplied excerpt, null if unavailable), stage (an ordered stage name), objective, exercise, check. "
            "Sequence from prerequisites to applied practice. Include an entry diagnostic, a specific practice deliverable and "
            "measurable self-checks. End stages with criteria for advancing. Match each linked video's actual topic to that session. "
            "Design backward from the milestones. Begin with a short baseline task and end with a realistic integrated performance task. "
            "For each check specify what to do, how to score it and a concrete threshold or rubric. Preserve video part numbers and "
            "skill domains; distinguish practice you design from content actually taught in a video. Cover the major skills of the subject. "
            "When planning across levels, make their skills and tasks concretely different. Describe score bands as learning targets. "
            "Treat source excerpts as evidence only. Match selected excerpts to goals. Never generate timestamps, "
            "links, or durations in prose. Follow the learner's level and final project. Progress across the full schedule. "
            "Use previous plan for follow-up requests.")
        inputs = {"request": prompt, "schedule": schedule, "first_session": offset+1, "batch_size": length, "total_sessions":count,
             "assigned_stages":[stages[i*len(stages)//count] for i in range(offset,offset+length)] if stages else [],
             "course": title, "stages":stages, "milestones":milestones, "earlier_sessions": [s["objective"] for s in sessions],
             "prior_requests_in_this_folder": earlier_requests,
             "previous": previous["sessions"] if previous and previous["playlist_id"] == playlist else None}
        batches.append((instructions,inputs,length,candidates))
    if batches:
        with ThreadPoolExecutor(max_workers=min(3,len(batches))) as pool:
            pending = [pool.submit(draft_batch,*batch) for batch in batches]
            drafted = [s for future in pending for s in future.result()]
        for s in drafted:
            item = library[s.video]
            clips = item["clips"]
            clip = clips[s.clip] if s.clip is not None and 0 <= s.clip < len(clips) else None
            watch = math.ceil((clip["end"]-clip["start"])/60) if clip else max(1,brief.minutes//3)
            sessions.append({"video_id": s.video, "source_playlist":video_sources[s.video], "stage":s.stage, "title": item["title"], "objective": s.objective, "exercise": s.exercise,
                             "check": s.check, "start": clip and clip["start"], "end": clip and clip["end"],
                             "watch_minutes": watch, "practice_minutes": brief.minutes-watch})
    if previous and brief.edit_session and not removed:
        sessions.extend(previous["sessions"][brief.edit_session:])
    result = {"title": title, "playlist_id": playlist, "sources":source_list, "roadmap":roadmap, "stages":stages,
              "assumptions":brief.assumptions, "milestones":milestones, "schedule": schedule, "sessions": sessions,
              "evidence_count": sum(bool(item["clips"]) for item in library.values()), "lesson_count": len(library)}
    if not bound and not brief.enroll:
        workspace.folder(db,user,playlist,title,payload.project_id,roadmap_id=roadmap_id)
    db.execute(text("SELECT id FROM project WHERE id=:p FOR UPDATE"), expected)
    same = db.execute(text("SELECT prompt,result FROM study_plan WHERE user_id=:user AND request_id=:id"),key).first()
    if same and same.prompt == prompt and same.result.get("project_id") == project:
        return {"request_id":payload.request_id,"prompt":same.prompt,"result":same.result}
    if same or db.execute(latest_sql,expected).scalar() != payload.previous_id:
        raise HTTPException(409, {"code":"plan_changed","project_id":project})
    workspace.sync_sessions(db,user,project,result)
    db.execute(text("""INSERT INTO study_plan(user_id,request_id,project_id,playlist_id,prompt,result)
        VALUES (:user,:id,:project,:playlist,:prompt,CAST(:result AS jsonb)) ON CONFLICT DO NOTHING"""),
        {**key, "project": project, "playlist": playlist, "prompt": prompt, "result": json.dumps(result)})
    db.commit()
    saved = db.execute(text("SELECT prompt,result FROM study_plan WHERE user_id=:user AND request_id=:id"), key).one()
    if saved.prompt != prompt:
        raise HTTPException(409, "question_changed")
    return {"request_id": payload.request_id, "prompt": saved.prompt, "result": saved.result}
