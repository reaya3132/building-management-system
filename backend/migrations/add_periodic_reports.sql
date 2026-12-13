-- Reports module, stage 4 (spec 6.1, step 4): periodic reports, their cycles and
-- assignees. Spec: Reports Module - Version 8, with the decisions of 2026-12-10.
--
-- What this does (additive only - no existing table, column or row is changed;
-- report_folders, buildings, suppliers and the checklist catalog are untouched):
--   periodic_reports            one row per report, always inside a folder.
--   periodic_report_assignees   additional assignees of a report.
--   report_cycles               the cycles of a report (current = highest cycle_no).
--   report_cycle_assignees      additional assignees of a cycle (an independent copy).
--
-- Rules kept by the database:
--   * the report type is a report type (report_kind fixed + composite FK);
--   * duplicates, archived rows included: one report of a type WITHOUT a building per
--     folder, and a building at most once per report type in a folder (two partial
--     unique indexes); a report without a building exists only in a folder without
--     buildings, and the building never changes after creation (both by the service);
--   * lifecycle preparation / active / inactive; active has a periodicity, inactive
--     none; activation fields set exactly when the report left preparation;
--   * periodicity = value 1-30 + unit day / week / month, both or neither, on reports
--     and as a snapshot on cycles; a periodic cycle has a start date; end >= start;
--   * reminder days 1-180; name not blank; details and description <= 5,000 chars;
--   * archive fields (incl. archive_source self / folder) together; stop-tracking
--     fields together and only on an active report;
--   * cycle_no > 0, unique per report;
--   * a report's assignee rows are deleted with it (only preparation reports are ever
--     deleted); every other foreign key is RESTRICT.
-- Rules kept by the service (later stage): folder and report type fixed; building in
-- the folder; active users; no user both primary and additional at one level; the
-- copies of catalog defaults and of report assignees into each cycle.
--
-- Requires: add_report_folders.sql (and so the checklist catalog stages).
-- Order: run this BEFORE deploying the code that contains the new models.
-- If create_all already created a table (code deployed first), the file stops with an
-- error and changes nothing. All four tables carry the marker
-- 'owner:add_periodic_reports', which the rollback and the startup check rely on.
--
-- Run (single transaction, stops on first error):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/add_periodic_reports.sql

BEGIN;

-- 0. Preconditions ---------------------------------------------------------------
DO $pre$
DECLARE
    t text;
BEGIN
    IF to_regclass('public.buildings') IS NULL OR to_regclass('public.users') IS NULL
       OR to_regclass('public.suppliers') IS NULL THEN
        RAISE EXCEPTION 'buildings, users or suppliers is missing. Nothing was changed.';
    END IF;
    IF to_regclass('public.report_folders') IS NULL
       OR coalesce(obj_description(to_regclass('public.report_folders'), 'pg_class'), '')
          <> 'owner:add_report_folders' THEN
        RAISE EXCEPTION 'report_folders is missing or was not created by add_report_folders.sql; run that first. Nothing was changed.';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                    WHERE conrelid = to_regclass('public.checklist_items')
                      AND conname = 'uq_checklist_items_id_type') THEN
        RAISE EXCEPTION 'uq_checklist_items_id_type is missing; run add_checklist_folder_report_links.sql first. Nothing was changed.';
    END IF;
    FOREACH t IN ARRAY ARRAY['periodic_reports', 'periodic_report_assignees',
                             'report_cycles', 'report_cycle_assignees'] LOOP
        IF to_regclass('public.' || t) IS NOT NULL
           AND coalesce(obj_description(to_regclass('public.' || t), 'pg_class'), '')
               <> 'owner:add_periodic_reports' THEN
            RAISE EXCEPTION 'Table public.% already exists and was not created by this migration (create_all ran first?). Nothing was changed.', t;
        END IF;
    END LOOP;
END
$pre$;

