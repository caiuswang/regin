"""Presentation attributes shared by Codex hooks and rollout imports."""

from __future__ import annotations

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
    if sender:
        result['collaboration_sender'] = sender
    if message:
        result['collaboration_message'] = message
    if data.get('encrypted') is True:
        result['collaboration_message_encrypted'] = True
    return result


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
