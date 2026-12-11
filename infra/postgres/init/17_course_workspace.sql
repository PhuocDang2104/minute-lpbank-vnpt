CREATE TABLE IF NOT EXISTS study_course_folder (
    project_id uuid PRIMARY KEY REFERENCES project(id) ON DELETE CASCADE,
    playlist_id text NOT NULL,
    origin_project_id uuid REFERENCES project(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS study_plan_session (
    meeting_id uuid PRIMARY KEY REFERENCES meeting(id) ON DELETE CASCADE,
    project_id uuid NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES user_account(id) ON DELETE CASCADE,
    ordinal integer NOT NULL,
    video_id varchar(11) NOT NULL,
    active boolean NOT NULL,
    details jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS study_sessions_folder ON study_plan_session(project_id,user_id,active,ordinal);
