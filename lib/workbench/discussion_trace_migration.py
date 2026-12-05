"""将逐轮讨论 trace 和决定来源迁入 session 模型。"""
import json

from sqlalchemy import text


def migrate(connection):
    """由调用方提交事务；失败时保留原始记录，允许重跑。"""
    discussions = connection.execute(text('SELECT id, value FROM discussions')).mappings().all()
    for discussion in discussions:
        _discussion(connection, discussion)


def _discussion(connection, discussion):
    requests = connection.execute(text('''
        SELECT * FROM discussion_requests
        WHERE discussion_id = :id ORDER BY ordinal, id
    '''), {'id': discussion['id']}).mappings().all()
    for request in requests:
        if request['trace_id'].startswith('disc-'):
            _trace(connection, request)
    value = json.loads(discussion['value'])
    by_id = {request['id']: request for request in requests}
    messages = {message['id'] for message in value.get('messages', [])}
    for decision in value.get('decisions', []):
        if 'sources' not in decision:
            decision['sources'] = [_source(connection, identity, by_id, messages)
                                   for identity in decision['sourceMessageIds']]
    encoded = json.dumps(value, ensure_ascii=False)
    if value != json.loads(discussion['value']):
        connection.execute(text('UPDATE discussions SET value = :value WHERE id = :id'),
                           {'id': discussion['id'], 'value': encoded})


def _trace(connection, request):
    params = dict(request)
    existing = connection.execute(text('''
        SELECT discussion_id FROM discussion_traces WHERE trace_id = :trace_id
    '''), params).scalar_one_or_none()
    if existing is not None:
        if existing != request['discussion_id']:
            raise ValueError(f"讨论 trace 归属冲突：{request['id']}")
    else:
        ordinal = connection.execute(text('''
            SELECT coalesce(max(ordinal), -1) + 1 FROM discussion_traces
            WHERE discussion_id = :discussion_id
        '''), params).scalar_one()
        connection.execute(text('''
            INSERT INTO discussion_traces (trace_id, discussion_id, ordinal, sealed, context)
            VALUES (:trace_id, :discussion_id, :ordinal, 1, :context)
        '''), {**params, 'ordinal': ordinal})
    connection.execute(text('UPDATE discussion_traces SET sealed = 1 WHERE trace_id = :trace_id'), params)
    connection.execute(text("UPDATE sessions SET origin = 'discussion' WHERE trace_id = :trace_id"), params)


def _source(connection, identity, requests, messages):
    if identity in requests:
        request = requests[identity]
        spans = connection.execute(text('''
            SELECT DISTINCT s.span_id FROM discussion_events e
            JOIN session_spans s ON s.trace_id = e.trace_id AND s.span_id = e.span_id
            WHERE e.request_id = :id AND e.trace_id = :trace_id
              AND e.name = 'prompt' AND s.name = 'prompt'
        '''), dict(request)).scalars().all()
        if len(spans) != 1:
            raise ValueError(f'决定来源无法唯一解析到 prompt：{identity}')
        return {'kind': 'span', 'traceId': request['trace_id'], 'spanId': spans[0]}
    if identity in messages:
        return {'kind': 'legacy_message', 'messageId': identity}
    raise ValueError(f'决定来源不存在：{identity}')
