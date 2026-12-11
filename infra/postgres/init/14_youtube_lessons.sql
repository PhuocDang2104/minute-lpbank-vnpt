ALTER TABLE user_account ADD COLUMN IF NOT EXISTS preferences jsonb NOT NULL DEFAULT '{}'::jsonb;

CREATE TABLE IF NOT EXISTS youtube_lesson (
    meeting_id uuid PRIMARY KEY REFERENCES meeting(id) ON DELETE CASCADE,
    video_id varchar(11) NOT NULL,
    playlist_id text,
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'processing', 'ready', 'failed')),
    author text,
    duration_seconds integer,
    embeddable boolean,
    source text,
    language text,
    segment_count integer NOT NULL DEFAULT 0,
    processed_seconds double precision NOT NULL DEFAULT 0,
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS youtube_lesson_queue ON youtube_lesson(created_at)
    WHERE status IN ('queued', 'processing');
CREATE INDEX IF NOT EXISTS youtube_lesson_video ON youtube_lesson(video_id);
