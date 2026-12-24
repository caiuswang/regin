import io
import json
import shutil
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import urlsplit

import pytest
from sqlmodel import select

from hook_manager import config, runner
from hook_manager.core import Handler, HookResponse
from hook_manager.handlers import rule_check
from hook_manager.registry import REGISTRY
from lib import hook_plugin, rule_engines
from lib.orm import SessionLocal
from lib.orm.models import PatternDeployment, Repo, RuleTrigger
from lib.rule_engines import BundleEngine, GritEngine, Violation, bundle_trust
from lib.settings import RuleEngineConfig, settings


def _deploy(guide):
    with SessionLocal() as session:
        row = PatternDeployment(pattern_slug=guide, scope='global', target='claude',
                                deployed_path='/guide')
        session.add(row)
        session.commit()
        return row.id


def _index(root):
    grit = root / '.grit'
    grit.mkdir(parents=True)
    rule = dict(id='demo', guide='style', severity='error', summary='检查标记',
                triggers=['CHECK'])
    hidden = dict(rule, id='hidden', guide='other', triggers=['HIDDEN'])
    (grit / 'rules.json').write_text(json.dumps({'rules': [rule, hidden]}))


@pytest.fixture
def events(tmp_db, tmp_config_dir, monkeypatch):
    enabled = {'post_tool_trace', 'rule_check', 'rule_check_prompt'}
    disabled = [h.name for h in REGISTRY if h.name not in enabled]
    monkeypatch.setattr(config, '_read_config_file', lambda path: {'disabled_handlers': disabled})
    monkeypatch.setattr(config, 'provider_handler_config', lambda provider: {})
    monkeypatch.setattr(hook_plugin, '_active_agent_type', None)
    monkeypatch.setattr(settings, 'bundle_autoload', False)
    monkeypatch.setattr(settings, 'repo_bundle_autoload', False)
    monkeypatch.setattr(settings, 'rule_engines', [RuleEngineConfig(id='grit')])
    captures = {'session_spans': [], 'rule_triggers': [], 'calls': []}

    def capture(kind, data):
        if kind == 'session_spans':
            captures[kind].append(data)
        else:
            captures[kind].extend(data)
        return True

    def run(self, rule, file_path, repo_root):
        captures['calls'].append((file_path, repo_root))
        source = Path(file_path).read_text()
        if 'RAISE' in source:
            raise ValueError('私有内容')
        if 'BAD' in source:
            return Violation(rule['id'], file_path, 1, '第 2 行')
        return None

    monkeypatch.setattr(hook_plugin, 'post_event', capture)
    monkeypatch.setattr(GritEngine, 'run', run)
    _index(tmp_config_dir)
    captures['deployment'] = _deploy('style')
    yield captures
    rule_check.pattern_scope.reset_cache()


def _patch(root, *names):
    headers = ''.join(f'*** Add File: {name}\n+pass\n' for name in names)
    return dict(cwd=str(root), session_id='patch-session', tool_name='apply_patch',
                tool_input={'command': f'*** Begin Patch\n{headers}*** End Patch'},
                tool_response='{"metadata":{"exit_code":0}}')


def _dispatch(data, provider='codex', event='PostToolUse', handlers=REGISTRY):
    output = io.StringIO()
    assert runner.run(event, handlers, json.dumps(data), output, agent_type=provider) == 0
    text = output.getvalue()
    return text if provider == 'kimi' else json.loads(text)


def _context(response):
    return response.get('hookSpecificOutput', {}).get('additionalContext', '')


def _write(root, **files):
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)


def test_codex_patch_dispatch(tmp_path, events):
    files = {'z/item.py': 'CHECK BAD', 'ok.py': 'CHECK', 'a/item.py': 'CHECK BAD'}
    _write(tmp_path, **files, **{'outside.py': 'CHECK BAD'})
    data = _patch(tmp_path, *files)
    observed = []

    def other(payload):
        observed.append((payload.tool_name, payload.tool_input, payload.tool_response))
        return HookResponse(additional_context='其他上下文')

    handler = Handler('other', ['PostToolUse'], 'enrich', other, priority=130)
    response = _dispatch(data, handlers=[*REGISTRY, handler])
    text = _context(response)
    assert response == {'hookSpecificOutput': {'hookEventName': 'PostToolUse',
                                                'additionalContext': text}}
    assert text.index('z/item.py') < text.index('a/item.py') < text.index('其他上下文')
    for part in ('demo', 'error', '检查标记', '第 2 行', 'patterns/style.md', 'Fix'):
        assert text.count(part) == 2
    for part in ('outside.py', 'ok.py', 'OK'):
        assert part not in text
    assert observed == [('apply_patch', data['tool_input'], data['tool_response'])]
    assert [Path(p).read_text() for p, _ in events['calls']] == list(files.values())
    assert not rule_check._pending_path(data['session_id']).exists()


