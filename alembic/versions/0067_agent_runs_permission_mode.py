"""Record permission_mode on agent_runs so resumed sessions keep their mode.

Revision ID: 0067
Revises: 0066
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0067"
down_revision: Union[str, Sequence[str], None] = "0066"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if "permission_mode" not in _columns("agent_runs"):
        op.add_column(
            "agent_runs",
            sa.Column("permission_mode", sa.Text(), nullable=True),
        )


def downgrade() -> None:
    # Plain DROP COLUMN, not a batch rebuild: the rebuild loses AUTOINCREMENT.
    if "permission_mode" in _columns("agent_runs"):
        op.execute("ALTER TABLE agent_runs DROP COLUMN permission_mode")
