"""Sessions observe account limits and consented retries."""
from alembic import op

revision = '0055'
down_revision = '0054'
branch_labels = None
depends_on = None

_DDL = (
    """CREATE TABLE session_quotas (
	trace_id VARCHAR NOT NULL,
	state VARCHAR NOT NULL,
	provider VARCHAR,
	model VARCHAR,
	limit_kind VARCHAR,
	reset_at VARCHAR,
	reset_timezone VARCHAR,
	source_span_id VARCHAR,
	detected_at VARCHAR,
	retry_consent VARCHAR NOT NULL,
	retry_state VARCHAR NOT NULL,
	retry_prompt_id VARCHAR,
	retry_error VARCHAR,
	PRIMARY KEY (trace_id)
)""",
    """CREATE TABLE session_retries (
	id INTEGER NOT NULL,
	trace_id VARCHAR NOT NULL,
	provider_session_id VARCHAR NOT NULL,
	prompt VARCHAR NOT NULL,
	run_at VARCHAR NOT NULL,
	run_timezone VARCHAR NOT NULL,
	status VARCHAR NOT NULL,
	limit_span_id VARCHAR NOT NULL,
	attempt INTEGER NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (trace_id, limit_span_id)
)""",
    """CREATE INDEX ix_session_retries_run_at ON session_retries (run_at)""",
    """CREATE INDEX ix_session_retries_trace_id ON session_retries (trace_id)""",
)


def upgrade():
    for statement in _DDL:
        op.execute(statement)


def downgrade():
    op.drop_table('session_retries')
    op.drop_table('session_quotas')
