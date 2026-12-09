-- Reports module: which report types belong to which folder types (catalog level).
-- Spec: Reports Module - Version 8, decisions of 2026-12-09 (folder type / report
-- type links). Replaces the planned per-folder report_folder_templates, which was
-- never created: creating a report in a folder offers the ACTIVE report types
-- linked to the folder's type.
--
-- What this does (additive only - no existing row is changed):
--   checklist_items                      + UNIQUE (id, checklist_type), the target of the
--                                          composite foreign keys below (id is already
--                                          unique, so no existing row can violate it).
--   checklist_folder_type_report_types   one row per (folder type, report type) link,
--                                          many-to-many, managed from the report type.
--
-- The database refuses a link whose sides are not a folder type and a report type:
-- folder_kind / report_kind are fixed by CHECK and are part of each foreign key onto
-- checklist_items (id, checklist_type). The same-module rule is checked by the
-- service. Removing a link deletes its row; history (added / removed) goes to the
-- existing audit_logs table (entity = 'checklist_item', on the report type).
--
-- Requires: add_report_checklist_catalog.sql (checklist_items with its marker).
-- Order: run this BEFORE deploying the code that contains the new model.
-- If create_all already created the table (code deployed first), the file stops
-- with an error and changes nothing. Objects created here carry the marker
-- 'owner:add_checklist_folder_report_links', which the rollback relies on.
--
-- Run (single transaction, stops on first error):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/add_checklist_folder_report_links.sql

BEGIN;

-- 0. Preconditions ---------------------------------------------------------------
DO $pre$
BEGIN
    IF to_regclass('public.checklist_items') IS NULL
       OR coalesce(obj_description(to_regclass('public.checklist_items'), 'pg_class'), '')
          <> 'owner:add_report_checklist_catalog' THEN
        RAISE EXCEPTION 'checklist_items is missing or was not created by add_report_checklist_catalog.sql; run that first. Nothing was changed.';
    END IF;
    IF to_regclass('public.checklist_folder_type_report_types') IS NOT NULL
       AND coalesce(obj_description(to_regclass('public.checklist_folder_type_report_types'), 'pg_class'), '')
           <> 'owner:add_checklist_folder_report_links' THEN
        RAISE EXCEPTION 'Table public.checklist_folder_type_report_types already exists and was not created by this migration (create_all ran first?). Nothing was changed.';
    END IF;
END
$pre$;

-- 1. UNIQUE (id, checklist_type) on checklist_items ----------------------------
DO $uq$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                    WHERE conrelid = 'public.checklist_items'::regclass
                      AND conname = 'uq_checklist_items_id_type') THEN
        ALTER TABLE checklist_items
            ADD CONSTRAINT uq_checklist_items_id_type UNIQUE (id, checklist_type);
    END IF;
END
$uq$;

-- 2. checklist_folder_type_report_types --------------------------------------
CREATE TABLE IF NOT EXISTS checklist_folder_type_report_types (
    folder_type_item_id  INTEGER     NOT NULL,
    report_type_item_id  INTEGER     NOT NULL,
    folder_kind          VARCHAR(30) NOT NULL DEFAULT 'folder_type',
    report_kind          VARCHAR(30) NOT NULL DEFAULT 'report_type',
    created_at           TIMESTAMP   NOT NULL,
    created_by_user_id   INTEGER     NOT NULL REFERENCES users(id) ON DELETE RESTRICT,

    PRIMARY KEY (folder_type_item_id, report_type_item_id),
    CONSTRAINT ck_cftrt_folder_kind CHECK (folder_kind = 'folder_type'),
    CONSTRAINT ck_cftrt_report_kind CHECK (report_kind = 'report_type'),
    CONSTRAINT fk_cftrt_folder_type FOREIGN KEY (folder_type_item_id, folder_kind)
        REFERENCES checklist_items (id, checklist_type) ON DELETE RESTRICT,
    CONSTRAINT fk_cftrt_report_type FOREIGN KEY (report_type_item_id, report_kind)
        REFERENCES checklist_items (id, checklist_type) ON DELETE RESTRICT
);

-- "Which folder types does this report type belong to" (the PK covers the other way).
CREATE INDEX IF NOT EXISTS ix_cftrt_report_type
    ON checklist_folder_type_report_types (report_type_item_id);

-- 3. Ownership markers for the rollback ---------------------------------------
COMMENT ON TABLE checklist_folder_type_report_types IS 'owner:add_checklist_folder_report_links';
COMMENT ON CONSTRAINT uq_checklist_items_id_type ON checklist_items IS 'owner:add_checklist_folder_report_links';

COMMIT;
