"""迁移旧讨论 trace 与决定来源，保留旧表。"""
from alembic import op

from lib.workbench.discussion_trace_migration import migrate

revision = '0064'
down_revision = '0063'
branch_labels = None
depends_on = None


def upgrade():
    migrate(op.get_bind())


def downgrade():
    pass
