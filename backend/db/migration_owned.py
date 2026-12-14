"""Tables (and constraints and indexes) that ONLY a SQL migration creates on an existing database.

Startup ``create_all`` (backend/db/init_db.py) skips these on a database that
already exists, so the migration in backend/migrations/ is the only thing that
creates them there, with its ownership marker (a COMMENT the rollback relies on).
The startup schema check (backend/db/schema_check.py) refuses to start while any
of them, or its marker, is missing, and names the migration to run.

On a brand-new database (no ``buildings`` table yet) startup builds every table
from the models, these included, and then writes the same markers, so a fresh
install ends in exactly the state the migrations produce. SQLite tests build the
schema straight from the models and are not affected.

Add an entry when a new migration owns a table; keep the order of the migrations.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class OwnedMigration:
    name: str                                  # also the marker: 'owner:<name>'
    tables: tuple[str, ...]
    # (table, constraint) pairs the migration adds to a table it does not own.
    constraints: tuple[tuple[str, str], ...] = ()
    indexes: tuple[str, ...] = ()              # indexes it adds to a table it does not own

    @property
    def marker(self) -> str:
        return f"owner:{self.name}"

    @property
    def path(self) -> str:
        return f"backend/migrations/{self.name}.sql"


MIGRATION_OWNED: tuple[OwnedMigration, ...] = (
    OwnedMigration("add_report_checklist_catalog",
                   ("checklist_items", "checklist_item_default_assignees")),
    OwnedMigration("add_checklist_folder_report_links",
                   ("checklist_folder_type_report_types",),
                   (("checklist_items", "uq_checklist_items_id_type"),)),
    OwnedMigration("add_report_folders",
                   ("report_folders", "report_folder_addresses")),
    OwnedMigration("checklist_reminder_days_limit", (),
                   (("checklist_items", "ck_checklist_items_reminder_days_range"),)),
    OwnedMigration("add_periodic_reports",
                   ("periodic_reports", "periodic_report_assignees", "report_cycles", "report_cycle_assignees")),
    OwnedMigration("allow_multiple_reports_per_type", (),
                   indexes=("ix_periodic_reports_folder_type_building",)),
)

MIGRATION_OWNED_TABLES: frozenset[str] = frozenset(t for m in MIGRATION_OWNED for t in m.tables)
