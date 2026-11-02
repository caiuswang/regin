"""Features can be archived; the session list's sort gets a full-key index.

`features.archived_at` is NULL for a live feature and the archive instant for
an archived one. It is the only stored archive state: tasks, defects and
sessions derive theirs from the feature they belong to, and every existing row
reads as live because the column is added NULL.

`idx_sessions_last_seen_trace` replaces `idx_sessions_last_seen`. The list
pages by `(last_seen DESC, trace_id DESC)`; with only `last_seen` indexed
SQLite sorted the whole table in a temp B-tree, evaluating the row's
correlated `turn_state` / `plans` subqueries for every session before the
LIMIT could stop it. The new index is a superset of the old one, which is why
the old one is dropped rather than kept beside it.

Revision ID: 0052
Revises: 0051
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0052"
down_revision: Union[str, Sequence[str], None] = "0051"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if "archived_at" not in _columns("features"):
        op.add_column("features", sa.Column("archived_at", sa.Text(),
                                            nullable=True))
    op.execute("CREATE INDEX IF NOT EXISTS idx_sessions_last_seen_trace"
               " ON sessions(last_seen DESC, trace_id DESC)")
    op.execute("DROP INDEX IF EXISTS idx_sessions_last_seen")


def downgrade() -> None:
    op.execute("CREATE INDEX IF NOT EXISTS idx_sessions_last_seen"
               " ON sessions(last_seen DESC)")
    op.execute("DROP INDEX IF EXISTS idx_sessions_last_seen_trace")
    # Plain DROP COLUMN, not a batch rebuild: the rebuild loses AUTOINCREMENT
    # and a rolled-back install would hand deleted feature ids out again.
    if "archived_at" in _columns("features"):
        op.execute("ALTER TABLE features DROP COLUMN archived_at")
