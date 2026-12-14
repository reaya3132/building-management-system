-- Rollback of allow_multiple_reports_per_type.sql: at most one report of a type per
-- building (and per folder for reports without a building) again. No row is changed.
--
-- It STOPS without changing anything when several reports of one type already exist for a
-- building, archived ones included: it lists them, so they can be handled first. It also
-- stops when the new index exists without the migration marker.
--
-- Deploy order: roll the CODE back first, then run:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/rollback_allow_multiple_reports_per_type.sql

BEGIN;

LOCK TABLE public.periodic_reports IN SHARE ROW EXCLUSIVE MODE;

DO $chk$
DECLARE
    bad text;
BEGIN
    IF to_regclass('public.ix_periodic_reports_folder_type_building') IS NOT NULL
       AND coalesce(obj_description(to_regclass('public.ix_periodic_reports_folder_type_building'), 'pg_class'), '')
           <> 'owner:allow_multiple_reports_per_type' THEN
        RAISE EXCEPTION 'ix_periodic_reports_folder_type_building has no migration marker; not changing anything.';
    END IF;
    SELECT string_agg(format('folder %s, type %s, building %s: reports %s', folder_id, report_type_item_id,
                             coalesce(address_building_id::text, 'none'), ids), '; ')
      INTO bad
      FROM (SELECT folder_id, report_type_item_id, address_building_id, string_agg(id::text, ', ' ORDER BY id) AS ids
              FROM periodic_reports
             GROUP BY folder_id, report_type_item_id, address_building_id
            HAVING count(*) > 1) d;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'Several reports of one type exist: %. Nothing was changed.', bad;
    END IF;
END
$chk$;

DROP INDEX IF EXISTS public.ix_periodic_reports_folder_type_building;
CREATE UNIQUE INDEX IF NOT EXISTS ux_periodic_reports_type_no_building
    ON public.periodic_reports (folder_id, report_type_item_id) WHERE address_building_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_periodic_reports_type_building
    ON public.periodic_reports (folder_id, report_type_item_id, address_building_id)
    WHERE address_building_id IS NOT NULL;

COMMIT;
