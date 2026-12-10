-- Reports module, stage 3 (spec 6.1, step 3): report folders and their buildings.
-- Spec: Reports Module - Version 8, with the decisions of 2026-12-09.
--
-- What this does (additive only - no existing table, column or row is changed;
-- buildings and the checklist catalog tables are untouched):
--   report_folders            one row per folder: project, folder type, the folder's
--                               own editable name, archive and creation fields.
--   report_folder_addresses   one row per (folder, building) link.
--
-- Rules kept by the database:
--   * a folder's type is a folder type: type_kind is fixed by CHECK and is part of
--     the foreign key onto checklist_items (id, checklist_type);
--   * a name is not blank; the archive pair is set or cleared together;
--   * a building is linked to a folder at most once (PK);
--   * every foreign key is RESTRICT: folders are archived, never deleted.
-- Rules kept by the service (they need data the database cannot see here):
--   the folder type and project are fixed after creation; a linked building belongs
--   to the folder's project; duplicate folders (same project, normalized name and
--   identical building set, archived included) are refused under a project lock.
--
-- Name and addresses: the name is a separate field (default = the folder type name).
-- Addresses are never stored in it; the screen shows buildings.name on a secondary
-- line, sorted alphabetically. There is no sort_order on either table.
--
-- Requires: add_report_checklist_catalog.sql and add_checklist_folder_report_links.sql.
-- Order: run this BEFORE deploying the code that contains the new models.
-- If create_all already created a table (code deployed first), the file stops with
-- an error and changes nothing. Both tables carry the marker 'owner:add_report_folders',
-- which the rollback and the startup check rely on.
--
-- Run (single transaction, stops on first error):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/add_report_folders.sql

BEGIN;

-- 0. Preconditions ---------------------------------------------------------------
DO $pre$
DECLARE
    t text;
BEGIN
    IF to_regclass('public.projects') IS NULL OR to_regclass('public.buildings') IS NULL
       OR to_regclass('public.users') IS NULL THEN
        RAISE EXCEPTION 'projects, buildings or users is missing. Nothing was changed.';
    END IF;
    IF to_regclass('public.checklist_items') IS NULL
       OR coalesce(obj_description(to_regclass('public.checklist_items'), 'pg_class'), '')
          <> 'owner:add_report_checklist_catalog' THEN
        RAISE EXCEPTION 'checklist_items is missing or was not created by add_report_checklist_catalog.sql; run that first. Nothing was changed.';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                    WHERE conrelid = to_regclass('public.checklist_items')
                      AND conname = 'uq_checklist_items_id_type') THEN
        RAISE EXCEPTION 'uq_checklist_items_id_type is missing; run add_checklist_folder_report_links.sql first. Nothing was changed.';
    END IF;
    FOREACH t IN ARRAY ARRAY['report_folders', 'report_folder_addresses'] LOOP
        IF to_regclass('public.' || t) IS NOT NULL
           AND coalesce(obj_description(to_regclass('public.' || t), 'pg_class'), '')
               <> 'owner:add_report_folders' THEN
            RAISE EXCEPTION 'Table public.% already exists and was not created by this migration (create_all ran first?). Nothing was changed.', t;
        END IF;
    END LOOP;
END
$pre$;

-- 1. report_folders -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS report_folders (
    id                   SERIAL       PRIMARY KEY,
    project_id           INTEGER      NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    folder_type_item_id  INTEGER      NOT NULL,
    type_kind            VARCHAR(30)  NOT NULL DEFAULT 'folder_type',
    name                 VARCHAR(255) NOT NULL,
    archived_at          TIMESTAMP,
    archived_by_user_id  INTEGER      REFERENCES users(id) ON DELETE RESTRICT,
    created_at           TIMESTAMP    NOT NULL,
    created_by_user_id   INTEGER      NOT NULL REFERENCES users(id) ON DELETE RESTRICT,

    CONSTRAINT ck_report_folders_type_kind CHECK (type_kind = 'folder_type'),
    CONSTRAINT ck_report_folders_name_not_blank CHECK (trim(name) <> ''),
    CONSTRAINT ck_report_folders_archive_pair
        CHECK ((archived_at IS NULL) = (archived_by_user_id IS NULL)),
    CONSTRAINT fk_report_folders_type FOREIGN KEY (folder_type_item_id, type_kind)
        REFERENCES checklist_items (id, checklist_type) ON DELETE RESTRICT
);

-- Folders of a project (the folder list, and the duplicate check under the project lock).
CREATE INDEX IF NOT EXISTS ix_report_folders_project ON report_folders (project_id);

-- 2. report_folder_addresses ------------------------------------------------------
CREATE TABLE IF NOT EXISTS report_folder_addresses (
    folder_id           INTEGER   NOT NULL REFERENCES report_folders(id) ON DELETE RESTRICT,
    building_id         INTEGER   NOT NULL REFERENCES buildings(id) ON DELETE RESTRICT,
    created_at          TIMESTAMP NOT NULL,
    created_by_user_id  INTEGER   NOT NULL REFERENCES users(id) ON DELETE RESTRICT,

    PRIMARY KEY (folder_id, building_id)
);

-- "Which folders use this building" (the PK covers the folder side).
CREATE INDEX IF NOT EXISTS ix_report_folder_addresses_building
    ON report_folder_addresses (building_id);

-- 3. Ownership markers ----------------------------------------------------------
COMMENT ON TABLE report_folders          IS 'owner:add_report_folders';
COMMENT ON TABLE report_folder_addresses IS 'owner:add_report_folders';

COMMIT;
