"""Record the additional projects participating in a feature."""

import sqlalchemy as sa
from alembic import op

revision = "0066"
down_revision = "0065"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "feature_participants",
        sa.Column("feature_id", sa.Integer(),
                  sa.ForeignKey("features.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("repo_id", sa.Integer(),
                  sa.ForeignKey("repos.id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_index("ix_feature_participants_repo_id", "feature_participants", ["repo_id"])


def downgrade():
    op.drop_table("feature_participants")
