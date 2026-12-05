"""Give each discussion conversation one trace across turns."""

import sqlalchemy as sa
from alembic import op

revision = '0063'
down_revision = '0062'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'discussion_traces',
        sa.Column('trace_id', sa.String(), primary_key=True, nullable=False),
        sa.Column('discussion_id', sa.Integer(), sa.ForeignKey('discussions.id'), nullable=False),
        sa.Column('ordinal', sa.Integer(), nullable=False),
        sa.Column('sealed', sa.Boolean(), nullable=False, server_default=sa.text('0')),
        sa.Column('context', sa.String(), nullable=False, server_default=sa.text("'[]'")),
    )
    op.create_index('ix_discussion_traces_discussion_id', 'discussion_traces', ['discussion_id'])
    op.create_index('uq_discussion_trace_ordinal', 'discussion_traces',
                    ['discussion_id', 'ordinal'], unique=True)
    with op.batch_alter_table('discussion_requests', naming_convention={
            'uq': 'uq_%(table_name)s_%(column_0_name)s'}) as batch:
        batch.drop_constraint('uq_discussion_requests_trace_id', type_='unique')


def downgrade():
    with op.batch_alter_table('discussion_requests') as batch:
        batch.create_unique_constraint('uq_discussion_requests_trace_id', ['trace_id'])
    op.drop_table('discussion_traces')
