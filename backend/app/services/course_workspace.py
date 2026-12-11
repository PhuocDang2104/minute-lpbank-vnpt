"""Course folders are workspace projects; planned sessions keep their identities across revisions."""
import json
from uuid import NAMESPACE_URL, uuid4, uuid5

from fastapi import HTTPException
from sqlalchemy import text


def binding(db, project):
    return db.execute(text("SELECT playlist_id FROM study_course_folder WHERE project_id=:p"), {"p": project}).scalar() if project else None


def folder(db, user, playlist, title, project=None, *, roadmap_id=None, persist=True):
    bound = binding(db, project)
    if bound:
        if bound != playlist:
            raise HTTPException(409, "course_scope_mismatch")
        return str(project)
    identity = f"roadmap:{roadmap_id}" if roadmap_id else playlist
    folder_id = str(uuid5(NAMESPACE_URL, f"minute:course-folder:{user}:{project or 'root'}:{identity}"))
    if not persist:
        return folder_id
    p = {"id": folder_id, "user": user, "title": title, "playlist": playlist, "origin": project}
    db.execute(text("""INSERT INTO project(id,name,owner_id,status,created_at,updated_at)
        VALUES (:id,:title,:user,'active',now(),now()) ON CONFLICT(id) DO NOTHING"""), p)
    db.execute(text("""INSERT INTO project_member(project_id,user_id,role) VALUES (:id,:user,'owner')
        ON CONFLICT(project_id,user_id) DO NOTHING"""),p)
    db.execute(text("""INSERT INTO study_course_folder(project_id,playlist_id,origin_project_id)
        VALUES (:id,:playlist,:origin) ON CONFLICT DO NOTHING"""), p)
    return folder_id


def library(db, user):
    return [dict(r) for r in db.execute(text("""
        SELECT p.id::text AS project_id, p.name AS title, f.playlist_id,
          (SELECT count(*) FROM study_plan_session s WHERE s.project_id=p.id AND s.user_id=:u AND s.active) AS sessions,
          (SELECT count(*) FROM youtube_lesson y JOIN meeting m ON m.id=y.meeting_id WHERE m.project_id=p.id) AS lectures
        FROM study_course_folder f JOIN project p ON p.id=f.project_id
        WHERE p.owner_id=:u OR EXISTS (SELECT 1 FROM project_member WHERE project_id=p.id AND user_id=:u)
        ORDER BY p.updated_at DESC,p.id
    """), {"u":user}).mappings()]


def sync_sessions(db, user, project, result):
    # Caller locks the folder for the entire revision transaction.
    p = {"p":project, "u":user}
    old = list(db.execute(text("""SELECT meeting_id,ordinal,video_id,active FROM study_plan_session
        WHERE project_id=:p AND user_id=:u ORDER BY active DESC,ordinal,meeting_id"""),p).mappings())
    db.execute(text("UPDATE study_plan_session SET active=false WHERE project_id=:p AND user_id=:u"),p)
    retained = {s["session_id"] for s in result["sessions"] if s.get("session_id")}
    for n, session in enumerate(result["sessions"], 1):
        match = next((r for r in old if str(r["meeting_id"]) == session.get("session_id")), None)
        if not match:
            available = [r for r in old if str(r["meeting_id"]) not in retained]
            match = next((r for r in available if r["ordinal"] == n and r["active"]), None)
            if not match:
                match = next((r for r in available if r["video_id"] == session["video_id"] and not r["active"]), None)
        mid = match["meeting_id"] if match else uuid4()
        if match:
            old.remove(match)
        session["session_id"] = str(mid)
        args = {**p,"id":mid,"title":f"{n}. {session['objective']}","v":session["video_id"],"n":n,
                "details":json.dumps(session, ensure_ascii=False)}
        db.execute(text("""INSERT INTO meeting(id,title,organizer_id,project_id,meeting_type,phase,recording_url,created_at,session_date)
            VALUES (:id,:title,:u,:p,'study_session','in','minute:planned-session',now(),current_date)
            ON CONFLICT(id) DO UPDATE SET title=excluded.title,updated_at=now()"""),args)
        db.execute(text("""INSERT INTO study_plan_session(meeting_id,project_id,user_id,ordinal,video_id,active,details)
            VALUES (:id,:p,:u,:n,:v,true,CAST(:details AS jsonb))
            ON CONFLICT(meeting_id) DO UPDATE SET ordinal=:n,active=true,video_id=excluded.video_id,details=excluded.details"""),args)
    result["project_id"] = str(project)
    db.execute(text("UPDATE project SET updated_at=now() WHERE id=:p"), p)


def session_context(db, user, session_id, lesson=None):
    row = db.execute(text("""SELECT s.details,s.project_id,f.playlist_id,s.video_id,s.active FROM study_plan_session s
        JOIN study_course_folder f ON f.project_id=s.project_id WHERE s.meeting_id=:id AND s.user_id=:user"""),
        {"id":session_id,"user":user}).mappings().first()
    if not row or (lesson and (str(lesson["project_id"]) != str(row["project_id"]) or lesson["video_id"] != row["video_id"])):
        raise HTTPException(404, "session_not_found")
    return dict(row)


def migrate(db):
    # Assign earlier private plans to dedicated folders and replay their saved revisions in order.
    rows = db.execute(text("""SELECT s.* FROM study_plan s LEFT JOIN study_course_folder f ON s.project_id=f.project_id
        WHERE f.project_id IS NULL ORDER BY s.created_at,s.request_id""")).mappings().all()
    for row in rows:
        u, playlist = row["user_id"], row["playlist_id"]
        project = folder(db, u, playlist, row["result"]["title"], row["project_id"])
        result = row["result"]
        sync_sessions(db,u,project,result)
        db.execute(text("""UPDATE study_plan SET project_id=:p,result=CAST(:r AS jsonb)
            WHERE user_id=:u AND request_id=:id"""),{"p":project,"r":json.dumps(result),"u":u,"id":row["request_id"]})
    groups = db.execute(text("""SELECT DISTINCT m.organizer_id,y.playlist_id FROM youtube_lesson y JOIN meeting m ON m.id=y.meeting_id
        WHERE m.project_id IS NULL AND m.organizer_id IS NOT NULL AND y.playlist_id IS NOT NULL""")).all()
    for u, playlist in groups:
        name = db.execute(text("SELECT result->>'title' FROM study_plan WHERE user_id=:u AND playlist_id=:l ORDER BY created_at DESC LIMIT 1"),
                          {"u":u,"l":playlist}).scalar()
        if not name:
            from app.services.youtube_service import playlist_page, MediaError
            try:
                name = playlist_page(playlist,1)["title"]
            except MediaError:
                name = f"YouTube · {playlist}"
        project = folder(db,u,playlist,name)
        db.execute(text("""UPDATE meeting m SET project_id=:p FROM youtube_lesson y WHERE m.id=y.meeting_id
            AND m.project_id IS NULL AND m.organizer_id=:u AND y.playlist_id=:l"""),{"p":project,"u":u,"l":playlist})
    db.commit()