-- 1. periodic_reports ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS periodic_reports (
    id                           SERIAL       PRIMARY KEY,
    folder_id                    INTEGER      NOT NULL REFERENCES report_folders(id) ON DELETE RESTRICT,
    report_type_item_id          INTEGER      NOT NULL,
    report_kind                  VARCHAR(30)  NOT NULL DEFAULT 'report_type',
    address_building_id          INTEGER      REFERENCES buildings(id) ON DELETE RESTRICT,
    name                         VARCHAR(255) NOT NULL,
    description                  TEXT,
    details                      TEXT,
    lifecycle_state              VARCHAR(20)  NOT NULL DEFAULT 'preparation',
    periodicity_value            INTEGER,
    periodicity_unit             VARCHAR(10),
    reminder_days                INTEGER,
    primary_assignee_id          INTEGER      REFERENCES users(id) ON DELETE RESTRICT,
    activated_at                 TIMESTAMP,
    activated_by_user_id         INTEGER      REFERENCES users(id) ON DELETE RESTRICT,
    archived_at                  TIMESTAMP,
    archived_by_user_id          INTEGER      REFERENCES users(id) ON DELETE RESTRICT,
    archive_source               VARCHAR(10),
    tracking_stopped_at          TIMESTAMP,
    tracking_stopped_by_user_id  INTEGER      REFERENCES users(id) ON DELETE RESTRICT,
    created_at                   TIMESTAMP    NOT NULL,
    created_by_user_id           INTEGER      NOT NULL REFERENCES users(id) ON DELETE RESTRICT,

    CONSTRAINT ck_periodic_reports_report_kind CHECK (report_kind = 'report_type'),
    CONSTRAINT ck_periodic_reports_name_not_blank CHECK (trim(name) <> ''),
    CONSTRAINT ck_periodic_reports_details_length
        CHECK (details IS NULL OR length(details) <= 5000),
    CONSTRAINT ck_periodic_reports_description_length
        CHECK (description IS NULL OR length(description) <= 5000),
    CONSTRAINT ck_periodic_reports_lifecycle_state
        CHECK (lifecycle_state IN ('preparation', 'active', 'inactive')),
    CONSTRAINT ck_periodic_reports_periodicity_pair
        CHECK ((periodicity_value IS NULL) = (periodicity_unit IS NULL)),
    CONSTRAINT ck_periodic_reports_periodicity_value
        CHECK (periodicity_value IS NULL OR periodicity_value BETWEEN 1 AND 30),
    CONSTRAINT ck_periodic_reports_periodicity_unit
        CHECK (periodicity_unit IS NULL OR periodicity_unit IN ('day', 'week', 'month')),
    CONSTRAINT ck_periodic_reports_active_has_periodicity
        CHECK (lifecycle_state <> 'active' OR periodicity_value IS NOT NULL),
    CONSTRAINT ck_periodic_reports_inactive_no_periodicity
        CHECK (lifecycle_state <> 'inactive' OR periodicity_value IS NULL),
    CONSTRAINT ck_periodic_reports_reminder_days_range
        CHECK (reminder_days IS NULL OR reminder_days BETWEEN 1 AND 180),
    CONSTRAINT ck_periodic_reports_activation_pair
        CHECK ((activated_at IS NULL) = (activated_by_user_id IS NULL)),
    CONSTRAINT ck_periodic_reports_activation_state
        CHECK ((activated_at IS NULL) = (lifecycle_state = 'preparation')),
    CONSTRAINT ck_periodic_reports_archive_fields
        CHECK ((archived_at IS NULL) = (archived_by_user_id IS NULL)
               AND (archived_at IS NULL) = (archive_source IS NULL)),
    CONSTRAINT ck_periodic_reports_archive_source
        CHECK (archive_source IS NULL OR archive_source IN ('self', 'folder')),
    CONSTRAINT ck_periodic_reports_tracking_stopped_pair
        CHECK ((tracking_stopped_at IS NULL) = (tracking_stopped_by_user_id IS NULL)),
    CONSTRAINT ck_periodic_reports_tracking_stopped_active
        CHECK (tracking_stopped_at IS NULL OR lifecycle_state = 'active'),
    CONSTRAINT fk_periodic_reports_type FOREIGN KEY (report_type_item_id, report_kind)
        REFERENCES checklist_items (id, checklist_type) ON DELETE RESTRICT
);

