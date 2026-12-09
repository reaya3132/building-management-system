"""buildings_add_show_in_reception_desk.sql, its rollback and verify file, plus the startup schema
check, on a real PostgreSQL (TEST_POSTGRES_URL only; every test uses its own throw-away database).

Starting from the stage-1 shape (buildings.project_id -> projects, no show_in_reception_desk):
the migration adds the column (TRUE for existing buildings, default FALSE afterwards), records a
snapshot under a fresh run_id and satisfies the startup schema check; the rollback removes only the
column, keeps the snapshot, and refuses — changing nothing — whenever the previous state cannot be
restored with certainty.
"""
from __future__ import annotations

from pathlib import Path

import asyncpg
import pytest
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from backend.db.migration_owned import MIGRATION_OWNED
from backend.db.schema_check import find_schema_mismatches
from backend.models.apartment import Apartment
from backend.models.building import Building
from backend.models.project import Project
from backend.tests.postgres import pg_utils as pg
from backend.tests.postgres.pg_utils import MIGRATIONS

pytestmark = pytest.mark.asyncio

MIGRATION = MIGRATIONS / "buildings_add_show_in_reception_desk.sql"
ROLLBACK = MIGRATIONS / "rollback_buildings_add_show_in_reception_desk.sql"
VERIFY = MIGRATIONS / "verify_buildings_add_show_in_reception_desk_pgadmin.sql"
RUN_ID_PLACEHOLDER = "-- INSERT INTO rollback_params (run_id) VALUES ('<run_id>');"
UNKNOWN_RUN_ID = "00000000-0000-4000-8000-000000000001"

_INSERT_BUILDING = """
    INSERT INTO buildings (name, project_id, floors_count, units_per_floor, has_common_areas, created_at)
    VALUES ($1, $2, 1, 1, false, now()) RETURNING id"""


# ── helpers ───────────────────────────────────────────────────────────────────

def _rollback_with(tmp_path: Path, run_id: str | None) -> Path:
    """A copy of the rollback with section 0 filled (or left empty when run_id is None)."""
    text = ROLLBACK.read_text(encoding="utf-8")
    assert RUN_ID_PLACEHOLDER in text
    filled = f"INSERT INTO rollback_params (run_id) VALUES ('{run_id}');" if run_id else RUN_ID_PLACEHOLDER
    path = tmp_path / "rollback_filled.sql"
    path.write_text(text.replace(RUN_ID_PLACEHOLDER, filled), encoding="utf-8")
    return path


