CREATE TABLE IF NOT EXISTS study_plan (
    user_id uuid NOT NULL REFERENCES user_account(id) ON DELETE CASCADE,
    request_id uuid NOT NULL,
    project_id uuid REFERENCES project(id) ON DELETE CASCADE,
    playlist_id text NOT NULL,
    prompt text NOT NULL,
    result jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, request_id)
);
CREATE INDEX IF NOT EXISTS study_plan_recent ON study_plan(user_id, created_at DESC);
