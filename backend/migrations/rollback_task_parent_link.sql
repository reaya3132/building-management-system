-- Rollback of add_task_parent_link.sql + add_task_parent_link_index_concurrently.sql.
--
-- Removes the linked-tasks column. Every link between tasks is lost (the tasks
-- themselves are untouched and become ordinary tasks). Deploy code WITHOUT the
-- linked-tasks feature first, then run this file.
--
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/rollback_task_parent_link.sql
--
-- Note: init_db.py re-adds the column on startup while the feature code is still
-- deployed — remove that line together with the code. Safe to re-run.

DROP INDEX CONCURRENTLY IF EXISTS ix_tasks_parent_task_id;

BEGIN;
ALTER TABLE tasks DROP CONSTRAINT IF EXISTS ck_tasks_parent_not_self;
ALTER TABLE tasks DROP CONSTRAINT IF EXISTS fk_tasks_parent_task_id;
ALTER TABLE tasks DROP COLUMN IF EXISTS parent_task_id;
COMMIT;
