"""Presentation attributes shared by Codex hooks and rollout imports."""

from __future__ import annotations

import re


_OPAQUE_MESSAGE = re.compile(r'gAAAA[A-Za-z0-9_-]{60,}={0,2}')


def is_user_notice(name: str) -> bool:
    return name.removeprefix('tool.').replace('-', '_') == 'mcp__send_to_user__send_to_user'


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
    'agent_message',
}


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
    target = _first_string(data, ('target', 'task_name', 'agent_id', 'agent_thread_id', 'id'))
    if target:
        recipients = [*recipients, target]
    return [r for r in recipients if isinstance(r, str) and r]
