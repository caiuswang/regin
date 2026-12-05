"""Projects store a workbench layout."""
from alembic import op

revision = '0056'
down_revision = '0055'
branch_labels = None
depends_on = None

_DDL = (
    """CREATE TABLE workbench_layouts (
	id INTEGER NOT NULL,
	project_id INTEGER,
	layout VARCHAR NOT NULL,
	version INTEGER NOT NULL,
	updated_at VARCHAR NOT NULL,
	PRIMARY KEY (id)
)""",
    """CREATE UNIQUE INDEX uq_workbench_layouts_scope ON workbench_layouts (coalesce(project_id, 0))""",
)


def upgrade():
    for statement in _DDL:
        op.execute(statement)


def downgrade():
    op.drop_table('workbench_layouts')
