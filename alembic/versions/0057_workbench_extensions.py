"""Extensions are enabled per project, or for all projects."""
from alembic import op

revision = '0057'
down_revision = '0056'
branch_labels = None
depends_on = None

_DDL = (
    """CREATE TABLE workbench_extensions (
	id INTEGER NOT NULL,
	extension_id VARCHAR NOT NULL,
	project_id INTEGER,
	enabled BOOLEAN NOT NULL,
	updated_at VARCHAR NOT NULL,
	PRIMARY KEY (id)
)""",
    """CREATE UNIQUE INDEX uq_workbench_extensions_scope ON workbench_extensions (extension_id, coalesce(project_id, 0))""",
)


def upgrade():
    for statement in _DDL:
        op.execute(statement)


def downgrade():
    op.drop_table('workbench_extensions')
