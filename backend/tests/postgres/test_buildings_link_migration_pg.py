"""buildings_link_to_projects.sql, its rollback and the startup schema check on a real
PostgreSQL (TEST_POSTGRES_URL only).

Starting from today's production shape (buildings.project_id -> building_projects,
nullable, no backup column) with real rows, the migration relinks every building to
its parent project, keeps every id and link, satisfies the startup schema check, and
refuses unsafe runs; the rollback restores the previous link and refuses whenever the
previous state can't be restored with certainty.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from backend.db.migration_owned import MIGRATION_OWNED
from backend.db.schema_check import find_schema_mismatches
from backend.models.project import Project
from backend.models.user import User, UserRole
from backend.tests.postgres import pg_utils as pg
from backend.tests.postgres.pg_utils import MIGRATIONS

pytestmark = pytest.mark.asyncio

MIGRATION = MIGRATIONS / "buildings_link_to_projects.sql"
ROLLBACK = MIGRATIONS / "rollback_buildings_link_to_projects.sql"
TARGET_PLACEHOLDER = "-- INSERT INTO migration_target (project_id) VALUES (<projects.id>);"

_OLD_SHAPE = """
DO $$
DECLARE r record;
BEGIN
    FOR r IN SELECT c.conname FROM pg_constraint c
               JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
              WHERE c.contype = 'f' AND c.conrelid = 'buildings'::regclass AND a.attname = 'project_id'
    LOOP
        EXECUTE format('ALTER TABLE buildings DROP CONSTRAINT %I', r.conname);
    END LOOP;
END $$;
ALTER TABLE buildings ALTER COLUMN project_id DROP NOT NULL;
ALTER TABLE buildings DROP COLUMN legacy_building_project_id;
DROP INDEX IF EXISTS ux_buildings_project_name_norm;
ALTER TABLE buildings DROP COLUMN IF EXISTS show_in_reception_desk;
ALTER TABLE buildings ADD CONSTRAINT buildings_project_id_fkey
    FOREIGN KEY (project_id) REFERENCES building_projects(id);
