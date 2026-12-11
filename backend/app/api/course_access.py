from fastapi import Depends, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.security import get_current_user_optional
from app.db.session import get_db


def guard_course_resource(request: Request, db: Session = Depends(get_db), account=Depends(get_current_user_optional)):
    project = request.path_params.get("project_id")
    meeting = request.path_params.get("meeting_id")
    if not project and not meeting:
        return
    user = (account or {}).get("sub")
    row = db.execute(text("""SELECT p.owner_id,
        EXISTS(SELECT 1 FROM project_member WHERE project_id=p.id AND user_id=:u) AS member,
        (SELECT user_id FROM study_plan_session WHERE meeting_id=:m) AS session_owner
        FROM study_course_folder f JOIN project p ON p.id=f.project_id
        WHERE p.id=COALESCE(CAST(:p AS uuid),(SELECT project_id FROM meeting WHERE id=:m))"""),
        {"p":project,"m":meeting,"u":user}).mappings().first()
    if row:
        owner = str(row["owner_id"]) == user
        if not owner and not row["member"]:
            raise HTTPException(404)
        if row["session_owner"] and str(row["session_owner"]) != user:
            raise HTTPException(404)
        if project and not owner and request.method not in ("GET","HEAD"):
            raise HTTPException(403)
