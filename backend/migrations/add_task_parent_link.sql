-- Linked tasks (משימות מקושרות): add tasks.parent_task_id.
--
-- A regular task may have several linked tasks; a linked task points at its
-- parent ("main") task through parent_task_id. One level only — a linked task is
-- never a parent itself. That rule spans rows, so it is enforced by the API under
-- row locks (not here). Every linked task stays fully independent.
--
-- What this does (additive only — no existing row is changed):
--   1. tasks.parent_task_id INTEGER NULL. Every existing task gets NULL (a plain
--      nullable column without default is a metadata-only change, no rewrite).
--   2. FK fk_tasks_parent_task_id -> tasks(id) ON DELETE SET NULL, added NOT VALID
--      then VALIDATEd (every value is NULL, so validation is instant). SET NULL is
--      a safety net only: the API detaches or deletes linked tasks explicitly.
--   3. ck_tasks_parent_not_self: a task is never its own parent.
--
-- The index on parent_task_id is in add_task_parent_link_index_concurrently.sql
-- (CONCURRENTLY cannot run inside a transaction). init_db.py carries only the
-- ADD COLUMN as a startup safety net.
--
-- Run:   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/add_task_parent_link.sql
-- Then:  backend/migrations/add_task_parent_link_index_concurrently.sql
-- Undo:  backend/migrations/rollback_task_parent_link.sql
-- Safe to re-run.

BEGIN;

ALTER TABLE tasks ADD COLUMN IF NOT EXISTS parent_task_id INTEGER NULL;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_tasks_parent_task_id') THEN
        ALTER TABLE tasks
            ADD CONSTRAINT fk_tasks_parent_task_id
            FOREIGN KEY (parent_task_id) REFERENCES tasks (id) ON DELETE SET NULL NOT VALID;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_tasks_parent_not_self') THEN
        ALTER TABLE tasks
            ADD CONSTRAINT ck_tasks_parent_not_self
            CHECK (parent_task_id IS NULL OR parent_task_id <> id) NOT VALID;
    END IF;
END $$;

ALTER TABLE tasks VALIDATE CONSTRAINT fk_tasks_parent_task_id;
ALTER TABLE tasks VALIDATE CONSTRAINT ck_tasks_parent_not_self;

COMMIT;