async def _mismatches(db: str) -> list[str]:
    """Startup-check problems, without those of migration-owned tables (checklists:
    their own tests; this database is built by create_all, without their markers)."""
    engine = create_async_engine(pg.sqlalchemy_url(db), poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            problems = await find_schema_mismatches(conn)
    finally:
        await engine.dispose()
    return [p for p in problems if not any(m.path in p for m in MIGRATION_OWNED)]


async def _column_exists(db: str) -> bool:
    return bool(await pg.query(db, "SELECT count(*) FROM information_schema.columns "
                                   "WHERE table_name = 'buildings' AND column_name = 'show_in_reception_desk'"))


async def _fingerprint(db: str):
    """Everything a refused script must leave untouched: column, bookkeeping rows, every building row."""
    exists = await pg.query(db, "SELECT to_regclass('bld_desk_run') IS NOT NULL")
    runs = await pg.query(db, "SELECT count(*) FROM bld_desk_run") if exists else None
    rows = await pg.query(db, "SELECT count(*) FROM bld_desk_snapshot") if exists else None
    buildings = await pg.query(db, "SELECT json_agg(to_jsonb(b) ORDER BY id)::text FROM buildings b")
    return await _column_exists(db), await _index_exists(db), runs, rows, buildings


async def _index_exists(db: str) -> bool:
    return await pg.query(db, "SELECT to_regclass('ux_buildings_project_name_norm') IS NOT NULL")


async def _verify_notes(db: str) -> str:
    """Run the pgAdmin verify file; it must never fail. Returns its NOTICE messages (part B)."""
    run = await pg.run_sql_file(db, VERIFY)
    assert run.ok, run.error
    return "\n".join(run.notices)


async def _links(db: str):
    """Building ids/names/projects and their apartment ids — must survive migration and rollback."""
    return await pg.query(db, """
        SELECT json_agg(x ORDER BY x.id)::text FROM (
            SELECT b.id, b.name, b.project_id,
                   (SELECT json_agg(a.id ORDER BY a.id) FROM apartments a WHERE a.building_id = b.id) AS apartments
              FROM buildings b) x""")


async def _latest_run_id(db: str) -> str:
    return await pg.query(db, "SELECT run_id::text FROM bld_desk_run ORDER BY created_at DESC, run_id DESC LIMIT 1")


async def _seed(db: str, test_db) -> dict:
    """Stage-1 database: one parent project, two buildings with two apartments each."""
    parent = Project(name="פרויקט על", is_parent_project=True, is_active=True)
    test_db.add(parent)
    await test_db.flush()
    ids = []
    for name in ("בניין א", "בניין ב"):
        building = Building(name=name, project_id=parent.id, floors_count=1, units_per_floor=2)
        test_db.add(building)
        await test_db.flush()
        test_db.add_all([Apartment(building_id=building.id, floor=1, unit_number=unit) for unit in ("1", "2")])
        ids.append(building.id)
    await test_db.commit()
    await test_db.close()
    # The models already carry the stage-2 column; drop it to get the stage-1 (pre-migration) shape.
    await pg.execute(db, "DROP INDEX IF EXISTS ux_buildings_project_name_norm")
    await pg.execute(db, "ALTER TABLE buildings DROP COLUMN show_in_reception_desk")
    return {"parent": parent.id, "buildings": ids}


async def _migrate(db: str) -> str:
    run = await pg.run_sql_file(db, MIGRATION)
    assert run.ok, run.error
    return await _latest_run_id(db)


async def _assert_rollback_refused(db: str, tmp_path: Path, run_id: str | None, fragment: str) -> None:
    before = await _fingerprint(db)
    run = await pg.run_sql_file(db, _rollback_with(tmp_path, run_id))
    assert not run.ok, "the rollback should have refused"
    assert fragment in run.error, run.error
    assert await _fingerprint(db) == before, "a refused rollback must change nothing"


# ── tests ─────────────────────────────────────────────────────────────────────

async def test_migration_verify_and_rollback_roundtrip(test_engine, test_db, tmp_path):
    db = test_engine.url.database
    ids = await _seed(db, test_db)
    links_before = await _links(db)

    # Verify is safe BEFORE the migration: no bookkeeping tables yet, and it says so.
    assert "SNAPSHOT: not present" in await _verify_notes(db)

    # Stage-1 shape: the new server would refuse to start.
    assert not await _column_exists(db)
    assert any("show_in_reception_desk: column is missing" in p for p in await _mismatches(db))

    run_id = await _migrate(db)

    assert await pg.query(db, """
        SELECT data_type || '/' || is_nullable || '/' || column_default FROM information_schema.columns
         WHERE table_name = 'buildings' AND column_name = 'show_in_reception_desk'""") == "boolean/NO/false"
    assert await pg.query(db, "SELECT count(*) FROM buildings WHERE show_in_reception_desk") == 2  # existing -> TRUE
    assert await _links(db) == links_before                                # ids, names, projects, apartments
    assert await pg.query(db, "SELECT count(*) FROM bld_desk_snapshot WHERE run_id = $1::uuid "
                              "AND show_in_reception_desk", run_id) == 2
    assert await pg.query(db, "SELECT migration_name FROM bld_desk_run WHERE run_id = $1::uuid",
                          run_id) == "buildings_add_show_in_reception_desk"
    assert await _mismatches(db) == []                                     # the new server starts

    # The default really is FALSE for buildings created from now on.
    extra = await pg.query(db, _INSERT_BUILDING, "בניין חדש", ids["parent"])
    assert await pg.query(db, "SELECT show_in_reception_desk FROM buildings WHERE id = $1", extra) is False

    notes = await _verify_notes(db)                                        # part B, right after the migration
    assert "ok=true" in notes and "ok=false" not in notes, notes
    assert "all ok = false" in notes, notes                                # the building added above

    # Re-running is refused and changes nothing.
    before = await _fingerprint(db)
    again = await pg.run_sql_file(db, MIGRATION)
    assert not again.ok and "already exists" in again.error, again.error
    assert await _fingerprint(db) == before

    # A building added since the snapshot makes the rollback refuse (it would lose its state).
    await _assert_rollback_refused(db, tmp_path, run_id, "added since the snapshot")
    await pg.execute(db, "DELETE FROM buildings WHERE id = $1", extra)

    undo = await pg.run_sql_file(db, _rollback_with(tmp_path, run_id))
    assert undo.ok, undo.error
    assert not await _column_exists(db)
    assert await pg.query(db, "SELECT count(*) FROM bld_desk_snapshot WHERE run_id = $1::uuid", run_id) == 2  # kept
    assert not await _index_exists(db)                                     # the index is removed too
    assert await _links(db) == links_before
    assert any("show_in_reception_desk: column is missing" in p for p in await _mismatches(db))
    assert "COLUMN: absent" in await _verify_notes(db)                     # verify still runs after a rollback

    # A second rollback of the same run is refused (the column is gone).
    await _assert_rollback_refused(db, tmp_path, run_id, "does not exist")

    # The migration can run again: a NEW run_id; the old one is no longer accepted.
    second_run = await _migrate(db)
    assert second_run != run_id
    assert await pg.query(db, "SELECT count(*) FROM bld_desk_snapshot") == 4
    assert await pg.query(db, "SELECT count(*) FROM bld_desk_run") == 2
    await _assert_rollback_refused(db, tmp_path, run_id, "is not the latest run")
    final = await pg.run_sql_file(db, _rollback_with(tmp_path, second_run))
    assert final.ok, final.error
    assert not await _column_exists(db)
    assert await _links(db) == links_before


async def test_migration_refuses_when_preconditions_fail(test_engine, test_db):
    db = test_engine.url.database
    ids = await _seed(db, test_db)

    async def assert_refused(fragment: str) -> None:
        before = await _fingerprint(db)
        run = await pg.run_sql_file(db, MIGRATION)
        assert not run.ok, "the migration should have refused"
        assert fragment in run.error, run.error
        assert await _fingerprint(db) == before, "a refused migration must change nothing"
        assert await pg.query(db, "SELECT to_regclass('bld_desk_run')") is None
        assert await pg.query(db, "SELECT to_regclass('bld_desk_snapshot')") is None

    drop_fk = """
        DO $$ DECLARE r record;
        BEGIN
            FOR r IN SELECT c.conname FROM pg_constraint c
                       JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
                      WHERE c.contype = 'f' AND c.conrelid = 'buildings'::regclass AND a.attname = 'project_id'
            LOOP EXECUTE format('ALTER TABLE buildings DROP CONSTRAINT %I', r.conname); END LOOP;
        END $$;"""

    # Stage 1 not applied: project_id still references building_projects.
    await pg.execute(db, drop_fk)
    await pg.execute(db, "ALTER TABLE buildings ADD CONSTRAINT buildings_project_id_fkey "
                         "FOREIGN KEY (project_id) REFERENCES building_projects(id) NOT VALID")
    await assert_refused("stage 1 is not applied")
    await pg.execute(db, drop_fk)
    await pg.execute(db, "ALTER TABLE buildings ADD CONSTRAINT buildings_project_id_fkey "
                         "FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE RESTRICT")

    # Stage 1 not applied: project_id nullable.
    await pg.execute(db, "ALTER TABLE buildings ALTER COLUMN project_id DROP NOT NULL")
    await assert_refused("must be NOT NULL")
    await pg.execute(db, "ALTER TABLE buildings ALTER COLUMN project_id SET NOT NULL")

    # The column already exists.
    await pg.execute(db, "ALTER TABLE buildings ADD COLUMN show_in_reception_desk boolean NOT NULL DEFAULT false")
    await assert_refused("already exists")
    await pg.execute(db, "DROP INDEX IF EXISTS ux_buildings_project_name_norm")
    await pg.execute(db, "ALTER TABLE buildings DROP COLUMN show_in_reception_desk")
    assert ids["buildings"]


async def test_migration_and_rollback_work_when_buildings_is_empty(test_engine, test_db, tmp_path):
    """No precondition requires a building: an empty table migrates, is recorded, and rolls back."""
    db = test_engine.url.database
    ids = await _seed(db, test_db)
    await pg.execute(db, "DELETE FROM apartments")
    await pg.execute(db, "DELETE FROM buildings")
    assert await pg.query(db, "SELECT count(*) FROM buildings") == 0

    run_id = await _migrate(db)
    assert await _column_exists(db)
    assert await pg.query(db, "SELECT count(*) FROM bld_desk_run WHERE run_id = $1::uuid", run_id) == 1
    assert await pg.query(db, "SELECT count(*) FROM bld_desk_snapshot WHERE run_id = $1::uuid", run_id) == 0
    assert await _mismatches(db) == []
    notes = await _verify_notes(db)
    assert "LATEST RUN" in notes and "all ok = true" in notes, notes

    # The default is FALSE for the first building created afterwards, which blocks the rollback.
    extra = await pg.query(db, _INSERT_BUILDING, "ראשון", ids["parent"])
    assert await pg.query(db, "SELECT show_in_reception_desk FROM buildings WHERE id = $1", extra) is False
    await _assert_rollback_refused(db, tmp_path, run_id, "added since the snapshot")
    await pg.execute(db, "DELETE FROM buildings WHERE id = $1", extra)

    undo = await pg.run_sql_file(db, _rollback_with(tmp_path, run_id))
    assert undo.ok, undo.error
    assert not await _column_exists(db)
    assert await pg.query(db, "SELECT count(*) FROM bld_desk_run") == 1      # bookkeeping kept


async def test_rollback_refuses_when_previous_state_is_uncertain(test_engine, test_db, tmp_path):
    db = test_engine.url.database
    ids = await _seed(db, test_db)
    first, second = ids["buildings"]
    run_id = await _migrate(db)

    # No run_id / an unknown run_id.
    await _assert_rollback_refused(db, tmp_path, None, "exactly one run_id")
    await _assert_rollback_refused(db, tmp_path, UNKNOWN_RUN_ID, "is not a run of")

    # A building added since the snapshot.
    extra = await pg.query(db, _INSERT_BUILDING, "חדש", ids["parent"])
    await _assert_rollback_refused(db, tmp_path, run_id, "added since the snapshot")
    await pg.execute(db, "DELETE FROM buildings WHERE id = $1", extra)

    # A building deleted since the snapshot.
    await pg.execute(db, "DELETE FROM apartments WHERE building_id = $1", second)
    await pg.execute(db, "DELETE FROM buildings WHERE id = $1", second)
    await _assert_rollback_refused(db, tmp_path, run_id, "deleted since the snapshot")
    await pg.execute(db, "INSERT INTO buildings (id, name, project_id, floors_count, units_per_floor, "
                         "has_common_areas, created_at, show_in_reception_desk) "
                         "VALUES ($1, 'בניין ב', $2, 1, 2, false, now(), true)", second, ids["parent"])

    # A flag changed since the snapshot (the value would be lost).
    await pg.execute(db, "UPDATE buildings SET show_in_reception_desk = false WHERE id = $1", first)
    await _assert_rollback_refused(db, tmp_path, run_id, "changed since the snapshot")
    await pg.execute(db, "UPDATE buildings SET show_in_reception_desk = true WHERE id = $1", first)

    # Data added after the migration does not block the rollback and is kept.
    await pg.execute(db, "INSERT INTO apartments (building_id, floor, unit_number, is_common_area, created_at) "
                         "VALUES ($1, 2, '3', false, now())", first)
    undo = await pg.run_sql_file(db, _rollback_with(tmp_path, run_id))
    assert undo.ok, undo.error
    assert not await _column_exists(db)
    assert await pg.query(db, "SELECT count(*) FROM apartments WHERE building_id = $1", first) == 3


async def test_scripts_fail_fast_when_buildings_is_in_use(test_engine, test_db, tmp_path):
    """The locks are taken first: while another session writes to buildings, both scripts give up
    after lock_timeout and change nothing."""
    db = test_engine.url.database
    ids = await _seed(db, test_db)

    async def while_busy(path: Path) -> None:
        holder = await pg.connect(db)
        tx = holder.transaction()
        await tx.start()
        try:
            await holder.execute("UPDATE buildings SET name = name WHERE id = $1", ids["buildings"][0])
            before = await _fingerprint(db)
            run = await pg.run_sql_file(db, path)
            assert not run.ok and "lock timeout" in run.error.lower(), run.error
            assert await _fingerprint(db) == before
        finally:
            await tx.rollback()
            await holder.close()

    await while_busy(MIGRATION)
    run_id = await _migrate(db)                      # succeeds once the other session is gone
    await while_busy(_rollback_with(tmp_path, run_id))
    undo = await pg.run_sql_file(db, _rollback_with(tmp_path, run_id))
    assert undo.ok, undo.error


async def test_startup_schema_check_validates_the_new_column(test_engine, test_db):
    db = test_engine.url.database
    await _seed(db, test_db)
    await _migrate(db)
    assert await _mismatches(db) == []

    await pg.execute(db, "ALTER TABLE buildings ALTER COLUMN show_in_reception_desk SET DEFAULT true")
    assert any("default must be FALSE" in p for p in await _mismatches(db))
    await pg.execute(db, "ALTER TABLE buildings ALTER COLUMN show_in_reception_desk SET DEFAULT false")

    await pg.execute(db, "ALTER TABLE buildings ALTER COLUMN show_in_reception_desk DROP NOT NULL")
    assert any("show_in_reception_desk: must be NOT NULL" in p for p in await _mismatches(db))
    await pg.execute(db, "ALTER TABLE buildings ALTER COLUMN show_in_reception_desk SET NOT NULL")

    await pg.execute(db, "DROP INDEX IF EXISTS ux_buildings_project_name_norm")
    await pg.execute(db, "ALTER TABLE buildings DROP COLUMN show_in_reception_desk")
    assert any("column is missing" in p for p in await _mismatches(db))


# ── unique building name per project (normalized) ─────────────────────────────

_NORMALIZED = r"lower(btrim(regexp_replace(name, '\s+', ' ', 'g')))"
_INSERT_PARENT = """
    INSERT INTO projects (name, is_parent_project, is_active, show_in_quotes_tab,
                          budget_monthly, budget_annual, created_at)
    VALUES ($1, true, true, false, 0, 0, now()) RETURNING id"""


async def _insert_refused(db: str, name: str, project_id: int) -> bool:
    try:
        await pg.query(db, _INSERT_BUILDING, name, project_id)
    except asyncpg.UniqueViolationError:
        return True
    return False


async def test_unique_name_per_project_after_normalization(test_engine, test_db):
    db = test_engine.url.database
    ids = await _seed(db, test_db)                       # 'בניין א', 'בניין ב' in the parent project
    await _migrate(db)

    conn = await pg.connect(db)
    try:
        row = await conn.fetchrow("""
            SELECT i.indisunique, i.indisvalid, pg_get_indexdef(i.indexrelid) AS def
              FROM pg_index i WHERE i.indexrelid = 'ux_buildings_project_name_norm'::regclass""")
    finally:
        await conn.close()
    assert row["indisunique"] and row["indisvalid"]
    assert "(project_id, lower(btrim(regexp_replace(" in row["def"], row["def"]

    # Same project: every whitespace variant of an existing name is refused.
    for variant in ("בניין א", "  בניין א", "בניין א  ", "בניין   א", "בניין\tא", " בניין \t א "):
        assert await _insert_refused(db, variant, ids["parent"]), repr(variant)

    # English names: case is ignored as well.
    await pg.query(db, _INSERT_BUILDING, "Area A", ids["parent"])
    assert await _insert_refused(db, "area  a", ids["parent"])
    assert await _insert_refused(db, " AREA A ", ids["parent"])

    # Another project: the same name is allowed.
    other = await pg.query(db, _INSERT_PARENT, "פרויקט על נוסף")
    await pg.query(db, _INSERT_BUILDING, "בניין א", other)
    await pg.query(db, _INSERT_BUILDING, "  Area   A ", other)

    # A different name in the same project is allowed.
    await pg.query(db, _INSERT_BUILDING, "בניין ג", ids["parent"])

    # Renaming onto an existing name is refused too.
    with pytest.raises(asyncpg.UniqueViolationError):
        await pg.execute(db, "UPDATE buildings SET name = ' בניין  ב' WHERE name = 'בניין ג'")


async def test_migration_refuses_existing_duplicates_or_existing_index(test_engine, test_db):
    db = test_engine.url.database
    ids = await _seed(db, test_db)
    first, second = ids["buildings"]

    async def assert_refused(fragment: str) -> None:
        before = await _fingerprint(db)
        run = await pg.run_sql_file(db, MIGRATION)
        assert not run.ok, "the migration should have refused"
        assert fragment in run.error, run.error
        assert await _fingerprint(db) == before, "a refused migration must change nothing"
        assert await pg.query(db, "SELECT to_regclass('bld_desk_run')") is None

    # Two buildings whose names only differ in whitespace/case, in the same project.
    await pg.execute(db, "UPDATE buildings SET name = '  בניין   א ' WHERE id = $1", second)
    await assert_refused("duplicate building names in the same project")
    run = await pg.run_sql_file(db, MIGRATION)
    assert f"buildings {first}, {second}" in run.error, run.error      # the report names both buildings
    await pg.execute(db, "UPDATE buildings SET name = 'בניין ב' WHERE id = $1", second)

    # The same name in DIFFERENT projects is not a duplicate: the migration runs.
    other = await pg.query(db, _INSERT_PARENT, "פרויקט על נוסף")
    await pg.query(db, _INSERT_BUILDING, "בניין א", other)

    # An index with that name already exists.
    await pg.execute(db, f"CREATE INDEX ux_buildings_project_name_norm ON buildings (project_id, {_NORMALIZED})")
    await assert_refused("ux_buildings_project_name_norm already exists")
    await pg.execute(db, "DROP INDEX ux_buildings_project_name_norm")

    await _migrate(db)
    assert await _index_exists(db)


async def test_startup_schema_check_requires_the_unique_name_index(test_engine, test_db):
    db = test_engine.url.database
    await _seed(db, test_db)
    await _migrate(db)
    assert await _mismatches(db) == []

    await pg.execute(db, "DROP INDEX ux_buildings_project_name_norm")
    assert any("ux_buildings_project_name_norm" in p and "missing" in p for p in await _mismatches(db))

    await pg.execute(db, f"CREATE INDEX ux_buildings_project_name_norm ON buildings (project_id, {_NORMALIZED})")
    assert any("must be UNIQUE" in p for p in await _mismatches(db))


async def test_server_normalization_equals_the_index_expression(test_engine):
    """The Python normalization used by the server must give exactly the database index value."""
    from backend.services.building_service import normalize_building_name

    db = test_engine.url.database
    samples = ["אזור א", "  אזור  א ", "אזור\tא", "a\t\n\r\f\vb", "Area A", " AREA   a ", "x\u00a0y",
               "בניין 3", "", "   ", "Ünïcödé  Ä", "ÉCOLE", "a  \t  b  c"]
    for sample in samples:
        expected = await pg.query(db, r"SELECT lower(btrim(regexp_replace($1::text, '\s+', ' ', 'g')))", sample)
        assert normalize_building_name(sample) == expected, repr(sample)


async def test_fresh_database_from_models_has_the_index_and_passes_the_startup_check():
    """A brand-new database built by create_all (no migration) must already match the server."""
    db = await pg.create_db(pg.DB_PREFIX + "fresh_models")
    try:
        await pg.create_all(db, include_legal=False)
        conn = await pg.connect(db)
        try:
            row = await conn.fetchrow("""
                SELECT i.indisunique, i.indisvalid, pg_get_indexdef(i.indexrelid) AS def
                  FROM pg_index i WHERE i.indexrelid = to_regclass('ux_buildings_project_name_norm')""")
            column = await conn.fetchrow("""
                SELECT data_type, is_nullable, column_default FROM information_schema.columns
                 WHERE table_name = 'buildings' AND column_name = 'show_in_reception_desk'""")
        finally:
            await conn.close()
        assert row is not None and row["indisunique"] and row["indisvalid"]
        assert "lower(btrim(regexp_replace((name)::text, '\s+'::text, ' '::text, 'g'::text)))" in row["def"], row["def"]
        assert tuple(column) == ("boolean", "NO", "false")
        assert await _mismatches(db) == []
    finally:
        await pg.drop_db(db)


async def test_migrated_and_fresh_index_definitions_are_identical(test_engine, test_db):
    """The index the migration creates and the one create_all creates are the same."""
    db = test_engine.url.database
    await _seed(db, test_db)
    await _migrate(db)
    migrated = await pg.query(db, "SELECT pg_get_indexdef('ux_buildings_project_name_norm'::regclass)")
    fresh_db = await pg.create_db(pg.DB_PREFIX + "fresh_compare")
    try:
        await pg.create_all(fresh_db, include_legal=False)
        fresh = await pg.query(fresh_db, "SELECT pg_get_indexdef('ux_buildings_project_name_norm'::regclass)")
    finally:
        await pg.drop_db(fresh_db)
    assert migrated == fresh, (migrated, fresh)
