"""Persist discussion sessions, requests and replay cursors."""
from alembic import op

revision = '0062'
down_revision = '0061'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('CREATE TABLE discussion_sessions (\n\tid VARCHAR NOT NULL, \n\tdiscussion_id INTEGER NOT NULL, \n\tprovider VARCHAR NOT NULL, \n\tmodel VARCHAR NOT NULL, \n\teffort VARCHAR NOT NULL, \n\tcontext VARCHAR NOT NULL, \n\tcurrent BOOLEAN NOT NULL, \n\thandoff VARCHAR NOT NULL, \n\tPRIMARY KEY (id)\n)')
    op.execute('CREATE INDEX ix_discussion_sessions_discussion_id ON discussion_sessions (discussion_id)')
    op.execute('CREATE UNIQUE INDEX uq_discussion_current_session ON discussion_sessions (discussion_id) WHERE current = 1')
    op.execute('CREATE TABLE discussion_requests (\n\tid VARCHAR NOT NULL, \n\tdiscussion_id INTEGER NOT NULL, \n\tsession_id VARCHAR NOT NULL, \n\trequest_id VARCHAR NOT NULL, \n\tordinal INTEGER NOT NULL, \n\ttrace_id VARCHAR NOT NULL, \n\tbody VARCHAR NOT NULL, \n\tcontext VARCHAR NOT NULL, \n\texcluded VARCHAR NOT NULL, \n\tstatus VARCHAR NOT NULL, \n\tchannel_closed BOOLEAN NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (trace_id)\n)')
    op.execute('CREATE INDEX ix_discussion_requests_discussion_id ON discussion_requests (discussion_id)')
    op.execute('CREATE INDEX ix_discussion_requests_session_id ON discussion_requests (session_id)')
    op.execute("CREATE UNIQUE INDEX uq_discussion_active_request ON discussion_requests (discussion_id) WHERE status IN ('unknown', 'running')")
    op.execute('CREATE UNIQUE INDEX uq_discussion_request ON discussion_requests (discussion_id, request_id)')
    op.execute('CREATE TABLE discussion_events (\n\tid INTEGER NOT NULL, \n\trequest_id VARCHAR NOT NULL, \n\tidentity VARCHAR NOT NULL, \n\ttrace_id VARCHAR NOT NULL, \n\tspan_id VARCHAR NOT NULL, \n\tname VARCHAR NOT NULL, \n\tPRIMARY KEY (id)\n)')
    op.execute('CREATE INDEX ix_discussion_events_request_id ON discussion_events (request_id)')
    op.execute('CREATE UNIQUE INDEX uq_discussion_event ON discussion_events (request_id, identity)')


def downgrade():
    op.drop_table('discussion_events')
    op.drop_table('discussion_requests')
    op.drop_table('discussion_sessions')
