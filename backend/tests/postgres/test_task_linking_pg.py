"""Regression of test_task_linking against the migrated PostgreSQL schema (real FKs,
real FOR UPDATE, real transactions). TEST_POSTGRES_URL only."""
from backend.tests.test_task_linking import *  # noqa: F401,F403
