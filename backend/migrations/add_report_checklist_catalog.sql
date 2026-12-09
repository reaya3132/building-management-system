-- Reports module, stage 1: the checklist catalog (folder types and report types).
-- Spec: Reports Module - Version 8, sections 2.1, 3 (checklist_items,
-- checklist_item_default_assignees), decisions 19 and 20.
--
-- What this does (additive only - no existing table or row is changed):
--   checklist_items                   one row per folder type or report type.
--                                     Unrelated to the existing task_checklist_items.
--   checklist_item_default_assignees  optional additional default assignees of a
--                                     report type (report types only, checked by the service).
--
-- Not here, by decision:
--   * no process_key (decision 20) - added later with the process engine;
--   * no folder type / report type links - see add_checklist_folder_report_links.sql
--     (the planned per-folder report_folder_templates was dropped from the spec);
--   * no IAM rows: the new resource type 'checklists_reports' is a code enum value.
--
-- History (create / edit / reorder / archive / restore) goes to the existing
-- audit_logs table (entity = 'checklist_item'); no change needed there.
--
-- Order: run this BEFORE deploying the code that contains the new models.
-- If create_all already created the tables (code deployed first), the file stops
-- with an error and changes nothing: drop the unmarked empty tables or ask before
-- continuing. Tables created here carry the marker 'owner:add_report_checklist_catalog',
-- which the rollback relies on.
--
-- Run (single transaction, stops on first error):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/add_report_checklist_catalog.sql

BEGIN;

-- 0. Refuse to run over tables this file did not create -------------------------
DO $pre$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['checklist_items', 'checklist_item_default_assignees'] LOOP
        IF to_regclass('public.' || t) IS NOT NULL
           AND coalesce(obj_description(('public.' || t)::regclass, 'pg_class'), '')
               <> 'owner:add_report_checklist_catalog' THEN
            RAISE EXCEPTION 'Table public.% already exists and was not created by this migration (create_all ran first?). Nothing was changed.', t;
        END IF;
    END LOOP;
END
$pre$;

-- 1. checklist_items ----------------------------------------------------------
-- checklist_type: the list of types lives in code (backend/models/checklist_item.py,
-- CHECKLIST_TYPES), so adding a type needs no migration. Only a blank value is refused here.
CREATE TABLE IF NOT EXISTS checklist_items (
    id                           SERIAL       PRIMARY KEY,
    checklist_type               VARCHAR(30)  NOT NULL,
    name                         VARCHAR(255) NOT NULL,
    description                  TEXT,
    sort_order                   INTEGER      NOT NULL DEFAULT 0,

    -- Report-type defaults (decision 19). Optional; always NULL on folder types.
    default_primary_assignee_id  INTEGER      REFERENCES users(id) ON DELETE RESTRICT,
    default_reminder_days        INTEGER,

    -- Archive: NULL = active.
    archived_at                  TIMESTAMP,
    archived_by_user_id          INTEGER      REFERENCES users(id) ON DELETE RESTRICT,

    created_at                   TIMESTAMP    NOT NULL,
    created_by_user_id           INTEGER      NOT NULL REFERENCES users(id) ON DELETE RESTRICT,

    CONSTRAINT ck_checklist_items_name_not_blank
        CHECK (trim(name) <> ''),
    CONSTRAINT ck_checklist_items_type_not_blank
        CHECK (trim(checklist_type) <> ''),
    CONSTRAINT ck_checklist_items_reminder_days_positive
        CHECK (default_reminder_days IS NULL OR default_reminder_days > 0),
    -- Decision 19: report defaults only on report types; NULL on every other type.
    CONSTRAINT ck_checklist_items_defaults_type
        CHECK (checklist_type = 'report_type'
               OR (default_primary_assignee_id IS NULL AND default_reminder_days IS NULL)),
    -- Archived together: both set or both NULL.
    CONSTRAINT ck_checklist_items_archive_pair
        CHECK ((archived_at IS NULL) = (archived_by_user_id IS NULL))
);

-- Catalog screens list one type at a time, in the user's order.
CREATE INDEX IF NOT EXISTS ix_checklist_items_type_sort
    ON checklist_items (checklist_type, sort_order, id);

-- One name per type, normalized like building names (trim, collapse whitespace,
-- lower case), archived items included. Same expression as
-- backend.services.checklist_catalog_service.normalize_name.
CREATE UNIQUE INDEX IF NOT EXISTS ux_checklist_items_type_name_norm
    ON checklist_items (checklist_type, lower(btrim(regexp_replace(name, '\s+', ' ', 'g'))));

-- 2. checklist_item_default_assignees ----------------------------------------
CREATE TABLE IF NOT EXISTS checklist_item_default_assignees (
    item_id             INTEGER   NOT NULL REFERENCES checklist_items(id) ON DELETE RESTRICT,
    user_id             INTEGER   NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at          TIMESTAMP NOT NULL,
    created_by_user_id  INTEGER   NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    PRIMARY KEY (item_id, user_id)
);

-- FK lookups from users (RESTRICT check, "which types is this user a default on").
CREATE INDEX IF NOT EXISTS ix_checklist_item_default_assignees_user
    ON checklist_item_default_assignees (user_id);

-- 3. Ownership markers for the rollback ---------------------------------------
COMMENT ON TABLE checklist_items IS 'owner:add_report_checklist_catalog';
COMMENT ON TABLE checklist_item_default_assignees IS 'owner:add_report_checklist_catalog';

COMMIT;
