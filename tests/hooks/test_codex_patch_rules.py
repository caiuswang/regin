import io
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from hook_manager import config, runner
from hook_manager.core import Handler, HookResponse
from hook_manager.handlers import rule_check
from hook_manager.registry import REGISTRY
from lib import hook_plugin, rule_engines
from lib.orm import SessionLocal
from lib.orm.models import PatternDeployment, Repo
from lib.rule_engines import GritEngine, Violation, bundle_trust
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