"""


def _migration_with(tmp_path: Path, targets: list[int]) -> Path:
    """A copy of the migration with section 0 filled (one INSERT per given target id)."""
    text = MIGRATION.read_text(encoding="utf-8")
    assert TARGET_PLACEHOLDER in text
    inserts = "\n".join(f"INSERT INTO migration_target (project_id) VALUES ({t});" for t in targets)
    path = tmp_path / "buildings_link_to_projects_filled.sql"
    path.write_text(text.replace(TARGET_PLACEHOLDER, inserts), encoding="utf-8")
    return path


async def _fk_target(db: str) -> str | None:
    return await pg.query(db, """
        SELECT c.confrelid::regclass::text FROM pg_constraint c
          JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
         WHERE c.contype = 'f' AND c.conrelid = 'buildings'::regclass AND a.attname = 'project_id'""")


async def _has_backup_column(db: str) -> bool:
    return bool(await pg.query(db, "SELECT count(*) FROM information_schema.columns "
                                   "WHERE table_name = 'buildings' AND column_name = 'legacy_building_project_id'"))


async def _mismatches(db: str) -> list[str]:
    """Startup-check problems that stage 1 is responsible for.

    The check also requires buildings.show_in_reception_desk and the unique-name index
    (stage 2), which stage 1 alone never creates; those are covered by the stage-2 test.
    Migration-owned tables (checklists) have their own tests; this database is built by
    create_all, without their markers.
    """
    engine = create_async_engine(pg.sqlalchemy_url(db), poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            problems = await find_schema_mismatches(conn)
    finally:
        await engine.dispose()
    return [p for p in problems
            if "show_in_reception_desk" not in p and "ux_buildings_project_name_norm" not in p
            and not any(m.path in p for m in MIGRATION_OWNED)]


async def _seed(db: str, test_db) -> dict:
    """Old-shape database with 2 buildings in one desk project, apartments, a task link
    and a per-building desk permission. Returns the ids."""
    parent = Project(name="פרויקט על", is_parent_project=True, is_active=True)
    regular = Project(name="פרויקט רגיל", is_parent_project=False, is_active=True)
    user = User(email="u@x.io", full_name="u", password_hash="x", role=UserRole.MEMBER.value,
                is_active=True, email_verified=True)
    test_db.add_all([parent, regular, user])
    await test_db.commit()
    ids = {"parent": parent.id, "regular": regular.id, "user": user.id}
    await test_db.close()

    await pg.execute(db, _OLD_SHAPE)
    ids["desk_project"] = await pg.query(
        db, "INSERT INTO building_projects (name, created_at) VALUES ('מתחם', now()) RETURNING id")
    ids["buildings"] = []
    for name in ("בניין א", "בניין ב"):
        bid = await pg.query(db, """
            INSERT INTO buildings (name, project_id, floors_count, units_per_floor, has_common_areas, created_at)
            VALUES ($1, $2, 1, 2, false, now()) RETURNING id""", name, ids["desk_project"])
        ids["buildings"].append(bid)
        for unit in ("1", "2"):
            await pg.execute(db, """
                INSERT INTO apartments (building_id, floor, unit_number, is_common_area, created_at)
                VALUES ($1, 1, $2, false, now())""", bid, unit)
    await pg.execute(db, """
        INSERT INTO iam_resource_policies (user_id, resource_type, resource_id, action, effect, created_at, updated_at)
        VALUES ($1, 'building_reception', $2, 'read', 'allow', now(), now())""", user.id, str(ids["buildings"][0]))
    return ids


async def _links(db: str) -> list:
    return await pg.query(db, """
        SELECT json_agg(x ORDER BY x.id)::text FROM (
            SELECT b.id, b.name,
                   (SELECT json_agg(a.id ORDER BY a.id) FROM apartments a WHERE a.building_id = b.id) AS apartments,
                   (SELECT count(*) FROM iam_resource_policies r
                     WHERE r.resource_type = 'building_reception' AND r.resource_id = b.id::text) AS policies
              FROM buildings b) x""")


async def test_migration_relinks_keeps_data_and_rollback_restores(test_engine, test_db, tmp_path):
    db = test_engine.url.database
    ids = await _seed(db, test_db)
    links_before = await _links(db)
    assert await _fk_target(db) == "building_projects"
    assert await _mismatches(db)  # the new server would refuse to start

    filled = _migration_with(tmp_path, [ids["parent"]])
    run = await pg.run_sql_file(db, filled)
    assert run.ok, run.error

    assert await _fk_target(db) == "projects"
    assert await _mismatches(db) == []  # the new server starts
    assert await pg.query(db, "SELECT count(*) FROM buildings WHERE project_id = $1", ids["parent"]) == 2
    assert await pg.query(db, "SELECT count(DISTINCT legacy_building_project_id) FROM buildings") == 1
    assert await _links(db) == links_before  # ids, apartments, permissions untouched

    # Re-running is refused and changes nothing.
    again = await pg.run_sql_file(db, filled)
    assert not again.ok and "already migrated" in again.error.lower()

    # The database itself enforces the rules now.
    with pytest.raises(Exception):
        await pg.execute(db, "UPDATE buildings SET project_id = NULL")
    with pytest.raises(Exception):
        await pg.execute(db, "DELETE FROM projects WHERE id = $1", ids["parent"])

    undo = await pg.run_sql_file(db, ROLLBACK)
    assert undo.ok, undo.error
    assert await _fk_target(db) == "building_projects"
    assert not await _has_backup_column(db)
    assert await pg.query(db, "SELECT count(*) FROM buildings WHERE project_id = $1", ids["desk_project"]) == 2
    assert await _links(db) == links_before
    assert await _mismatches(db)  # back to the old shape: the new server refuses again

    # The snapshot was archived, so the migration can run again.
    rerun = await pg.run_sql_file(db, filled)
    assert rerun.ok, rerun.error


async def test_migration_refuses_incomplete_or_wrong_mapping(test_engine, test_db, tmp_path):
    db = test_engine.url.database
    ids = await _seed(db, test_db)
    first, second = ids["buildings"]

    async def assert_unchanged() -> None:
        assert await _fk_target(db) == "building_projects"
        assert not await _has_backup_column(db)
        assert await pg.query(db, "SELECT to_regclass('bld_link_snapshot_20261203')") is None

    cases = [
        ([], "exactly one target"),
        ([ids["parent"], ids["parent"]], "exactly one target"),
        ([ids["regular"]], "active parent project"),
        ([999999], "active parent project"),
    ]
    for targets, expected in cases:
        run = await pg.run_sql_file(db, _migration_with(tmp_path, targets) if targets else MIGRATION)
        assert not run.ok, targets
        assert expected in run.error, (targets, run.error)
        await assert_unchanged()

    # Buildings spread over two desk projects -> refused.
    other_desk = await pg.query(
        db, "INSERT INTO building_projects (name, created_at) VALUES ('מתחם 2', now()) RETURNING id")
    await pg.execute(db, "UPDATE buildings SET project_id = $1 WHERE id = $2", other_desk, second)
    run = await pg.run_sql_file(db, _migration_with(tmp_path, [ids["parent"]]))
    assert not run.ok and "different desk projects" in run.error, run.error
    await assert_unchanged()

    # A building without a desk project -> refused.
    await pg.execute(db, "UPDATE buildings SET project_id = NULL WHERE id = $1", second)
    run = await pg.run_sql_file(db, _migration_with(tmp_path, [ids["parent"]]))
    assert not run.ok and "without an existing desk project" in run.error, run.error
    await assert_unchanged()


async def test_rollback_refuses_when_previous_state_is_uncertain(test_engine, test_db, tmp_path):
    db = test_engine.url.database
    ids = await _seed(db, test_db)
    first, second = ids["buildings"]
    run = await pg.run_sql_file(db, _migration_with(tmp_path, [ids["parent"]]))
    assert run.ok, run.error

    other_parent = await pg.query(db, """
        INSERT INTO projects (name, is_parent_project, is_active, show_in_quotes_tab,
                              budget_monthly, budget_annual, created_at)
        VALUES ('פרויקט על נוסף', true, true, false, 0, 0, now()) RETURNING id""")

    async def refused(fragment: str) -> None:
        undo = await pg.run_sql_file(db, ROLLBACK)
        assert not undo.ok
        assert fragment in undo.error, undo.error
        assert await _fk_target(db) == "projects"  # nothing changed
        assert await _has_backup_column(db)

    # A building moved by a direct database write.
    await pg.execute(db, "UPDATE buildings SET project_id = $1 WHERE id = $2", other_parent, first)
    await refused("project changed")
    await pg.execute(db, "UPDATE buildings SET project_id = $1 WHERE id = $2", ids["parent"], first)

    # The backup column was changed.
    await pg.execute(db, "UPDATE buildings SET legacy_building_project_id = NULL WHERE id = $1", first)
    await refused("backup column changed")
    await pg.execute(db, "UPDATE buildings SET legacy_building_project_id = $1 WHERE id = $2",
                     ids["desk_project"], first)

    # A building created after the migration has no previous link.
    extra = await pg.query(db, """
        INSERT INTO buildings (name, project_id, floors_count, units_per_floor, has_common_areas, created_at)
        VALUES ('חדש', $1, 1, 1, false, now()) RETURNING id""", ids["parent"])
    await refused("created after the migration")
    await pg.execute(db, "DELETE FROM buildings WHERE id = $1", extra)

    # An apartment moved to another building.
    apt = await pg.query(db, "SELECT min(id) FROM apartments WHERE building_id = $1", first)
    await pg.execute(db, "UPDATE apartments SET building_id = $1 WHERE id = $2", second, apt)
    await refused("apartments moved")
    await pg.execute(db, "UPDATE apartments SET building_id = $1 WHERE id = $2", first, apt)

    # Data added after the migration does not block the rollback and is kept.
    await pg.execute(db, """
        INSERT INTO apartments (building_id, floor, unit_number, is_common_area, created_at)
        VALUES ($1, 2, '3', false, now())""", first)
    undo = await pg.run_sql_file(db, ROLLBACK)
    assert undo.ok, undo.error
    assert await pg.query(db, "SELECT count(*) FROM apartments WHERE building_id = $1", first) == 3
