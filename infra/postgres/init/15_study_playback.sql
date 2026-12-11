ALTER TABLE youtube_lesson ADD COLUMN IF NOT EXISTS media_id uuid;
CREATE TABLE IF NOT EXISTS study_public_captions (
    video_id varchar(11) PRIMARY KEY,
    language text NOT NULL,
    source text NOT NULL CHECK (source IN ('captions','automatic')),
    passages jsonb NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS study_translation (
    chunk_id uuid NOT NULL REFERENCES transcript_chunk(id) ON DELETE CASCADE,
    language text NOT NULL,
    translated_text text NOT NULL,
    PRIMARY KEY (chunk_id, language)
);
