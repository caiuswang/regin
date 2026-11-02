"""Images become attachments: a pipeline row can carry any file.

The four image tables are rebuilt under their attachment names with two new
columns — `kind` (`image` when the bytes sniff as one, else `file`) and
`filename` — and every existing row is copied across as `kind='image'`,
`filename='image-<idx>.<subtype>'`, idx and bytes untouched. Rebuilt rather
than `ALTER TABLE … RENAME` so the constraint and index names match what
`db/schema.sql` creates on a fresh install. Each owner's `image_high_water`
is renamed `attachment_high_water`; its value carries over.

Revision ID: 0051
Revises: 0050
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0051"
down_revision: Union[str, Sequence[str], None] = "0050"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

#: (old table, new table, owner column, owner table, FK clause, index name)
_TABLES = (
    ("feature_images", "feature_attachments", "feature_id", "features", "",
     "idx_feature_attachments_feature"),
    ("agent_task_images", "agent_task_attachments", "task_id", "agent_tasks",
     "", "idx_agent_task_attachments_task"),
    ("defect_images", "defect_attachments", "defect_id", "defects",
     " REFERENCES defects(id) ON DELETE CASCADE",
     "idx_defect_attachments_defect"),
    ("comment_images", "comment_attachments", "comment_id", "comments",
     " REFERENCES comments(id) ON DELETE CASCADE",
     "ix_comment_attachments_comment_id"),
)


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _create(new: str, owner_col: str, fk: str, index: str) -> None:
    op.execute(f"""
        CREATE TABLE {new} (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            {owner_col} INTEGER NOT NULL{fk},
            idx        INTEGER NOT NULL,
            kind       TEXT NOT NULL,
            filename   TEXT NOT NULL,
            media_type TEXT NOT NULL,
            bytes      BLOB NOT NULL,
            byte_size  INTEGER NOT NULL,
            sha256     TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            CONSTRAINT uq_{new}_idx UNIQUE ({owner_col}, idx)
        )""")
    op.execute(f"CREATE INDEX {index} ON {new}({owner_col})")


def _rename_high_water(owner: str, old: str, new: str) -> None:
    if owner not in _tables() or old not in _columns(owner):
        return
    if new not in _columns(owner):
        op.execute(f"ALTER TABLE {owner} RENAME COLUMN {old} TO {new}")
        return
    op.execute(f"UPDATE {owner} SET {new} = max({new}, {old})")
    op.execute(f"ALTER TABLE {owner} DROP COLUMN {old}")


def _copy_images(old: str, new: str, owner_col: str) -> None:
    op.execute(f"""
        INSERT OR IGNORE INTO {new} (id, {owner_col}, idx, kind, filename,
                                     media_type, bytes, byte_size, sha256,
                                     created_at)
        SELECT id, {owner_col}, idx, 'image',
               'image-' || idx || '.' ||
                   substr(media_type, instr(media_type, '/') + 1),
               media_type, bytes, byte_size, sha256, created_at
        FROM {old}""")
    op.execute(f"DROP TABLE {old}")


def upgrade() -> None:
    for old, new, owner_col, owner, fk, index in _TABLES:
        _rename_high_water(owner, "image_high_water", "attachment_high_water")
        if new not in _tables():
            _create(new, owner_col, fk, index)
        if old in _tables():
            _copy_images(old, new, owner_col)


def downgrade() -> None:
    for old, new, owner_col, owner, fk, _index in _TABLES:
        _rename_high_water(owner, "attachment_high_water", "image_high_water")
        if new not in _tables():
            continue
        op.execute(f"""
            CREATE TABLE {old} (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                {owner_col} INTEGER NOT NULL{fk},
                idx        INTEGER NOT NULL,
                media_type TEXT NOT NULL,
                bytes      BLOB NOT NULL,
                byte_size  INTEGER NOT NULL,
                sha256     TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                CONSTRAINT uq_{old}_idx UNIQUE ({owner_col}, idx)
            )""")
        op.execute(f"""
            INSERT INTO {old} (id, {owner_col}, idx, media_type, bytes,
                               byte_size, sha256, created_at)
            SELECT id, {owner_col}, idx, media_type, bytes, byte_size,
                   sha256, created_at
            FROM {new} WHERE kind = 'image'""")
        op.execute(f"DROP TABLE {new}")
