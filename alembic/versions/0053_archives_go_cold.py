"""Archived work can move out of the hot database into a registered package.

`archive_packages` is the one registry of cold packages: the zip under
`settings.archive.dir` is only a file, this row is what says it holds the only
copy. `features.cold_package_id` and `sessions.cold_package_id` point a stub
row at the package holding its detail — two axes, two columns. Existing rows
read as hot because both columns are added NULL.

Revision ID: 0053
Revises: 0052
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0053"
down_revision: Union[str, Sequence[str], None] = "0052"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS archive_packages (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            kind            TEXT NOT NULL,
            subject         TEXT NOT NULL,
            dir             TEXT NOT NULL,
            path            TEXT NOT NULL,
            sha256          TEXT NOT NULL,
            byte_size       INTEGER NOT NULL,
            format          TEXT NOT NULL,
            schema_revision TEXT NOT NULL,
            row_counts_json TEXT NOT NULL DEFAULT '{}',
            created_at      TEXT NOT NULL,
            restored_at     TEXT
        )""")
    for table in ("features", "sessions"):
        if "cold_package_id" not in _columns(table):
            op.add_column(table, sa.Column("cold_package_id", sa.Integer(),
                                           nullable=True))
    op.execute("CREATE INDEX IF NOT EXISTS idx_sessions_cold_package"
               " ON sessions(cold_package_id)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_sessions_cold_package")
    # Plain DROP COLUMN, not a batch rebuild: the rebuild loses AUTOINCREMENT.
    for table in ("sessions", "features"):
        if "cold_package_id" in _columns(table):
            op.execute(f"ALTER TABLE {table} DROP COLUMN cold_package_id")
    op.execute("DROP TABLE IF EXISTS archive_packages")
