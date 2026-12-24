import re

_HEADER = re.compile(r'^\*\*\* (Add|Update|Delete) File: ([^\r\n]+)\r?$', re.MULTILINE)


def _structured_change(path: str, value: object) -> dict:
    change = value if isinstance(value, dict) else {}
    op = change.get('type')
    entry = {'path': path, 'op': op if op in ('add', 'delete', 'update') else 'unknown'}
    if op == 'update':
        if isinstance(change.get('move_path'), str) and change['move_path']:
            entry.update(op='move', to=change['move_path'])
        if isinstance(change.get('unified_diff'), str):
            entry['diff'] = change['unified_diff']
    elif op in ('add', 'delete') and isinstance(change.get('content'), str):
        prefix = '+' if op == 'add' else '-'
        entry['diff'] = ''.join(prefix + line for line in change['content'].splitlines(keepends=True))
    return entry


def structured_changes(item: dict) -> dict:
    raw = item.get('changes')
    if not isinstance(raw, dict) or not raw:
        return {}
    return {'file_path': next(iter(raw)),
            'file_changes': [_structured_change(path, value) for path, value in raw.items()]}


def _legacy_change(header, body: str, complete: bool) -> dict:
    op, path = header.groups()
    entry = {'op': op.lower(), 'path': path}
    lines = body.splitlines(keepends=True)
    if lines and op == 'Update' and lines[0].startswith('*** Move to: '):
        entry.update(op='move', to=lines.pop(0)[len('*** Move to: '):].rstrip('\r\n'))
    if lines and lines[-1].rstrip('\r\n') == '*** End of File':
        lines.pop()
    prefixes = ('+',) if op == 'Add' else ('@@', '+', '-', ' ')
    valid_body = all(line.startswith(prefixes) or (op == 'Update' and not line.rstrip('\r\n'))
                     for line in lines)
    if complete and lines and op != 'Delete' and valid_body:
        entry['diff'] = ''.join(lines)
    return entry


def patch_input(raw: str) -> dict:
    headers = list(_HEADER.finditer(raw))
    if not headers:
        return {}
    end = re.search(r'^\*\*\* End Patch\r?$', raw, re.MULTILINE)
    complete = raw.startswith(('*** Begin Patch\n', '*** Begin Patch\r\n')) and end is not None
    complete = complete and not raw[end.end():].strip()
    stops = [h.start() for h in headers[1:]] + [end.start() if end else len(raw)]
    changes = [_legacy_change(h, raw[h.end() + 1:stop], complete) for h, stop in zip(headers, stops)]
    return {'file_path': changes[0]['path'], 'file_changes': changes}


def patch_result(text: str | None, exit_code: int | None) -> tuple[str, int | None]:
    if exit_code is not None or not text:
        return 'completed', exit_code
    code = re.match(r'Exit code: (-?\d+)\r?\n', text)
    if code:
        return 'completed', int(code[1])
    if text.startswith(('apply_patch verification failed', 'apply_patch failed', 'Failed to ', 'Invalid patch')):
        return 'failed', None
    return 'completed', None
