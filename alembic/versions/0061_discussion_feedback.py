"""Persist human result reviews independently of run evidence."""
from alembic import op
import sqlalchemy as sa

revision = '0061'
down_revision = '0060'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('discussion_results', sa.Column('feedback', sa.String(), nullable=False, server_default='{}'))


def downgrade():
    op.drop_column('discussion_results', 'feedback')