def test_codex_patch_trace(tmp_path, events):
    files = {'bad.py': 'CHECK BAD', 'ok.py': 'CHECK', 'hidden.py': 'HIDDEN', 'none.py': 'pass'}
    _write(tmp_path, **files)
    data = dict(_patch(tmp_path, *files), agent_id='child', prompt_id='turn')
    _dispatch(data)
    tool, *checks = events['session_spans']
    assert tool['name'] == 'tool.apply_patch'
    assert [s['name'] for s in checks] == ['rule.check'] * 4
    assert [s['attributes']['status'] for s in checks] == [
        'violation', 'ok', 'all_rules_out_of_scope', 'no_applicable_rules']
    assert [s['attributes']['file_path'] for s in checks] == [str(tmp_path / f) for f in files]
    for span in events['session_spans']:
        assert span['trace_id'] == data['session_id']
        assert span['attributes']['agent_id'] == 'child'
        assert span['attributes']['source_prompt_id'] == 'turn'
    assert len({s['span_id'] for s in checks}) == 4
    _check_triggers(events['rule_triggers'], checks[:2])


def _check_triggers(rows, spans):
    for row, span, count in zip(rows, spans, [1, 0], strict=True):
        assert row['span_id'] == span['span_id']
        assert row['session_id'] == span['trace_id']
        assert row['file_path'] == span['attributes']['file_path']
        assert row['match_count'] == count
        assert row['source'] == 'post-edit-hook'


def test_codex_patch_partial_error(tmp_path, events, monkeypatch):
    files = {'first.py': 'CHECK BAD', 'denied.py': 'CHECK BAD', 'broken.py': 'CHECK RAISE',
             'last.py': 'CHECK BAD'}
    _write(tmp_path, **files)
    read_text = Path.read_text

    def read(path, *args, **kwargs):
        if path == tmp_path / 'denied.py':
            raise PermissionError
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', read)
    log = Mock()
    monkeypatch.setattr(rule_check, 'log', log)
    data = _patch(tmp_path, *files)
    del data['session_id']
    text = _context(_dispatch(data))
    assert text.index('first.py') < text.index('broken.py') < text.index('last.py')
    assert '未完成' in text
    assert text.count('demo') == 2
    for part in ('denied.py', '私有内容', 'OK', 'Traceback'):
        assert part not in text
    log.error.assert_called_once_with('codex_patch_check_failed',
                                      file_path=str(tmp_path / 'broken.py'), error_type='ValueError')
    assert not events['session_spans']
    assert [r['session_id'] for r in events['rule_triggers']] == [None, None]


def test_codex_patch_provider_boundaries(tmp_path, events, monkeypatch):
    target = tmp_path / 'test.py'
    target.write_text('CHECK BAD')
    patch = _patch(tmp_path, target.name)
    with monkeypatch.context() as scoped:
        scoped.setattr(config, 'provider_handler_config', lambda _: {'disabled_handlers': ['rule_check']})
        assert not _context(_dispatch(patch))
    with monkeypatch.context() as scoped:
        scoped.setattr(settings, 'rule_engines', [])
        assert not _context(_dispatch(patch))
    _check_ignored(patch)
    assert not events['calls']
    assert not events['rule_triggers']
    assert all(s['name'] != 'rule.check' for s in events['session_spans'])
    edit = dict(session_id='edits', tool_input={'file_path': str(target)})
    for tool in ('Write', 'Edit', 'MultiEdit'):
        assert 'demo' in _context(_dispatch(dict(edit, tool_name=tool), 'claude'))
    assert not _dispatch(dict(edit, tool_name='Edit'), 'kimi')
    prompt = dict(session_id='edits', prompt='继续')
    assert 'demo' in _dispatch(prompt, 'kimi', 'UserPromptSubmit')
    assert not _dispatch(prompt, 'kimi', 'UserPromptSubmit')


