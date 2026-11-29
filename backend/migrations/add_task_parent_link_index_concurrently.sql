-- Linked tasks, stage 2: partial index on tasks.parent_task_id.
--
-- Partial (WHERE parent_task_id IS NOT NULL): only linked tasks are indexed, so
-- the index stays tiny and writes of ordinary tasks are not slowed down. It serves
-- "the linked tasks of P" (task details, delete) and the per-list linked count.
--
-- CREATE INDEX CONCURRENTLY builds the index without blocking writes, but
-- PostgreSQL refuses to run it inside a transaction block. Therefore:
--   * this file has NO BEGIN/COMMIT;
--   * run it with psql WITHOUT -1 / --single-transaction:
--       psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/add_task_parent_link_index_concurrently.sql
--   * in DBeaver, Auto-Commit must be ON;
--   * it is NOT in init_db.py, which runs inside a single transaction.
--
-- Run it AFTER add_task_parent_link.sql. Safe to re-run (IF NOT EXISTS).
--
-- A failed CONCURRENTLY build leaves an INVALID index that IF NOT EXISTS would
-- then skip. Verify afterwards:
--   SELECT indisvalid FROM pg_index WHERE indexrelid = 'ix_tasks_parent_task_id'::regclass;
-- If false: DROP INDEX CONCURRENTLY IF EXISTS ix_tasks_parent_task_id; and re-run.

CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_tasks_parent_task_id
    ON tasks (parent_task_id)
    WHERE parent_task_id IS NOT NULL;
