"""Presentation attributes shared by Codex hooks and rollout imports."""

from __future__ import annotations

import re

from lib.trace.transcript_parsers import _truncate_utf8


_OPAQUE_MESSAGE = re.compile(r'gAAAA[A-Za-z0-9_-]{60,}={0,2}')


def _mail_block_parts(block: object):
    if not isinstance(block, dict):
        return
    if block.get('type') == 'encrypted_content':
        yield {'kind': 'unavailable'}
        return
    text = block.get('text')
    if block.get('type') not in ('text', 'input_text', 'output_text') or not isinstance(text, str):
        return
    start = 0
    for match in _OPAQUE_MESSAGE.finditer(text):
        if match.start() > start:
            yield {'kind': 'text', 'text': text[start:match.start()]}
        yield {'kind': 'unavailable'}
        start = match.end()
    if start < len(text):
        yield {'kind': 'text', 'text': text[start:]}


def mail_body_parts(content: object, max_bytes: int) -> list[dict]:
    if isinstance(content, str):
        content = [{'type': 'text', 'text': content}]
    if not isinstance(content, list):
        return []
    parts = []
    remaining = max_bytes
    truncated = False
    for part in (p for block in content for p in _mail_block_parts(block)):
        if part['kind'] == 'text' and max_bytes > 0:
            if truncated:
                continue
            text, truncated = _truncate_utf8(part['text'], remaining)
            remaining -= len(text.encode('utf-8'))
            part = {'kind': 'text', 'text': text}
        parts.append(part)
    return parts


def is_user_notice(name: str) -> bool:
    tool = name.removeprefix('tool.').replace('-', '_')
    return tool.startswith('mcp__') and tool.endswith('__send_to_user')


def user_notice_attrs(name: str, args: dict | None) -> dict:
    if not is_user_notice(name):
        return {}
    data = args or {}
    return {attr: value[:4000] for key, attr in (('message', 'user_message'),
                                                 ('title', 'user_message_title'))
            if isinstance(value := data.get(key), str) and value}


_COLLABORATION_OPERATIONS = {
    'spawn_agent', 'send_message', 'wait', 'wait_agent', 'close_agent',
    'resume_agent', 'followup_task', 'interrupt_agent', 'list_agents',
    'agent_message', 'agent_activity',
}


def merge_collaboration_args(previous: dict | None, incoming: dict) -> dict:
    merged = dict(previous or {})
    for key, value in incoming.items():
        if value is None:
            continue
        if key in ('prompt', 'message') and isinstance(value, str) and _OPAQUE_MESSAGE.fullmatch(value):
            if merged.get(key):
                continue
        merged[key] = value
    return merged


def collaboration_attrs(name: str, args: dict | None) -> dict:
    operation = name.removeprefix('collaboration').lstrip('._')
    if operation not in _COLLABORATION_OPERATIONS:
        return {}
    data = args or {}
    result = {
        'collaboration_operation': operation,
        'collaboration_recipients': _recipients(data),
    }
    sender = _first_string(data, ('sender_thread_id',))
    message = _first_string(data, ('message', 'prompt'))
    if message and _OPAQUE_MESSAGE.fullmatch(message):
        message = _first_string(data, ('prompt',)) or message
    if data.get('kind') in ('started', 'interacted'):
        result['collaboration_activity'] = data['kind']
    if sender:
        result['collaboration_sender'] = sender
    if message:
        result['collaboration_message'] = message
    if data.get('encrypted') is True:
        result['collaboration_message_encrypted'] = True
    return public_collaboration_attrs(result)


def public_collaboration_attrs(attrs: dict) -> dict:
    message = attrs.get('collaboration_message')
    if not isinstance(message, str) or not _OPAQUE_MESSAGE.fullmatch(message):
        return attrs
    public = dict(attrs, collaboration_message_encrypted=True)
    del public['collaboration_message']
    return public


def _first_string(data: dict, keys: tuple[str, ...]) -> str | None:
    return next((data[k] for k in keys if isinstance(data.get(k), str) and data[k]), None)


def _recipients(data: dict) -> list[str]:
    recipients = data.get('receiver_thread_ids', data.get('ids', []))
    if not isinstance(recipients, list):
        recipients = []
    target = _first_string(data, ('target', 'agent_path', 'task_name', 'agent_id', 'agent_thread_id', 'id'))
    if target:
        recipients = [*recipients, target]
    return [r for r in recipients if isinstance(r, str) and r]
