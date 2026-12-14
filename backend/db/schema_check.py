"""Startup schema-compatibility check (PostgreSQL only).

The server refuses to start against a database whose structure does not match
what this code version requires. Each requirement maps to a documented SQL
migration in backend/migrations/, which is run manually (never at startup).

Only what this version depends on is required. Extra columns/tables are allowed
(e.g. the legacy backup column or a future ``projects.building_id``), so a later
cleanup or an additive future migration does not break the check.
"""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from backend.db.migration_owned import MIGRATION_OWNED

BUILDINGS_MIGRATION = "backend/migrations/buildings_link_to_projects.sql"
SHOW_IN_DESK_MIGRATION = "backend/migrations/buildings_add_show_in_reception_desk.sql"
_PENDING_MIGRATIONS = f"{BUILDINGS_MIGRATION}, then {SHOW_IN_DESK_MIGRATION}"


class SchemaMismatchError(RuntimeError):
    """The database structure does not match this code version."""


_PROJECT_ID_COLUMN = text(
    """
    SELECT data_type, is_nullable
    FROM information_schema.columns
    WHERE table_schema = current_schema()
      AND table_name = 'buildings' AND column_name = 'project_id'
    """
)

_SHOW_IN_DESK_COLUMN = text(
    """
    SELECT data_type, is_nullable, column_default
    FROM information_schema.columns
    WHERE table_schema = current_schema()
      AND table_name = 'buildings' AND column_name = 'show_in_reception_desk'
    """
)

# Building names are unique per project after normalization (stage 2 migration).
UNIQUE_NAME_INDEX = "ux_buildings_project_name_norm"
_UNIQUE_NAME_INDEX = text(
    """
    SELECT i.indisunique, i.indisvalid
    FROM pg_index i
    WHERE i.indexrelid = to_regclass(:name)
      AND i.indrelid = to_regclass('buildings')
    """
)

# Foreign keys defined on exactly the buildings.project_id column, with the
# referenced table/column and the ON DELETE action ('r' = RESTRICT).
_PROJECT_ID_FOREIGN_KEYS = text(
    """
    SELECT c.conname,
           c.confrelid::regclass::text AS ref_table,
           ra.attname AS ref_column,
           c.confdeltype::text AS confdeltype
    FROM pg_constraint c
    JOIN pg_attribute la ON la.attrelid = c.conrelid AND la.attnum = c.conkey[1]
    JOIN pg_attribute ra ON ra.attrelid = c.confrelid AND ra.attnum = c.confkey[1]
    WHERE c.contype = 'f'
      AND c.conrelid = to_regclass('buildings')
      AND array_length(c.conkey, 1) = 1
      AND la.attname = 'project_id'
    """
)

# Any index whose leading column is buildings.project_id.
_PROJECT_ID_INDEX = text(
    """
    SELECT 1
    FROM pg_index i
    JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = i.indkey[0]
    WHERE i.indrelid = to_regclass('buildings') AND a.attname = 'project_id'
    LIMIT 1
    """
)

# Business links to buildings that must keep pointing at buildings.id.
_BUILDING_LINKS = text(
    """
    SELECT c.conrelid::regclass::text AS from_table, la.attname AS from_column
    FROM pg_constraint c
    JOIN pg_attribute la ON la.attrelid = c.conrelid AND la.attnum = c.conkey[1]
    WHERE c.contype = 'f' AND c.confrelid = to_regclass('buildings')
    """
)
_REQUIRED_BUILDING_LINKS = {("apartments", "building_id"), ("tasks", "building_id")}


_TABLE_MARKER = text("SELECT obj_description(to_regclass(:t), 'pg_class')")
_CONSTRAINT_MARKER = text(
    """
    SELECT coalesce(obj_description(c.oid, 'pg_constraint'), '')
    FROM pg_constraint c
    WHERE c.conrelid = to_regclass(:t) AND c.conname = :c
    """
)


