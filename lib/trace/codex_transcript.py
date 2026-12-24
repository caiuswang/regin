"""Parse Codex CLI rollouts into regin's transcript model.

A rollout is ``~/.codex/sessions/YYYY/MM/DD/rollout-<ts>-<thread id>.jsonl``;
every line is ``{timestamp, type, payload}``. Two generations exist on disk
and both are read:

* **item model** (0.16x): user input, replies, reasoning and tools are
  ``event_msg`` ``item_completed`` records whose ``item.type`` names the kind
  (``UserMessage``, ``AgentMessage``, ``Reasoning``, ``CommandExecution``,
  ``FileChange``, ``McpToolCall``, ``CollabAgentToolCall``…). A tool item's
  ``id`` is the hook payload's ``tool_use_id``. Spend is one
  ``token_usage_record`` per ``response_id``.
* **legacy** (≤2026-05): ``event_msg.user_message`` / ``agent_message``,
  ``response_item.function_call`` (or ``custom_tool_call``) paired with its
  output by ``call_id``, ``response_item.reasoning`` summaries, and
  ``event_msg.token_count`` whose ``last_token_usage`` repeats verbatim when
  no new inference ran.

A file is read as item-model when it holds any ``item_completed`` /
``item_started`` / ``token_usage_record``: the item model still writes
``response_item`` and ``token_count`` mirrors, and reading both would count
every tool and every inference twice. In it, ``custom_tool_call name=exec``
is the code-mode JS wrapper around the real tools, never a tool itself.

One inference is one :class:`TurnUsage`. Nothing in the item model links a
reasoning / message item to its ``response_id``, but the usage record is
written once the inference finishes, so it closes whatever opened since the
previous one.

Every span id derives from ``(thread id, entry identity)`` through
`entry_key`; the identity is ``item.id``, else ``call_id``, else
``response_id``, else ``<turn_id>#<n>`` with ``n`` counting id-less entries
within the turn — stable because a rollout is append-only.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone

from lib.trace.codex_collaboration import (
    collaboration_attrs, mail_body_parts, merge_collaboration_args, user_notice_attrs,
)
from lib.trace.codex_artifacts import extract_artifacts, sanitized_item, sanitized_output
from lib.trace.codex_file_changes import patch_input, patch_result, structured_changes
from lib.trace.codex_command import input_attrs, output_attrs, terminal_status
from lib.trace.tool_input_summary import summarize_tool_input
from lib.trace.transcript_models import TranscriptUsage, TurnUsage
from lib.trace.transcript_parsers import _truncate_utf8
from lib.tokens.token_estimator import estimate_tool_use_tokens

_DEFAULT_TEXT_CAP = 50_000
_TOOL_OUTPUT_CAP = 8_000

TOOL_SPAN_PREFIX = 'trtool-'
TOOL_PENDING_PREFIX = 'pending-'

_NOT_TOOLS = frozenset({'UserMessage', 'AgentMessage', 'Reasoning', 'Plan',
                        'ContextCompaction', 'HookPrompt'})
_LEGACY_TOOL_NAMES = {'exec_command': 'Bash', 'shell': 'Bash', 'local_shell': 'Bash'}
_SPAWN_TOOLS = frozenset({'spawn_agent', 'multi_agent_v1__spawn_agent'})
_EXIT_CODE_RE = re.compile(r'Process exited with code (-?\d+)')
_RUNNING_CELL = re.compile(r'^Script running with cell ID (\d+)(?:\n|$)')
_TERMINAL_CELL = {'Script completed': 'completed', 'Script failed': 'failed',
                  'Script terminated': 'interrupted'}


def entry_key(thread_id: str, identity: str) -> str:
    digest = hashlib.sha1(f'{thread_id}\x00{identity}'.encode('utf-8'))
    return digest.hexdigest()[:13]


def _str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _ms_iso(ms: object) -> str | None:
    """Naive local time, the form every other transcript reader posts; the
    store's span arithmetic cannot mix it with an offset-aware stamp."""
    if not isinstance(ms, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(ms / 1000).isoformat()
    except (ValueError, OSError, OverflowError):
        return None


def _rec_iso(value: object) -> str | None:
    """A record's ``timestamp`` (UTC, ``…Z``) as naive local time."""
    if not isinstance(value, str) or not value:
        return None
    try:
        aware = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return None
    if aware.tzinfo is None:
        aware = aware.replace(tzinfo=timezone.utc)
    return aware.astimezone().replace(tzinfo=None).isoformat()


def _cap(text: str, max_bytes: int | None) -> tuple[str | None, bool]:
    if not text:
        return None, False
    if not max_bytes or max_bytes <= 0:
        return text, False
    return _truncate_utf8(text, max_bytes)


def _texts(blocks: object) -> str:
    if isinstance(blocks, str):
        return blocks
    if not isinstance(blocks, list):
        return ''
    return ''.join(str(b.get('text') or '') for b in blocks if isinstance(b, dict))


def _summary_text(value: object) -> str:
    """Reasoning summary: a list of strings (item model) or of
    ``{type: summary_text, text}`` blocks (legacy)."""
    if not isinstance(value, list):
        return ''
    parts = [v if isinstance(v, str) else str(_dict(v).get('text') or '') for v in value]
    return '\n\n'.join(p for p in parts if p)


def _parse_json(raw: object) -> object:
    if not isinstance(raw, str) or not raw:
        return raw
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return raw


def _iter_records(path: str):
    with open(path, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except (json.JSONDecodeError, ValueError):
                continue
            if isinstance(rec, dict):
                yield rec


def _kind(rec: dict) -> tuple[str | None, str | None]:
    return rec.get('type'), _dict(rec.get('payload')).get('type')


def _is_item_model(records: list[dict]) -> bool:
    for rec in records:
        kind, sub = _kind(rec)
        if kind == 'token_usage_record' or (
                kind == 'event_msg' and sub in ('item_completed', 'item_started')):
            return True
    return False


def session_meta(path: str) -> dict:
    try:
        for rec in _iter_records(path):
            if rec.get('type') == 'session_meta':
                return _dict(rec.get('payload'))
    except OSError:
        return {}
    return {}


def thread_id(path: str) -> str | None:
    return _str(session_meta(path).get('id'))


def parent_thread_id(meta: dict) -> str | None:
    """The spawning thread of a subagent rollout, None for a main one."""
    spawn = _dict(_dict(_dict(meta.get('source')).get('subagent')).get('thread_spawn'))
    return _str(spawn.get('parent_thread_id')) or _str(meta.get('parent_thread_id'))


def is_subagent_rollout(path: str) -> bool:
    meta = session_meta(path)
    return meta.get('thread_source') == 'subagent' or parent_thread_id(meta) is not None


class _Step:
    """One model inference."""

    __slots__ = ('uuid', 'prompt_uuid', 'model', 'text', 'think', 'tool_calls',
                 'usage', 'ts', 'response_id')

    def __init__(self, uuid: str, prompt_uuid: str | None, model: str | None):
        self.uuid = uuid
        self.prompt_uuid = prompt_uuid
        self.model = model
        self.text: list[str] = []
        self.think: list[str] = []
        self.tool_calls: list[dict] = []
        self.usage: dict | None = None
        self.ts: str | None = None
        self.response_id: str | None = None


class _Call:
    __slots__ = ('key', 'call', 'args', 'start', 'end', 'output', 'status',
                 'exit_code', 'turn_uuid', 'turn_id', 'agent_ids', 'command_item',
                 'memory_approval_state')

    def __init__(self, key: str, call: dict, args: dict | None, start: str | None,
                 turn_uuid: str | None, turn_id: str | None):
        self.key = key
        self.call = call
        self.args = dict(args or {})
        self.start = start
        self.end: str | None = None
        self.output: str | None = None
        self.status: str | None = None
        self.exit_code: int | None = None
        self.turn_uuid = turn_uuid
        self.turn_id = turn_id
        self.agent_ids: list[str] = []
        self.command_item: dict | None = None
        self.memory_approval_state: str | None = None


class _Scan:
    def __init__(self, tid: str, item_model: bool, text_cap: int):
        self.text_cap = text_cap
        self.thread_id = tid
        self.item_model = item_model
        self.turn_id: str | None = None
        self.seq: dict[str, int] = {}
        self.model: str | None = None
        self.prompts: list[tuple[str, str, str | None, str]] = []
        self.current_prompt: str | None = None
        self.steps: list[_Step] = []
        self.open_step: _Step | None = None
        self.seen_responses: set[str] = set()
        self.last_total: object = None
        self.calls: dict[str | tuple, _Call] = {}
        self.call_order: list[str | tuple] = []
        self.item_ids: set[str] = set()
        self.assistant_messages: set[tuple[str | None, str]] = set()
        self.closed_turns: dict[str | None, tuple[str | None, int]] = {}
        self.turn_open: bool | None = None
        self.artifacts: tuple[dict, ...] = ()
        self.artifact_image_parts: dict[str, dict] = {}
        self.cell_calls: dict[str, tuple[str, str | None, str | None]] = {}
        self.cells: dict[str, _Call] = {}
        self.agent_activity: list[tuple[dict, str]] = []

    def _identity(self, *ids: object) -> str:
        for value in ids:
            if _str(value):
                return value
        turn = self.turn_id or ''
        n = self.seq.get(turn, 0)
        self.seq[turn] = n + 1
        return f'{turn}#{n}'

    def _key(self, *ids: object) -> str:
        return entry_key(self.thread_id, self._identity(*ids))

    def feed(self, rec: dict) -> None:
        kind, sub = _kind(rec)
        payload = _dict(rec.get('payload'))
        ts = _rec_iso(rec.get('timestamp'))
        if kind == 'turn_context':
            self.turn_id = _str(payload.get('turn_id')) or self.turn_id
            self.model = _str(payload.get('model')) or self.model
        elif kind == 'token_usage_record' and self.item_model:
            self._on_usage(payload.get('usage'), payload.get('response_id'), ts)
        elif kind == 'event_msg':
            self._on_event(sub, payload, ts)
        elif kind == 'response_item':
            if sub == 'agent_message':
                self._on_agent_message(payload, ts)
            elif self.item_model:
                self._on_item_response(sub, payload, ts)
            else:
                self._on_legacy_response(sub, payload, ts)

    def _on_item_response(self, sub, payload, ts) -> None:
        if sub == 'message' and payload.get('role') == 'assistant' and _str(payload.get('id')):
            self._on_agent_item(payload, ts)
            return
        call_id = _str(payload.get('call_id'))
        if not call_id:
            return
        name = _str(payload.get('name')) or ''
        args = _dict(_parse_json(payload.get('arguments')))
        if sub == 'custom_tool_call' and name == 'exec':
            self.cell_calls[call_id] = ('exec', None, ts)
        elif sub == 'function_call' and name == 'wait' and _str(args.get('cell_id')):
            self.cell_calls[call_id] = ('wait', args['cell_id'], ts)
        elif sub == 'function_call' and self._is_collaboration(payload, name):
            call = self._call(call_id, name, args, ts)
            call.args = merge_collaboration_args(call.args, args)
            call.call['name'] = name
        elif sub in ('function_call_output', 'custom_tool_call_output'):
            if call_id in self.cell_calls:
                self._on_cell_output(call_id, payload.get('output'), ts)
            elif call_id in self.calls:
                call = self.calls[call_id]
                if call.status is None:
                    self._legacy_output(call, payload.get('output'), ts)
                else:
                    output, _ = _legacy_output_text(payload.get('output'))
                    call.output = output or call.output

    @staticmethod
    def _is_collaboration(payload: dict, name: str) -> bool:
        return (payload.get('namespace') == 'collaboration' or name.startswith('collaboration')) and bool(
            collaboration_attrs(name, None))

    def _on_agent_message(self, payload: dict, ts: str | None) -> None:
        message_id = _str(payload.get('id'))
        if not message_id:
            return
        parts = mail_body_parts(payload.get('content'), self.text_cap)
        args = {'sender_thread_id': payload.get('author'), 'target': payload.get('recipient'),
                'mail_parts': parts,
                'message': '\n\n'.join(p['text'] for p in parts if p['kind'] == 'text'),
                'encrypted': any(p['kind'] == 'unavailable' for p in parts)}
        call = self._call(message_id, 'agent_message', args, ts)
        self._finish(call, 'completed', ts)

    def _on_cell_output(self, call_id: str, output: object, ts: str | None) -> None:
        operation, target, started = self.cell_calls.pop(call_id)
        text, _ = _legacy_output_text(output)
        if not text:
            return
        running = _RUNNING_CELL.match(text)
        if operation == 'exec' and running:
            cell_id = running[1]
            self.cells[cell_id] = self._call(call_id, 'CodexCell', {'cell_id': cell_id}, started)
            return
        call = self.cells.get(target)
        status = _TERMINAL_CELL.get(text.split('\n', 1)[0])
        if call and status:
            call.output = text
            self._finish(call, status, ts)
            del self.cells[target]

    # -- event_msg ---------------------------------------------------------

    def _on_event(self, sub: str | None, payload: dict, ts: str | None) -> None:
        if sub in ('task_started', 'turn_started'):
            self.turn_id = _str(payload.get('turn_id')) or self.turn_id
            self.turn_open = True
        elif sub in ('task_complete', 'turn_aborted'):
            turn = _str(payload.get('turn_id')) or self.turn_id
            self._end_turn(turn, ts, aborted=sub == 'turn_aborted')
        elif sub in ('item_completed', 'item_started') and self.item_model:
            previous = self.turn_id, self.turn_open
            self.turn_id = _str(payload.get('turn_id')) or self.turn_id
            self._on_item(_dict(payload.get('item')), payload, sub == 'item_completed', ts)
            if self.turn_id in self.closed_turns:
                self.turn_id, self.turn_open = previous
        elif not self.item_model:
            self._on_legacy_event(sub, payload, ts)

    def _on_legacy_event(self, sub: str | None, payload: dict, ts: str | None) -> None:
        if sub == 'user_message':
            self._prompt(self._key(), str(payload.get('message') or ''), ts)
        elif sub == 'agent_message':
            step = self._step(ts)
            step.text.append(str(payload.get('message') or ''))
            self._close_on_final(payload)
        elif sub == 'token_count':
            info = _dict(payload.get('info'))
            total = _dict(info.get('total_token_usage')).get('total_tokens')
            if not info or (total is not None and total == self.last_total):
                return
            self.last_total = total
            self._on_usage(info.get('last_token_usage'), None, ts)

    # -- turn / step bookkeeping ------------------------------------------

    def _prompt(self, key: str, text: str, ts: str | None) -> None:
        self.current_prompt = key
        self.open_step = None
        self.turn_open = True
        self.prompts.append((key, text.strip(), ts, self.turn_id or key))

    def _step(self, ts: str | None, *ids: object) -> _Step:
        if self.open_step is None:
            self.open_step = _Step(self._key(*ids), self.current_prompt, self.model)
            self.steps.append(self.open_step)
        self.open_step.ts = ts or self.open_step.ts
        return self.open_step

    def _close_on_final(self, payload: dict) -> None:
        self.turn_open = payload.get('phase') != 'final_answer'

    def _on_usage(self, usage: object, response_id: object, ts: str | None) -> None:
        if not isinstance(usage, dict):
            return
        rid = _str(response_id)
        if rid:
            if rid in self.seen_responses:
                return
            self.seen_responses.add(rid)
        step = self.open_step or self._step(ts, rid)
        step.usage = usage
        step.response_id = rid
        step.ts = step.ts or ts
        self.open_step = None

    def _owner_step(self) -> _Step | None:
        return self.open_step or (self.steps[-1] if self.steps else None)

    def _end_turn(self, turn_id: str | None, ts: str | None, *, aborted: bool) -> None:
        self.closed_turns.setdefault(turn_id, (ts, len(self.calls)))
        if turn_id != self.turn_id:
            return
        if aborted:
            answered = any(s.prompt_uuid == self.current_prompt for s in self.steps)
            if self.current_prompt and not answered:
                self._step(ts)
        self.turn_open = False
        self.open_step = None

    def settle_closed_turns(self) -> None:
        for index, call in enumerate(self.calls.values()):
            boundary = self.closed_turns.get(call.turn_id)
            if not boundary or call.status is not None or call.call['name'] == 'CodexCell':
                continue
            end, count_at_end = boundary
            if index < count_at_end or call.command_item:
                self._finish(call, 'unknown', end)

    # -- item model --------------------------------------------------------

    def _on_item(self, item: dict, payload: dict, completed: bool, ts: str | None) -> None:
        handler = _ITEM_HANDLERS.get(item.get('type'))
        if handler is not None:
            if completed:
                handler(self, item, ts)
        elif item.get('type') not in _NOT_TOOLS and _str(item.get('id')):
            self._on_tool_item(item, payload, completed, ts)

    def _on_user_item(self, item: dict, ts: str | None) -> None:
        self._prompt(self._key(item.get('id')), _texts(item.get('content')), ts)

    def _on_agent_item(self, item: dict, ts: str | None) -> None:
        message_id = _str(item.get('id'))
        if message_id:
            identity = (self.turn_id, message_id)
            if identity in self.assistant_messages:
                return
            self.assistant_messages.add(identity)
        self._step(ts, message_id).text.append(_texts(item.get('content')))
        self._close_on_final(item)

    def _on_reasoning_item(self, item: dict, ts: str | None) -> None:
        text = _summary_text(item.get('summary_text'))
        step = self._step(ts, item.get('id'))
        if text:
            step.think.append(text)
        self.turn_open = True

    def _on_tool_item(self, item: dict, payload: dict, completed: bool, ts: str | None) -> None:
        start = _ms_iso(payload.get('started_at_ms')) or ts
        args = _item_tool_input(item)
        if item.get('type') == 'SubAgentActivity':
            if completed and ts:
                self.agent_activity.append((item, ts))
            if item.get('kind') == 'completed':
                return
        command_item = item.get('type') == 'CommandExecution'
        command_turn = self._command_turn(payload) if command_item else None
        call = self._call(item['id'], _item_tool_name(item), args, start, command_turn,
                          issued=not completed)
        if item.get('type') == 'ImageView' and not call.call.get('codex_input_span_id'):
            owner = self._image_input_at_start(payload)
            if owner:
                call.call['codex_input_span_id'] = owner
        self._merge_item_input(call, item, args, command_turn, completed)
        if completed and (item.get('type') != 'SubAgentActivity' or call.status is None):
            self._complete_item(call, item, _ms_iso(payload.get('completed_at_ms')) or ts)
        self.turn_open = True

    def _image_input_at_start(self, payload: dict) -> str | None:
        turn = self._command_turn(payload)
        started = _ms_iso(payload.get('started_at_ms'))
        if not turn or not started:
            return None
        inputs = [(stamp, key) for key, _, stamp, turn_id in self.prompts if turn_id == turn]
        if any(not stamp or stamp == started for stamp, _ in inputs):
            return None
        eligible = [(stamp, key) for stamp, key in inputs if stamp < started]
        if eligible:
            latest = max(stamp for stamp, _ in eligible)
            owners = {key for stamp, key in eligible if stamp == latest}
            if len(owners) == 1:
                return 'prompt-' + owners.pop()

    def _merge_command_input(self, call: _Call, args: dict, turn: str | None, completed: bool) -> None:
        call.command_item = self._command_identity(turn)
        replace_input = completed and call.status in (None, 'unknown')
        call.args.update({key: value for key, value in args.items()
                          if value and (replace_input or not call.args.get(key))})

    def _merge_item_input(self, call: _Call, item: dict, args: dict | None,
                          command_turn: str | None, completed: bool) -> None:
        if item.get('type') == 'CommandExecution':
            self._merge_command_input(call, args, command_turn, completed)
        if item.get('type') in ('CollabAgentToolCall', 'SubAgentActivity'):
            self._merge_collaboration_item(call, item, args)
        elif item.get('type') in ('McpToolCall', 'FileChange'):
            call.args.update({k: v for k, v in args.items() if v is not None})

    @staticmethod
    def _merge_collaboration_item(call: _Call, item: dict, args: dict | None) -> None:
        if item['type'] == 'CollabAgentToolCall' and call.call['name'] == 'agent_activity':
            call.call['name'] = _item_tool_name(item)
        if args:
            call.args = merge_collaboration_args(call.args, args)

    def _command_turn(self, payload: dict) -> str | None:
        if payload.get('thread_id', self.thread_id) == self.thread_id:
            return _str(payload.get('turn_id'))
        return None

    def _command_identity(self, turn_id: str | None) -> dict:
        return {'codex_command_thread_id': self.thread_id,
                'codex_command_turn_id': turn_id} if turn_id else {}

    def _call(self, call_id: str, name: str, args: dict | None, start: str | None,
              command_turn: str | None = None, *, issued: bool = True) -> _Call:
        identity = (command_turn, call_id) if command_turn else call_id
        existing = self.calls.get(identity)
        if existing is not None:
            return existing
        owner = self._tool_owner(start, call_id, issued)
        call = {
            'id': call_id,
            'name': name,
            'is_error': None,
            'output_token_estimate': estimate_tool_use_tokens(name, args),
            'input_token_estimate': None,
            'image_token_estimate': None,
            'source_prompt_id': self.turn_id,
            'codex_input_span_id': f'prompt-{owner.prompt_uuid[:13]}'
            if issued and owner and owner.prompt_uuid else None,
        }
        if owner is not None:
            owner.tool_calls.append(call)
        entry_id = call_id if call_id not in self.item_ids else f'{command_turn}\x00{call_id}'
        self.item_ids.add(call_id)
        c = _Call(entry_key(self.thread_id, entry_id), call, args, start,
                  owner.uuid if owner else None, self.turn_id)
        self.calls[identity] = c
        self.call_order.append(identity)
        return c

    def _tool_owner(self, start: str | None, call_id: str, issued: bool) -> _Step | None:
        if self.turn_id and self.prompts:
            if self.prompts[-1][3] != self.turn_id:
                return None
            if not issued and sum(p[3] == self.turn_id for p in self.prompts) > 1:
                return None
        owner = self._owner_step()
        if owner is None or owner.prompt_uuid != self.current_prompt:
            owner = self._step(start, call_id)
        return owner

    def _complete_item(self, c: _Call, item: dict, end: str | None) -> None:
        status = _str(item.get('status')) or 'completed'
        if c.command_item is not None:
            if c.status not in (None, 'unknown'):
                return
            status = terminal_status(item.get('status'), item.get('exit_code'))
        exit_code = item.get('exit_code')
        c.exit_code = exit_code if type(exit_code) is int else None
        c.output = _item_output(item)
        c.agent_ids = _receiver_ids(item) or c.agent_ids
        if item.get('type') == 'McpToolCall' and status == 'failed':
            from lib.agent_codex.approval_scope import memory_failure

            c.memory_approval_state = memory_failure(
                item.get('server'), item.get('tool'), _mcp_input(item), item.get('error'))
        self._finish(c, status, end)

    def _finish(self, c: _Call, status: str, end: str | None) -> None:
        failed = status in ('failed', 'declined', 'interrupted', 'unknown') or bool(c.exit_code)
        c.status = 'failed' if failed and status == 'completed' else status
        c.end = end
        c.call['is_error'] = failed

    # -- legacy response_item ---------------------------------------------

    def _on_legacy_response(self, sub: str | None, payload: dict, ts: str | None) -> None:
        if sub == 'reasoning':
            text = _summary_text(payload.get('summary'))
            step = self._step(ts, payload.get('id'))
            if text:
                step.think.append(text)
        elif sub in ('function_call', 'custom_tool_call'):
            self._on_legacy_call(sub, payload, ts)
        elif sub in ('function_call_output', 'custom_tool_call_output'):
            c = self.calls.get(_str(payload.get('call_id')) or '')
            if c is not None:
                self._legacy_output(c, payload.get('output'), ts)

    def _on_legacy_call(self, sub: str, payload: dict, ts: str | None) -> None:
        name = _str(payload.get('name'))
        call_id = _str(payload.get('call_id'))
        if not name or not call_id or name == 'exec':
            return
        raw = payload.get('arguments') if sub == 'function_call' else payload.get('input')
        self._step(ts, call_id)
        self._call(call_id, _LEGACY_TOOL_NAMES.get(name, name), _legacy_args(raw, name), ts)
        self.turn_open = True

    def _legacy_output(self, c: _Call, output: object, ts: str | None) -> None:
        text, exit_code = _legacy_output_text(output)
        c.output = text
        c.exit_code = exit_code
        parsed = _parse_json(text)
        if c.call['name'] in _SPAWN_TOOLS and isinstance(parsed, dict):
            agent = _str(parsed.get('agent_id'))
            if agent:
                c.agent_ids = [agent]
        status = 'completed'
        if c.call['name'] == 'apply_patch':
            status, c.exit_code = patch_result(text, c.exit_code)
        self._finish(c, status, ts)


_ITEM_HANDLERS = {
    'UserMessage': _Scan._on_user_item,
    'AgentMessage': _Scan._on_agent_item,
    'Reasoning': _Scan._on_reasoning_item,
}


def _mcp_name(item: dict) -> str:
    server, tool = _str(item.get('server')), _str(item.get('tool'))
    return f'mcp__{server}__{tool}' if server and tool else (tool or 'McpToolCall')


_ITEM_TOOL_NAMES = {
    'CommandExecution': lambda item: 'Bash',
    'FileChange': lambda item: 'apply_patch',
    'ImageView': lambda item: 'view_image',
    'McpToolCall': _mcp_name,
    'CollabAgentToolCall': lambda item: _str(item.get('tool')) or 'CollabAgentToolCall',
    'WebSearch': lambda item: 'web_search',
    'SubAgentActivity': lambda item: 'spawn_agent' if item.get('kind') == 'started' else 'agent_activity',
}


def _item_tool_name(item: dict) -> str:
    kind = item.get('type')
    namer = _ITEM_TOOL_NAMES.get(kind)
    return namer(item) if namer else str(kind or 'tool')


def _command_text(command: object) -> str | None:
    if isinstance(command, str):
        return command
    if isinstance(command, list) and command:
        # `[shell, "-lc", "<script>"]`: the script is what was asked for.
        if len(command) >= 3 and command[-2] in ('-lc', '-c'):
            return str(command[-1])
        return ' '.join(str(c) for c in command)
    return None


def _command_input(item: dict) -> dict:
    out = {'command': _command_text(item.get('command'))}
    if _str(item.get('cwd')):
        out['cwd'] = item['cwd']
    return out


def _mcp_input(item: dict) -> dict:
    args = _parse_json(item.get('arguments'))
    return args if isinstance(args, dict) else {}


_ITEM_TOOL_INPUTS = {
    'CommandExecution': _command_input,
    'ImageView': lambda item: {'file_path': item.get('path')},
    'FileChange': structured_changes,
    'McpToolCall': _mcp_input,
    'CollabAgentToolCall': lambda item: {
        k: item[k] for k in ('prompt', 'message', 'model', 'sender_thread_id', 'receiver_thread_ids', 'receiver_agents') if k in item},
    'WebSearch': lambda item: {'query': item['query']} if item.get('query') else {},
    'SubAgentActivity': lambda item: {
        k: item[k] for k in ('agent_thread_id', 'agent_path', 'kind', 'model', 'reasoning_effort', 'message', 'prompt') if k in item},
}


def _item_tool_input(item: dict) -> dict | None:
    reader = _ITEM_TOOL_INPUTS.get(item.get('type'))
    return reader(item) if reader else None


def _item_output(item: dict) -> str | None:
    item = sanitized_item(item)
    kind = item.get('type')
    if kind == 'SubAgentActivity':
        return json.dumps({'agent_id': item.get('agent_thread_id'),
                           'agent_path': item.get('agent_path')}, ensure_ascii=False)
    if kind == 'CommandExecution':
        output = item.get('aggregated_output')
        return output if isinstance(output, str) else None
    if kind == 'FileChange':
        return '\n'.join(s for s in (_str(item.get('stdout')), _str(item.get('stderr'))) if s) or None
    for key in ('result', 'error', 'agents_states', 'output'):
        value = item.get(key)
        if value not in (None, '', {}, []):
            return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return None


def _receiver_ids(item: dict) -> list[str]:
    if item.get('type') == 'SubAgentActivity' and item.get('kind') == 'started':
        agent = _str(item.get('agent_thread_id'))
        return [agent] if agent else []
    if item.get('type') != 'CollabAgentToolCall' or item.get('tool') not in _SPAWN_TOOLS:
        return []
    ids = item.get('receiver_thread_ids')
    return [i for i in ids if _str(i)] if isinstance(ids, list) else []


def _legacy_args(raw: object, name: str) -> dict | None:
    if name == 'apply_patch' and isinstance(raw, str):
        patch = patch_input(raw)
        if patch:
            return patch
    parsed = _parse_json(raw)
    if isinstance(parsed, dict):
        args = dict(parsed)
        command = _command_text(args.get('command', args.get('cmd')))
        if command is not None:
            args['command'] = command
        return args
    if isinstance(raw, str) and raw:
        return {'input': raw}
    return None


def _legacy_output_text(output: object) -> tuple[str | None, int | None]:
    """A function_call_output is plain text ("…Process exited with code N…")
    or, for custom tools, a JSON ``{output, metadata: {exit_code}}``."""
    output = sanitized_output(output)
    parsed = _parse_json(output)
    if isinstance(parsed, dict) and 'output' in parsed:
        code = _dict(parsed.get('metadata')).get('exit_code')
        return str(parsed.get('output') or ''), code if isinstance(code, int) else None
    if isinstance(output, list):
        output = _texts(output)
    if not isinstance(output, str):
        return (json.dumps(output, ensure_ascii=False) if output is not None else None), None
    m = _EXIT_CODE_RE.search(output)
    return output, (int(m.group(1)) if m else None)


def _turn(step: _Step, max_text_bytes: int | None) -> TurnUsage:
    u = step.usage or {}
    cached = int(u.get('cached_input_tokens') or 0)
    text, text_trunc = _cap(''.join(step.text), max_text_bytes)
    think, think_trunc = _cap('\n\n'.join(step.think), max_text_bytes)
    return TurnUsage(
        model=step.model,
        usage_complete=step.usage is not None,
        # `input_tokens` counts the cached prefix too; regin's input_tokens is
        # the uncached part, so input + cache_read is the prompt total.
        input_tokens=max(0, int(u.get('input_tokens') or 0) - cached),
        output_tokens=int(u.get('output_tokens') or 0),
        cache_read_tokens=cached,
        cache_creation_tokens=int(u.get('cache_write_input_tokens') or 0),
        reasoning_tokens=(int(u.get('reasoning_output_tokens') or 0)
                          if step.usage is not None else None),
        uuid=step.uuid,
        timestamp=step.ts,
        message_id=step.response_id,
        text=text,
        text_truncated=text_trunc,
        thinking_text=think,
        thinking_text_truncated=think_trunc,
        thinking_blocks=len(step.think),
        prompt_uuid=step.prompt_uuid,
        tool_calls=tuple(step.tool_calls),
    )


def _tool_attrs(c: _Call) -> dict:
    attrs: dict = {
        'tool_name': c.call['name'],
        'tool_use_id': c.call['id'],
        'turn_uuid': c.turn_uuid,
        'transcript_source': True,
    }
    if c.call.get('codex_input_span_id'):
        attrs['codex_input_span_id'] = c.call['codex_input_span_id']
    if c.call.get('source_prompt_id'):
        attrs['source_prompt_id'] = c.call['source_prompt_id']
    if c.command_item is not None:
        args = c.args or {}
        attrs.update(input_attrs(args.get('command'), args.get('cwd')))
        if 'command' in attrs:
            attrs['tool_input'] = {'command': attrs['command']}
        attrs.update(c.command_item)
        return attrs
    summary = summarize_tool_input(c.args, command_cap=2000)
    if summary:
        attrs.update(summary)
        attrs['tool_input'] = summary
    if c.call['name'] == 'apply_patch' and 'file_changes' in c.args:
        attrs['file_changes'] = c.args['file_changes']
    attrs.update(collaboration_attrs(c.call['name'], c.args))
    if c.call['name'] == 'agent_message' and 'mail_parts' in (c.args or {}):
        attrs['collaboration_parts'] = c.args['mail_parts']
    attrs.update(user_notice_attrs(c.call['name'], c.args))
    if c.call['name'] == 'CodexCell':
        attrs['codex_cell_id'] = c.args['cell_id']
    if c.agent_ids:
        attrs['agent_ids'] = list(c.agent_ids)
    if c.call['name'] == 'Bash' and isinstance((c.args or {}).get('command'), str):
        # What a hook-written Bash span carries (`build_tool_attributes`) and
        # the collapsed card shows.
        attrs['command_preview'] = c.args['command'][:200]
    return attrs


def _terminal_attrs(c: _Call, attrs: dict) -> None:
    attrs['status'] = c.status
    if c.memory_approval_state:
        attrs['memory_approval_state'] = c.memory_approval_state
    if c.exit_code is not None:
        attrs['exitCode'] = c.exit_code
    if c.status == 'interrupted':
        attrs['interrupted'] = True
        attrs['is_interrupt'] = True
    if c.command_item is not None:
        attrs.update(output_attrs(c.output))
    elif c.output:
        out, truncated = _truncate_utf8(c.output, _TOOL_OUTPUT_CAP)
        attrs['stdout' if c.call['name'] == 'Bash' else 'output'] = out
        if truncated:
            attrs['output_truncated'] = True
    if c.status != 'completed':
        attrs['error'] = c.output[:2000] if c.output else c.status


def _tool_span(c: _Call, thread_id: str) -> dict:
    """``tool.<name>``: PENDING under the reserved prefix while no result has
    been written, otherwise terminal and naming the PENDING row it
    supersedes (the serve-time merge drops the pending)."""
    attrs = _tool_attrs(c)
    if attrs.get('collaboration_operation') not in (None, 'agent_message'):
        attrs.setdefault('collaboration_sender', thread_id)
    name = f"tool.{c.call['name']}"
    pending_id = f'{TOOL_PENDING_PREFIX}{c.key}'
    if c.status is None:
        return {'span_id': pending_id, 'name': name, 'status_code': 'PENDING',
                'start_time': c.start, 'end_time': None, 'duration_ms': 0,
                'turn_uuid': c.turn_uuid, 'attributes': attrs}
    attrs['pending_span_id'] = pending_id
    _terminal_attrs(c, attrs)
    return {'span_id': f'{TOOL_SPAN_PREFIX}{c.key}', 'name': name,
            'status_code': 'OK' if c.status == 'completed' else 'ERROR',
            'start_time': c.start, 'end_time': c.end or c.start,
            'duration_ms': _duration_ms(c.start, c.end),
            'turn_uuid': c.turn_uuid, 'attributes': attrs}


def _duration_ms(start: str | None, end: str | None) -> int:
    try:
        a = datetime.fromisoformat(str(start))
        b = datetime.fromisoformat(str(end))
    except ValueError:
        return 0
    return max(0, int((b - a).total_seconds() * 1000))


def _scan(path: str, text_cap: int = _DEFAULT_TEXT_CAP) -> _Scan | None:
    records = list(_iter_records(path))
    meta = next((_dict(r.get('payload')) for r in records if r.get('type') == 'session_meta'), {})
    tid = _str(meta.get('id'))
    if tid is None:
        return None
    boundary = meta.get('subagent_history_start_ordinal')
    if parent_thread_id(meta) and isinstance(boundary, int):
        records = [r for r in records if r.get('ordinal', -1) >= boundary]
    scan = _Scan(tid, _is_item_model(records), text_cap)
    scan.artifacts, scan.artifact_image_parts = extract_artifacts(records, tid)
    for rec in records:
        scan.feed(rec)
    scan.settle_closed_turns()
    return scan


def read_usage_codex(path: str, *, max_text_bytes: int | None = None) -> TranscriptUsage | None:
    """Parse one rollout. None on I/O error, a file without ``session_meta``,
    or one with neither a prompt nor an inference."""
    cap = _DEFAULT_TEXT_CAP if max_text_bytes is None else max_text_bytes
    try:
        scan = _scan(path, cap)
    except OSError:
        return None
    if scan is None or (not scan.steps and not scan.prompts and not scan.artifacts):
        return None
    return _build_usage(scan, [_turn(s, cap) for s in scan.steps])


def _prompt_maps(prompts) -> tuple[dict, dict, dict]:
    texts: dict[str, str] = {}
    stamps: dict[str, str] = {}
    ids: dict[str, str] = {}
    for key, text, ts, turn_key in prompts:
        if not text:
            continue
        texts[key] = text
        ids[key] = turn_key
        if ts:
            stamps[key] = ts
    return texts, stamps, ids


def _sum(turns: list[TurnUsage], field: str) -> int:
    return sum(getattr(t, field) for t in turns)


def _build_usage(scan: _Scan, turns: list[TurnUsage]) -> TranscriptUsage:
    calls = [scan.calls[cid] for cid in scan.call_order]
    texts, stamps, ids = _prompt_maps(scan.prompts)
    models = [t.model for t in turns if t.model]
    return TranscriptUsage(
        turns=turns,
        model=models[-1] if models else scan.model,
        input_tokens=_sum(turns, 'input_tokens'),
        output_tokens=_sum(turns, 'output_tokens'),
        cache_read_tokens=_sum(turns, 'cache_read_tokens'),
        cache_creation_tokens=_sum(turns, 'cache_creation_tokens'),
        peak_context_tokens=max((t.context_used for t in turns), default=0),
        prompt_texts=texts,
        prompt_timestamps=stamps,
        prompt_ids=ids,
        tool_use_to_turn_uuid={c.call['id']: c.turn_uuid for c in calls if c.turn_uuid},
        tool_spans=tuple(_tool_span(c, scan.thread_id) for c in calls),
        artifacts=scan.artifacts,
        artifact_image_parts=scan.artifact_image_parts,
        main_turn_open=scan.turn_open,
    )


def user_prompts(path: str) -> list[tuple[str, str | None, str | None]]:
    """`(text, timestamp, entry key)` for every user turn of a rollout, oldest
    first — the shape `subagent_lifecycle.post_subagent_prompts` takes."""
    try:
        scan = _scan(path)
    except OSError:
        return []
    if scan is None:
        return []
    return [(text, ts, key) for key, text, ts, _tid in scan.prompts if text]


def spawn_edges(path: str) -> list[tuple[str, str]]:
    """`(spawn tool_use_id, child thread id)` for every subagent the rollout
    spawned, in spawn order — the identity edge between a launch and the
    thread it created."""
    try:
        scan = _scan(path)
    except OSError:
        return []
    if scan is None:
        return []
    return [(c.call['id'], agent) for cid in scan.call_order
            for c in (scan.calls[cid],) for agent in c.agent_ids]


def subagent_activity(path: str) -> list[tuple[dict, str, dict]]:
    try:
        scan = _scan(path)
    except OSError:
        return []
    if scan is None:
        return []
    return [(item, ts, _activity_details(scan.calls.get(item['id'])))
            for item, ts in scan.agent_activity]


def _activity_details(call: _Call | None) -> dict:
    return collaboration_attrs(call.call['name'], call.args) if call else {}
