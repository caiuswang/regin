"""Prompts come in locales: a project picks the one its runs are written in.

`prompt_template_bodies` holds a user's saved non-`en` version of a template
body, keyed (slug, locale); `prompt_templates.body` stays the `en` version.
`repos.prompt_locale` pins a project's prompt locale; NULL infers it from the
project's output language.

Revision ID: 0050
Revises: 0049
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0050"
down_revision: Union[str, Sequence[str], None] = "0049"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    if "prompt_locale" not in _columns("repos"):
        op.add_column("repos", sa.Column("prompt_locale", sa.Text(), nullable=True))
    if "prompt_template_bodies" not in _tables():
        op.create_table(
            "prompt_template_bodies",
            sa.Column("slug", sa.Text(),
                      sa.ForeignKey("prompt_templates.slug", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("locale", sa.Text(), nullable=False),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column("updated_at", sa.Text(), nullable=False),
            sa.PrimaryKeyConstraint("slug", "locale"),
        )


def downgrade() -> None:
    if "prompt_template_bodies" in _tables():
        op.drop_table("prompt_template_bodies")
    if "prompt_locale" in _columns("repos"):
        with op.batch_alter_table("repos") as batch:
            batch.drop_column("prompt_locale")
