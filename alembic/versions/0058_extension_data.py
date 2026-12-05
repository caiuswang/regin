"""Extensions keep key-value data per project, or for all projects."""
from alembic import op

revision = '0058'
down_revision = '0057'
branch_labels = None
depends_on = None

_DDL = (
    """CREATE TABLE extension_data (
	id INTEGER NOT NULL,
	extension_id VARCHAR NOT NULL,
	project_id INTEGER,
	"key" VARCHAR NOT NULL,
	value VARCHAR NOT NULL,
	updated_at VARCHAR NOT NULL,
	PRIMARY KEY (id)
)""",
    """CREATE UNIQUE INDEX uq_extension_data_scope ON extension_data (extension_id, coalesce(project_id, 0), "key")""",
)


def upgrade():
    for statement in _DDL:
        op.execute(statement)


def downgrade():
    op.drop_table('extension_data')
