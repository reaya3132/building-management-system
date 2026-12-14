"""allow_multiple_reports_per_type.sql, its rollback and verify file on a real PostgreSQL
(TEST_POSTGRES_URL only; every test uses its own throw-away database).

- existing rows are kept, and several reports of a type for one building become possible,
  also without a building; running it again is harmless;
- the result is exactly the schema the models declare, and the verify file passes;
- it needs the reports stage first;
- the rollback restores the limit, and refuses while several reports of a type exist.
"""
from __future__ import annotations

import pytest

from backend.tests.postgres import pg_utils as pg
from backend.tests.postgres.pg_utils import MIGRATIONS
from backend.tests.postgres.test_periodic_reports_migration_pg import (  # noqa: F401
    MIGRATION as REPORTS, OWN_SCHEMA, _report, _rows, dbs)
from backend.tests.postgres.test_report_folders_migration_pg import _ok

pytestmark = pytest.mark.asyncio

NAME = "allow_multiple_reports_per_type"
MIGRATION = MIGRATIONS / f"{NAME}.sql"
ROLLBACK = MIGRATIONS / f"rollback_{NAME}.sql"
VERIFY = MIGRATIONS / f"verify_{NAME}.sql"


async def _count(db: str) -> int:
    return await pg.query(db, "SELECT count(*) FROM periodic_reports")


async def test_keeps_rows_and_allows_several(dbs):  # noqa: F811
    db = await dbs("multi")
    await _ok(db, REPORTS)
    u, b, _ft, rt1, _rt2, f = await _rows(db)
    await _report(db, f, rt1, u, building=b)
    await _report(db, f, rt1, u)
    with pytest.raises(Exception, match="ux_periodic_reports_type_building"):
        await _report(db, f, rt1, u, building=b)
    before = await pg.query(db, "SELECT string_agg(r::text, '|' ORDER BY id) FROM periodic_reports r")
    for _ in range(2):      # the second run is harmless
        await _ok(db, MIGRATION)
    assert await pg.query(db, "SELECT string_agg(r::text, '|' ORDER BY id) FROM periodic_reports r") == before
    await _report(db, f, rt1, u, building=b)
    await _report(db, f, rt1, u)
    assert await _count(db) == 4
    run = await _ok(db, VERIFY)
    assert any("ALL CHECKS PASSED" in n for n in run.notices), run.notices


async def test_needs_the_reports_stage_first(dbs):  # noqa: F811
    db = await dbs("multi_first")
    run = await pg.run_sql_file(db, MIGRATION)
    assert not run.ok and "add_periodic_reports.sql" in run.error


async def test_verify_fails_before_the_migration(dbs):  # noqa: F811
    db = await dbs("multi_verify")
    await _ok(db, REPORTS)
    run = await pg.run_sql_file(db, VERIFY)
    assert not run.ok and "ix_periodic_reports_folder_type_building" in run.error


async def test_rollback_restores_the_limit_or_refuses(dbs):  # noqa: F811
    db = await dbs("multi_back")
    await _ok(db, REPORTS)
    original = await pg.query(db, OWN_SCHEMA)
    await _ok(db, MIGRATION)
    migrated = await pg.query(db, OWN_SCHEMA)
    u, b, _ft, rt1, _rt2, f = await _rows(db)
    await _report(db, f, rt1, u, building=b)
    second = await _report(db, f, rt1, u, building=b)
    run = await pg.run_sql_file(db, ROLLBACK)
    assert not run.ok and "Several reports of one type exist" in run.error and str(second) in run.error
    assert await pg.query(db, OWN_SCHEMA) == migrated and await _count(db) == 2      # nothing changed
    await pg.execute(db, f"DELETE FROM periodic_reports WHERE id = {second}")
    await _ok(db, ROLLBACK)
    assert await pg.query(db, OWN_SCHEMA) == original
    with pytest.raises(Exception, match="ux_periodic_reports_type_building"):
        await _report(db, f, rt1, u, building=b)