def _check_ignored(patch):
    assert not _context(_dispatch(patch, event='PreToolUse'))
    assert not _context(_dispatch(patch, 'claude'))
    assert not _dispatch(patch, 'kimi')
    assert not _context(_dispatch(dict(patch, tool_name='Bash')))
    assert not _context(_dispatch(dict(patch, tool_input=['invalid'])))
    assert not _context(_dispatch(dict(patch, tool_response={'metadata': {'exit_code': 1}})))
    assert not _context(_dispatch(dict(patch, tool_response='Exit code: 1\nWall time: 0 seconds\nOutput:\nfailed')))
    assert not _context(_dispatch(dict(patch, tool_response='Output:\nExit code: 0')))
    assert not _context(_dispatch(dict(patch, tool_target_is_remote=True)))
    for tool in ('Edit', 'Write', 'MultiEdit'):
        edit = {'file_path': str(Path(patch['cwd']) / 'test.py')}
        assert not _context(_dispatch(dict(patch, tool_name=tool, tool_input=edit)))


def test_codex_patch_recheck(tmp_path, events):
    target = tmp_path / 'same.py'
    target.write_text('CHECK BAD')
    patch = _patch(tmp_path, target.name, './same.py')
    assert 'demo' in _context(_dispatch(patch))
    target.write_text('CHECK')
    assert not _context(_dispatch(patch))
    checks = [s for s in events['session_spans'] if s['name'] == 'rule.check']
    assert [s['attributes']['status'] for s in checks] == ['violation', 'ok']
    _check_triggers(events['rule_triggers'], checks)


@pytest.fixture
def native_patch(flask_client, tmp_config_dir, monkeypatch):
    fixtures = Path(__file__).parents[1] / 'fixtures/codex'
    # The sanitized PostToolUse envelope comes from Codex CLI 0.179.0.
    data = json.loads((fixtures / 'post_apply_patch_text.json').read_text())
    root = (tmp_config_dir / 'repo').resolve()
    shutil.copytree(fixtures / 'rule-probe', root)
    with SessionLocal() as db:
        db.add(Repo(name='probe', path=str(root)))
        db.commit()
    data.update(cwd=str(root), transcript_path=str(root / 'rollout.jsonl'))
    monkeypatch.setenv('REGIN_INGEST_BASE_URL', 'http://localhost:8321')
    monkeypatch.setenv('REGIN_TURN_TRACE_STATE_DIR', str(root / 'seen'))
    monkeypatch.setattr(hook_plugin, '_active_agent_type', None)
    monkeypatch.setattr(config, '_read_config_file', lambda _: {})
    monkeypatch.setattr(config, 'provider_handler_config', lambda _: {})
    monkeypatch.setattr(settings, 'bundle_autoload', False)
    monkeypatch.setattr(settings, 'repo_bundle_autoload', False)
    monkeypatch.setattr(settings, 'rule_engines', [
        RuleEngineConfig(id='verified-marker', kind='bundle', bundle_root=root),
    ])
    monkeypatch.setattr(hook_plugin, '_log_ingest_error', Mock())

    def post(url, body):
        res = flask_client.post(urlsplit(url).path, data=body, content_type='application/json')
        if not 200 <= res.status_code < 300:
            return False, HTTPError(url, res.status_code, res.get_data(as_text=True), None, None)
        return True, None

    monkeypatch.setattr(hook_plugin, '_transport', post)
    enabled = {'post_tool_trace', 'rule_check', 'prompt_trace', 'turn_trace'}
    handlers = [h for h in REGISTRY if h.name in enabled]
    _write(root, **{'checked_bad.py': '# PROBE_BAD\n', 'checked_ok.py': '# ok\n', 'ignored.py': '# ignored\n'})
    return data, handlers


def _read_checks(client, sid):
    res = client.get(f'/api/sessions/{sid}')
    assert res.status_code == 200
    return [s for s in res.json['spans'] if s['name'] == 'rule.check']


def test_codex_rule_check_ingest_from_patch(native_patch, flask_client):
    data, handlers = native_patch
    feedback = _context(_dispatch(data, handlers=handlers))
    assert 'checked_bad.py' in feedback and 'verified-marker' in feedback
    assert 'checked_ok.py' not in feedback and 'ignored.py' not in feedback
    checks = _read_checks(flask_client, data['session_id'])
    assert len({s['span_id'] for s in checks}) == 3
    assert {s['attributes']['relative_path']: s['attributes']['status'] for s in checks} == {
        'checked_bad.py': 'violation', 'checked_ok.py': 'ok', 'ignored.py': 'no_applicable_rules',
    }
    expected_matches = {'checked_bad.py': 1, 'checked_ok.py': 0}
    for span in checks:
        attrs = span['attributes']
        assert attrs['source_prompt_id'] == data['turn_id']
        rows = flask_client.get(f"/api/triggers/by-span/{span['span_id']}").json['triggers']
        if attrs['status'] == 'no_applicable_rules':
            assert rows == []
            continue
        row, = rows
        assert (row['file_path'], row['rule_id'], row['match_count']) == (
            attrs['file_path'], 'verified-marker', expected_matches[attrs['relative_path']],
        )
    rows = flask_client.get(f"/api/triggers?session={data['session_id']}").json['items']
    assert len(rows) == 2


