-- Initialize an empty database with the application schema. Demo content is mounted separately in development.
\set ON_ERROR_STOP on
\i /minute-init/00_create_role.sql
\i /minute-init/01_init_extensions.sql
\i /minute-init/02_schema.sql
\i /minute-init/04_knowledge_rag.sql
\i /minute-init/05_add_auth.sql
\i /minute-init/05_alter_embedding_dim_768.sql
\i /minute-init/06_add_project_objective.sql
\i /minute-init/10_project_workspace.sql
\i /minute-init/06_project_schema.sql
\i /minute-init/07_minutes_template.sql
\i /minute-init/08_insert_minutes_templates_from_docs.sql
\i /minute-init/11_realtime_av_pipeline.sql
\i /minute-init/12_align_existing_schema_to_02.sql
\i /minute-init/13_meeting_recording.sql
\i /minute-init/14_youtube_lessons.sql
\i /minute-init/15_study_playback.sql
\i /minute-init/16_course_plans.sql
\i /minute-init/17_course_workspace.sql
