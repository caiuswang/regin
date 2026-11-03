"""A skill deployment row names the directory family it wrote, not an agent.

`pattern_deployments.provider` becomes `target TEXT NOT NULL`: the skill dir
family (claude / kimi / codebuddy / workbuddy / agents) regin wrote the copy
into. Which agents read a target is derived at read time from each provider's
catalog layout, never stored. Codex's only dir is the shared `.agents/skills`,
so its rows become `agents`; every other value keeps its name. A NULL left by
0004's backfill gets the same path inference 0004 used, so no row stays NULL.

Revision ID: 0054
Revises: 0053
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0054"
down_revision: Union[str, Sequence[str], None] = "0053"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_INDEXES = (
    ("idx_pattern_deployments_pattern", "pattern_slug"),
    ("idx_pattern_deployments_project", "project_id"),
    ("idx_pattern_deployments_scope", "scope"),
)


def _columns() -> set[str]:
    return {c["name"] for c in
            sa.inspect(op.get_bind()).get_columns("pattern_deployments")}


def _rebuild(column_ddl: str, column: str, select_expr: str) -> None:
    # SQLite cannot rename a column inside a UNIQUE constraint and change its
    # NOT NULL in place; a batch rebuild would drop AUTOINCREMENT.
    op.execute(f"""
        CREATE TABLE pattern_deployments_new (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            pattern_slug    TEXT NOT NULL,
            scope           TEXT NOT NULL,
            project_id      INTEGER,
            {column_ddl},
            deployed_path   TEXT NOT NULL,
            deployed_at     TEXT NOT NULL DEFAULT (datetime('now')),
            deployed_by     INTEGER,
            UNIQUE(pattern_slug, scope, project_id, {column})
        )""")
    # A NULL row and an explicit row for one dir could coexist under the old
    # key (NULL never collides); both now map to one target. Keep the newest,
    # explicitly: NULL project_ids would let global duplicates past UNIQUE.
    op.execute(f"""
        INSERT INTO pattern_deployments_new
            (id, pattern_slug, scope, project_id, {column},
             deployed_path, deployed_at, deployed_by)
        SELECT id, pattern_slug, scope, project_id, mapped,
               deployed_path, deployed_at, deployed_by
        FROM (
            SELECT *, ROW_NUMBER() OVER (
                       PARTITION BY pattern_slug, scope, IFNULL(project_id, -1), mapped
                       ORDER BY id DESC) AS rn
            FROM (SELECT *, {select_expr} AS mapped FROM pattern_deployments)
        )
        WHERE rn = 1""")
    op.execute("DROP TABLE pattern_deployments")
    op.execute("ALTER TABLE pattern_deployments_new RENAME TO pattern_deployments")
    for name, col in _INDEXES:
        op.execute(f"CREATE INDEX IF NOT EXISTS {name} ON pattern_deployments({col})")


def upgrade() -> None:
    if "target" in _columns():
        return
    _rebuild("target          TEXT NOT NULL", "target", """CASE
            WHEN provider = 'codex' THEN 'agents'
            WHEN provider IS NOT NULL THEN provider
            WHEN deployed_path LIKE '%/.agents/%'    THEN 'agents'
            WHEN deployed_path LIKE '%/.codex/%'     THEN 'agents'
            WHEN deployed_path LIKE '%/.kimi-code/%' THEN 'kimi'
            WHEN deployed_path LIKE '%/.codebuddy/%' THEN 'codebuddy'
            WHEN deployed_path LIKE '%/.workbuddy/%' THEN 'workbuddy'
            ELSE 'claude'
        END""")


def downgrade() -> None:
    if "provider" in _columns():
        return
    _rebuild("provider        TEXT", "provider",
             "CASE WHEN target = 'agents' THEN 'codex' ELSE target END")
