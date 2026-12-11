ALTER TABLE youtube_lesson ADD COLUMN IF NOT EXISTS media_id uuid;
CREATE TABLE IF NOT EXISTS study_translation (
    chunk_id uuid NOT NULL REFERENCES transcript_chunk(id) ON DELETE CASCADE,
    language text NOT NULL,
    translated_text text NOT NULL,
    PRIMARY KEY (chunk_id, language)
);
