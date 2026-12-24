import io
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from hook_manager.registry import REGISTRY
from hook_manager.runner import run


def dispatch(event, payload):
    output = io.StringIO()
    data = dict(payload, hook_event_name=event)
    assert run(event, REGISTRY, json.dumps(data), output, agent_type='codex') == 0
    return json.loads(output.getvalue())


def main():
    responses = []
    for edit in json.load(sys.stdin):
        file_path = Path(edit.pop('file_path'))
        contents = edit.pop('contents')
        turn = {key: edit[key] for key in ('session_id', 'turn_id', 'cwd', 'transcript_path')}
        prompt = edit.pop('prompt')
        dispatch('UserPromptSubmit', dict(turn, prompt=prompt))
        file_path.write_text(contents)
        responses.append(dispatch('PostToolUse', edit))
        finish_turn(turn, prompt)
    json.dump(responses, sys.stdout)


def finish_turn(turn, prompt):
    rollout = Path(turn['transcript_path'])
    turn_id = turn['turn_id']
    records = [
        ('event_msg', {'type': 'task_started', 'turn_id': turn_id}),
        ('event_msg', {'type': 'item_completed', 'turn_id': turn_id,
                       'item': {'type': 'UserMessage', 'id': f'user-{turn_id}',
                                'content': [{'type': 'text', 'text': prompt}]}}),
        ('event_msg', {'type': 'task_complete', 'turn_id': turn_id}),
    ]
    if not rollout.exists():
        records.insert(0, ('session_meta', {'id': turn['session_id'], 'cwd': turn['cwd']}))
    with rollout.open('a') as stream:
        for record_type, payload in records:
            stamp = datetime.now(timezone.utc).isoformat()
            stream.write(json.dumps(dict(timestamp=stamp, type=record_type, payload=payload)) + '\n')
    dispatch('Stop', turn)


if __name__ == '__main__':
    main()
