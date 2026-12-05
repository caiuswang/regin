"""Persist run result delivery in the run transaction."""
from alembic import op

revision = '0060'
down_revision = '0059'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE TABLE IF NOT EXISTS discussion_results (\n    run_id INTEGER NOT NULL PRIMARY KEY,\n    discussion_id INTEGER NOT NULL,\n    source_event_id VARCHAR NOT NULL,\n    value VARCHAR NOT NULL,\n    review VARCHAR NOT NULL DEFAULT 'pending'\n)")
    op.execute('CREATE INDEX IF NOT EXISTS ix_discussion_results_discussion_id ON discussion_results (discussion_id)')


def downgrade():
    op.drop_table('discussion_results')