-- Duplicates, archived rows included.
CREATE UNIQUE INDEX IF NOT EXISTS ux_periodic_reports_type_no_building
    ON periodic_reports (folder_id, report_type_item_id) WHERE address_building_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_periodic_reports_type_building
    ON periodic_reports (folder_id, report_type_item_id, address_building_id)
    WHERE address_building_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_periodic_reports_building ON periodic_reports (address_building_id);
CREATE INDEX IF NOT EXISTS ix_periodic_reports_primary_assignee ON periodic_reports (primary_assignee_id);

-- 2. periodic_report_assignees ---------------------------------------------------
CREATE TABLE IF NOT EXISTS periodic_report_assignees (
    report_id           INTEGER   NOT NULL REFERENCES periodic_reports(id) ON DELETE CASCADE,
    user_id             INTEGER   NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at          TIMESTAMP NOT NULL,
    created_by_user_id  INTEGER   NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    PRIMARY KEY (report_id, user_id)
);
CREATE INDEX IF NOT EXISTS ix_periodic_report_assignees_user ON periodic_report_assignees (user_id);

-- 3. report_cycles ---------------------------------------------------------------
CREATE TABLE IF NOT EXISTS report_cycles (
    id                   SERIAL      PRIMARY KEY,
    report_id            INTEGER     NOT NULL REFERENCES periodic_reports(id) ON DELETE RESTRICT,
    cycle_no             INTEGER     NOT NULL,
    start_date           DATE,
    end_date             DATE,
    periodicity_value    INTEGER,
    periodicity_unit     VARCHAR(10),
    supplier_id          INTEGER     REFERENCES suppliers(id) ON DELETE RESTRICT,
    primary_assignee_id  INTEGER     REFERENCES users(id) ON DELETE RESTRICT,
    created_at           TIMESTAMP   NOT NULL,
    created_by_user_id   INTEGER     NOT NULL REFERENCES users(id) ON DELETE RESTRICT,

    CONSTRAINT uq_report_cycles_report_no UNIQUE (report_id, cycle_no),
    CONSTRAINT ck_report_cycles_cycle_no_positive CHECK (cycle_no > 0),
    CONSTRAINT ck_report_cycles_dates_order
        CHECK (end_date IS NULL OR start_date IS NULL OR end_date >= start_date),
    CONSTRAINT ck_report_cycles_periodicity_pair
        CHECK ((periodicity_value IS NULL) = (periodicity_unit IS NULL)),
    CONSTRAINT ck_report_cycles_periodicity_value
        CHECK (periodicity_value IS NULL OR periodicity_value BETWEEN 1 AND 30),
    CONSTRAINT ck_report_cycles_periodicity_unit
        CHECK (periodicity_unit IS NULL OR periodicity_unit IN ('day', 'week', 'month')),
    CONSTRAINT ck_report_cycles_periodic_has_start
        CHECK (periodicity_value IS NULL OR start_date IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS ix_report_cycles_supplier ON report_cycles (supplier_id);
CREATE INDEX IF NOT EXISTS ix_report_cycles_primary_assignee ON report_cycles (primary_assignee_id);

-- 4. report_cycle_assignees ------------------------------------------------------
CREATE TABLE IF NOT EXISTS report_cycle_assignees (
    cycle_id            INTEGER   NOT NULL REFERENCES report_cycles(id) ON DELETE RESTRICT,
    user_id             INTEGER   NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at          TIMESTAMP NOT NULL,
    created_by_user_id  INTEGER   NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    PRIMARY KEY (cycle_id, user_id)
);
CREATE INDEX IF NOT EXISTS ix_report_cycle_assignees_user ON report_cycle_assignees (user_id);

-- 5. Ownership markers -----------------------------------------------------------
COMMENT ON TABLE periodic_reports          IS 'owner:add_periodic_reports';
COMMENT ON TABLE periodic_report_assignees IS 'owner:add_periodic_reports';
COMMENT ON TABLE report_cycles             IS 'owner:add_periodic_reports';
COMMENT ON TABLE report_cycle_assignees    IS 'owner:add_periodic_reports';

COMMIT;