async def _migration_owned_mismatches(conn: AsyncConnection) -> list[str]:
    """Every table / constraint / index a SQL migration owns must exist with its marker
    (backend/db/migration_owned.py); startup never creates them on an existing database."""
    problems: list[str] = []
    for m in MIGRATION_OWNED:
        for table in m.tables:
            if not await _table_exists(conn, table):
                problems.append(f"{table}: table is missing (run {m.path})")
            elif (await conn.execute(_TABLE_MARKER, {"t": table})).scalar() != m.marker:
                problems.append(f"{table}: not created by {m.path} (marker '{m.marker}' missing)")
        for table, constraint in m.constraints:
            marker = (await conn.execute(_CONSTRAINT_MARKER, {"t": table, "c": constraint})).scalar()
            if marker is None:
                problems.append(f"{table}.{constraint}: constraint is missing (run {m.path})")
            elif marker != m.marker:
                problems.append(f"{table}.{constraint}: not created by {m.path} (marker '{m.marker}' missing)")
        for index in m.indexes:
            if not await _table_exists(conn, index):   # to_regclass finds any relation
                problems.append(f"{index}: index is missing (run {m.path})")
            elif (await conn.execute(_TABLE_MARKER, {"t": index})).scalar() != m.marker:
                problems.append(f"{index}: not created by {m.path} (marker '{m.marker}' missing)")
    return problems


async def _table_exists(conn: AsyncConnection, name: str) -> bool:
    return (await conn.execute(text("SELECT to_regclass(:n) IS NOT NULL"), {"n": name})).scalar()


async def find_schema_mismatches(conn: AsyncConnection) -> list[str]:
    """Return a human-readable list of every mismatch (empty == compatible)."""
    problems: list[str] = []

    column = (await conn.execute(_PROJECT_ID_COLUMN)).first()
    if column is None:
        return ["buildings.project_id: column is missing"]
    if column.data_type != "integer":
        problems.append(f"buildings.project_id: expected type integer, found {column.data_type}")
    if column.is_nullable != "NO":
        problems.append("buildings.project_id: must be NOT NULL")

    foreign_keys = (await conn.execute(_PROJECT_ID_FOREIGN_KEYS)).all()
    to_projects = [fk for fk in foreign_keys if fk.ref_table == "projects" and fk.ref_column == "id"]
    others = [fk for fk in foreign_keys if fk not in to_projects]
    if not to_projects:
        problems.append("buildings.project_id: missing foreign key to projects.id")
    for fk in to_projects:
        if fk.confdeltype != "r":
            problems.append(f"buildings.project_id: foreign key {fk.conname} must be ON DELETE RESTRICT")
    for fk in others:
        problems.append(
            f"buildings.project_id: unexpected foreign key {fk.conname} to {fk.ref_table}.{fk.ref_column} "
            "(the old link to building_projects must be removed)"
        )

    if (await conn.execute(_PROJECT_ID_INDEX)).first() is None:
        problems.append("buildings.project_id: index is missing")

    show_column = (await conn.execute(_SHOW_IN_DESK_COLUMN)).first()
    if show_column is None:
        problems.append("buildings.show_in_reception_desk: column is missing")
    else:
        if show_column.data_type != "boolean":
            problems.append(
                f"buildings.show_in_reception_desk: expected type boolean, found {show_column.data_type}"
            )
        if show_column.is_nullable != "NO":
            problems.append("buildings.show_in_reception_desk: must be NOT NULL")
        if show_column.column_default != "false":
            problems.append(
                "buildings.show_in_reception_desk: default must be FALSE "
                f"(found {show_column.column_default})"
            )

    name_index = (await conn.execute(_UNIQUE_NAME_INDEX, {"name": UNIQUE_NAME_INDEX})).first()
    if name_index is None:
        problems.append(f"buildings: unique index {UNIQUE_NAME_INDEX} (project_id + normalized name) is missing")
    elif not (name_index.indisunique and name_index.indisvalid):
        problems.append(f"buildings: index {UNIQUE_NAME_INDEX} must be UNIQUE and valid")

    links = {(row.from_table, row.from_column) for row in (await conn.execute(_BUILDING_LINKS)).all()}
    for table, col in sorted(_REQUIRED_BUILDING_LINKS - links):
        problems.append(f"{table}.{col}: missing foreign key to buildings.id")

    problems.extend(await _migration_owned_mismatches(conn))
    return problems


async def verify_schema(conn: AsyncConnection) -> None:
    """Raise SchemaMismatchError (stopping startup) when the schema is incompatible.

    Skipped on non-PostgreSQL backends (SQLite tests build the schema from the
    models) and on a brand-new database with no ``buildings`` table yet
    (create_all then builds it from the current models, which already match).
    """
    if conn.dialect.name != "postgresql":
        return
    if not await _table_exists(conn, "buildings"):
        return
    problems = await find_schema_mismatches(conn)
    if problems:
        details = "\n  - ".join(problems)
        raise SchemaMismatchError(
            "Database schema does not match this server version. "
            f"Run the pending migrations ({_PENDING_MIGRATIONS}, and any migration named below) "
            f"before starting the server.\n  - {details}"
        )