def test_codex_rule_trigger_without_span(native_patch, flask_client):
    data, handlers = native_patch
    _write(Path(data['cwd']), **{'checked_ok.py': '# PROBE_BAD\n'})

    @flask_client.application.before_request
    def reject_first_check():
        from flask import request

        if request.path == '/api/session-spans':
            span = request.get_json()
            if span.get('name') == 'rule.check' and span['attributes']['relative_path'] == 'checked_bad.py':
                return {'error': 'rejected check'}, 422

    feedback = _context(_dispatch(data, handlers=handlers))
    assert feedback.count('verified-marker') == 2
    checks = {s['attributes']['relative_path']: s['span_id']
              for s in _read_checks(flask_client, data['session_id'])}
    assert set(checks) == {'checked_ok.py', 'ignored.py'}
    _dispatch(dict(data, session_id=None), handlers=handlers)
    with SessionLocal() as db:
        rows = db.exec(select(RuleTrigger).order_by(RuleTrigger.id)).all()
    assert [(Path(r.file_path).name, r.session_id, r.span_id, r.match_count) for r in rows] == [
        ('checked_bad.py', data['session_id'], None, 1),
        ('checked_ok.py', data['session_id'], checks['checked_ok.py'], 1),
        ('checked_bad.py', None, None, 1),
        ('checked_ok.py', None, None, 1),
    ]


def _rollout_turn(data, prompt, stamp):
    turn_id = data['turn_id']
    events = [
        ('event_msg', {'type': 'task_started', 'turn_id': turn_id}),
        ('event_msg', {'type': 'item_completed', 'turn_id': turn_id,
                       'item': {'type': 'UserMessage', 'id': f'user-{turn_id}',
                                'content': [{'type': 'text', 'text': prompt}]}}),
        ('event_msg', {'type': 'item_completed', 'thread_id': data['session_id'], 'turn_id': turn_id,
                       'item': {'type': 'FileChange', 'id': data['tool_use_id'], 'status': 'completed',
                                'changes': {str(Path(data['cwd']) / 'checked_bad.py'):
                                            {'type': 'add', 'content': '# PROBE_BAD\n'}}}}),
        ('event_msg', {'type': 'task_complete', 'turn_id': turn_id}),
    ]
    path = Path(data['transcript_path'])
    if not path.exists():
        meta = {'id': data['session_id'], 'cwd': data['cwd'], 'cli_version': '0.166.0'}
        events.insert(0, ('session_meta', meta))
    with path.open('a') as rollout:
        for record_type, payload in events:
            rollout.write(json.dumps(dict(type=record_type, timestamp=stamp, payload=payload)) + '\n')


def test_codex_rule_check_survives_trace_reconcile(native_patch, flask_client):
    from lib.trace.codex_transcript import read_usage_codex

    data, handlers = native_patch
    sid = data['session_id']
    check_by_turn = {}
    first = dict(data, tool_input={'command': '*** Begin Patch\n*** Add File: checked_bad.py\n'
                                             '+# PROBE_BAD\n*** End Patch'})
    events = (first, dict(first, turn_id='another-turn', tool_use_id='exec-another'))
    with patch.object(BundleEngine, 'run', autospec=True, side_effect=BundleEngine.run) as run_rule:
        for i, edit in enumerate(events):
            prompt = f'Edit checked_bad.py in turn {i}'
            _dispatch(dict(edit, prompt=prompt, hook_event_name='UserPromptSubmit'),
                      event='UserPromptSubmit', handlers=handlers)
            _dispatch(edit, handlers=handlers)
            active, = [s for s in _read_checks(flask_client, sid)
                       if s['attributes'].get('source_prompt_id') == edit['turn_id']]
            assert active['parent_id'].startswith('promptlive-')
            check_by_turn[edit['turn_id']] = active['span_id']
            _rollout_turn(edit, prompt, f'2026-01-01T01:0{i}:00Z')
            stop = dict(edit, hook_event_name='Stop')
            _dispatch(stop, event='Stop', handlers=handlers)
        rollout = read_usage_codex(data['transcript_path'])
        assert {s['attributes']['tool_use_id'] for s in rollout.tool_spans} == {
            e['tool_use_id'] for e in events
        }
        for _ in range(2):
            spans = flask_client.get(f'/api/sessions/{sid}').json['spans']
            prompts = {s['attributes']['prompt_id']: s['span_id'] for s in spans if s['name'] == 'prompt'}
            tools = [s for s in spans if s['name'] == 'tool.apply_patch']
            assert len(tools) == 2
            checks = [s['span_id'] for s in spans if s['name'] == 'rule.check']
            assert sorted(checks) == sorted(check_by_turn.values())
            for turn, check in check_by_turn.items():
                res = flask_client.get(f'/api/sessions/{sid}/spans/{check}/ancestors')
                assert res.json['chain'] == [prompts[turn], check]
            rows = flask_client.get('/api/triggers/rules/verified-marker').json['events']
            assert sorted((r['session_id'], r['span_id'], r['match_count']) for r in rows) == sorted(
                (sid, check, 1) for check in check_by_turn.values()
            )
        assert run_rule.call_count == 2


