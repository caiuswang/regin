"""Move existing Notebook discussions into core ownership atomically."""
from alembic import op
from sqlalchemy import text
from lib.workbench.discussion_migration import migrate

revision = '0059'
down_revision = '0058'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('CREATE TABLE IF NOT EXISTS discussions (\n    id INTEGER NOT NULL PRIMARY KEY,\n    project_id INTEGER NOT NULL,\n    identity VARCHAR NOT NULL,\n    origin VARCHAR NOT NULL,\n    value VARCHAR NOT NULL,\n    updated_at VARCHAR NOT NULL\n)')
    op.execute('CREATE UNIQUE INDEX IF NOT EXISTS uq_discussions_scope ON discussions (project_id, identity)')
    migrate(op.get_bind())


def downgrade():
    if op.get_bind().execute(text("SELECT id FROM discussions LIMIT 1")).first():
        raise RuntimeError("Cannot downgrade nonempty core discussions without losing edits")
    op.drop_table("discussions")
