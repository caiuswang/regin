"""验证旧讨论来源迁移后，删除重复的会话、请求和事件存储。"""
import json

from alembic import op
from sqlalchemy import text

from lib.workbench.discussion_trace_migration import migrate

revision = '0065'
down_revision = '0064'
branch_labels = None
depends_on = None


def _validate(connection):
    missing = connection.execute(text('''
        SELECT r.id FROM discussion_requests r
        LEFT JOIN discussion_traces t ON t.trace_id = r.trace_id
        WHERE r.trace_id LIKE 'disc-%'
          AND (t.trace_id IS NULL OR t.discussion_id != r.discussion_id OR t.sealed != 1)
    ''')).first()
    if missing:
        raise ValueError(f'旧讨论 trace 尚未封存迁移：{missing[0]}')
    for row in connection.execute(text('SELECT value FROM discussions')):
        value = json.loads(row[0])
        messages = {message['id'] for message in value.get('messages', [])}
        for decision in value.get('decisions', []):
            for source in decision['sources']:
                _validate_source(connection, source, messages)


def _validate_source(connection, source, messages):
    if source['kind'] == 'legacy_message' and source['messageId'] in messages:
        return
    if source['kind'] == 'span':
        found = connection.execute(text('''
            SELECT 1 FROM session_spans WHERE trace_id = :traceId AND span_id = :spanId
        '''), source).first()
        if found:
            return
    raise ValueError(f'讨论决定来源无法解析：{source}')


def upgrade():
    connection = op.get_bind()
    migrate(connection)
    _validate(connection)
    op.drop_table('discussion_events')
    op.drop_table('discussion_requests')
    op.drop_table('discussion_sessions')


def downgrade():
    raise RuntimeError('旧讨论会话存储已退役，无法恢复已删除的请求与事件')