def _install_bundle(root):
    bundle = root / '.regin' / 'rules' / 'local'
    manifest = dict(id='local', language_ids=['python'],
                    runner={'kind': 'python', 'entry': 'check.py'})
    rule = dict(id='local-check', checker='mark', triggers=['*.py', '*.pyt'])
    _write(bundle, **{
        'regin-bundle.json': json.dumps(manifest),
        'rules/mark.json': json.dumps(rule),
        'check.py': """import json, sys
from pathlib import Path
p = json.load(sys.stdin)
with open("runs", "a") as f:
    f.write(json.dumps([p["file_path"], p["repo_root"]]) + "\\n")
if "BAD" in Path(p["file_path"]).read_text():
    print(json.dumps({"matches": 1, "details": ["本仓标记违规"]}))
""",
    })
    engine = rule_engines.get('owner:local')
    bundle_trust.trust(str(root), 'local', bundle_trust.fingerprint(bundle, engine.manifest))
    return bundle


def _compare_providers(events, paths):
    rows = events['rule_triggers']
    rows.clear()
    feedback = _context(_dispatch(_patch(paths[0].parent, *paths)))
    codex = [(r['file_path'], r['rule_id'], r['match_count']) for r in rows]
    rows.clear()
    for path in paths:
        _dispatch(dict(tool_name='Edit', tool_input={'file_path': str(path)}), 'claude')
    assert codex == [(r['file_path'], r['rule_id'], r['match_count']) for r in rows]
    return feedback, codex


@pytest.mark.parametrize('order', [('grit', 'radon'), ('radon', 'grit')])
def test_codex_patch_custom_rules(tmp_path, events, monkeypatch, order):
    owner, other = tmp_path / 'owner', tmp_path / 'other'
    for root in (owner, other):
        _index(root)
        with SessionLocal() as session:
            session.add(Repo(name=root.name, path=str(root)))
            session.commit()
    _deploy('python-complexity')
    monkeypatch.setattr(settings, 'repo_bundle_autoload', True)
    monkeypatch.setattr(settings, 'rule_engines', [RuleEngineConfig(id=k, kind=k) for k in order])
    bundle = _install_bundle(owner)
    _write(owner, **{'.regin/config.json': '{"language_extensions":{"python":[".py",".pyt"]}}',
                     'src/code.pyt': 'CHECK BAD'})
    _write(other, **{'src/code.py': '# CHECK BAD\npass\n'})
    paths = [owner / 'src/code.pyt', other / 'src/code.py']
    text, rows = _compare_providers(events, paths)
    assert '本仓标记违规' in text
    assert sorted(rows) == sorted([
        (str(paths[0]), 'demo', 1), (str(paths[0]), 'local-check', 1),
        (str(paths[1]), 'demo', 1), (str(paths[1]), 'python.cyclomatic-complexity.c', 0)])
    with SessionLocal() as session:
        session.delete(session.get(PatternDeployment, events['deployment']))
        session.commit()
    (bundle / 'check.py').write_text((bundle / 'check.py').read_text() + '\n')
    text, rows = _compare_providers(events, paths)
    assert not text
    assert rows == [(str(paths[0]), 'local-check', 0),
                    (str(paths[1]), 'python.cyclomatic-complexity.c', 0)]
    assert events['calls'] == [(str(paths[0]), str(owner)), (str(paths[1]), str(other))] * 2
    runs = (bundle / 'runs').read_text().splitlines()
    assert [json.loads(line) for line in runs] == [[str(paths[0]), str(owner)]] * 2
