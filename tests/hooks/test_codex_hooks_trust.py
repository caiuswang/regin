"""`regin hooks install/status/remove --provider codex` and Codex hook trust.

Codex 0.166 skips an untrusted hook without a word, so installing the
entries is only half the job: these drive the CLI against a fake
`codex app-server` on PATH and check what it was asked to trust.
"""

from __future__ import annotations

import io
import json
import os
import re
import stat
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cli import output as cli_output
from cli.commands import hooks as hooks_cmd
from lib.providers.codex import CodexProvider

_FAKE = Path(__file__).with_name('fake_codex_app_server.py')
_USER_HOOK = {'matcher': '*', 'hooks': [
    {'type': 'command', 'command': 'node /opt/paseo/codex-hook.js', 'timeout': 5}]}


class _Env:
    def __init__(self, codex_home: Path, sink: io.StringIO):
        self.home = codex_home
        self.hooks = codex_home / 'hooks.json'
        self._sink = sink

    def run(self, *args):
        self._sink.truncate(0)
        self._sink.seek(0)
        result = CliRunner().invoke(hooks_cmd.hooks_app, list(args))
        return result, self._sink.getvalue()

    def calls(self) -> list[dict]:
        path = self.home / 'fake-calls.jsonl'
        return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []

    def state(self) -> dict:
        path = self.home / 'fake-config.json'
        config = json.loads(path.read_text()) if path.exists() else {}
        return config.get('hooks', {}).get('state', {})


def _put_fake_codex(bin_dir: Path) -> None:
    script = bin_dir / 'codex'
    script.write_text(f"#!{sys.executable}\n" + _FAKE.read_text())
    script.chmod(script.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def make_env(tmp_path, monkeypatch):
    def build(with_codex: bool = True) -> _Env:
        home = tmp_path / 'home'
        codex_home = home / '.codex'
        codex_home.mkdir(parents=True)
        (codex_home / 'hooks.json').write_text(json.dumps({'hooks': {'Stop': [_USER_HOOK]}}))
        bin_dir = tmp_path / 'bin'
        bin_dir.mkdir()
        if with_codex:
            _put_fake_codex(bin_dir)
        monkeypatch.setenv('HOME', str(home))
        monkeypatch.setenv('PATH', str(bin_dir))
        provider = CodexProvider({'hook_settings_path': codex_home / 'hooks.json'})
        monkeypatch.setattr(hooks_cmd, 'list_visible_provider_ids', lambda: ['codex'])
        monkeypatch.setattr(hooks_cmd, 'list_provider_ids', lambda: ['codex'])
        monkeypatch.setattr(hooks_cmd, 'build_provider', lambda pid: provider)
        sink = io.StringIO()
        monkeypatch.setattr(cli_output, '_stdout', sink)
        monkeypatch.setattr(cli_output, '_stderr', sink)
        return _Env(codex_home, sink)
    return build


def _commands(hooks_json: Path) -> dict[str, list[str]]:
    data = json.loads(hooks_json.read_text())['hooks']
    return {e: [h['command'] for g in groups for h in g['hooks']] for e, groups in data.items()}


def _unrouted_events(commands: dict[str, list[str]]) -> list[str]:
    want = {e: f'-m hook_manager {e} --agent-type codex' for e in CodexProvider().hook_events()}
    return sorted(e for e, needle in want.items()
                  if not any(needle in c for c in commands.get(e, [])))


def _regin_keys(hooks_json: Path) -> list[str]:
    """Each regin entry's trust key — the user's Stop hook holds `stop:0:0`."""
    data = json.loads(hooks_json.read_text())['hooks']
    source = os.path.realpath(hooks_json)
    return sorted(f"{source}:{_snake(e)}:{g}:{i}"
                  for e, groups in data.items() for g, group in enumerate(groups)
                  for i, h in enumerate(group['hooks']) if 'hook_manager' in h['command'])


def _snake(event: str) -> str:
    return re.sub(r'(?<!^)([A-Z])', r'_\1', event).lower()


def _shift_pre_tool_use(env: _Env) -> None:
    """The user puts their own entry ahead of regin's, moving regin's key."""
    data = json.loads(env.hooks.read_text())
    data['hooks']['PreToolUse'].insert(0, _USER_HOOK)
    env.hooks.write_text(json.dumps(data))


def _status_line(out: str) -> str:
    return next(line for line in out.splitlines() if 'hook_manager' in line)


def _hook_manager_row(raw: str) -> dict:
    return next(r for r in json.loads(raw) if r['hook'] == 'hook_manager')


def test_hooks_install_writes_all_events_and_trusts_them(make_env):
    env = make_env()

    result, out = env.run('install', '--provider', 'codex')

    assert result.exit_code == 0, out
    assert set(_commands(env.hooks)) == set(CodexProvider().hook_events())
    assert _unrouted_events(_commands(env.hooks)) == []
    assert json.loads(env.hooks.read_text())['hooks']['Stop'][0] == _USER_HOOK
    (call,) = env.calls()
    (edit,) = call['edits']
    assert (edit['keyPath'], edit['mergeStrategy']) == ('hooks.state', 'upsert')
    assert sorted(edit['value']) == _regin_keys(env.hooks)
    assert 'trusted by Codex' in out

    result, out = env.run('install', '--provider', 'codex')
    assert result.exit_code == 0, out
    assert len(env.calls()) == 1


def test_status_flags_an_untrusted_regin_hook(make_env):
    env = make_env()
    env.run('install', '--provider', 'codex')
    (env.home / 'fake-override.json').write_text(json.dumps({'PreToolUse': 'modified'}))

    result, out = env.run('status', '--provider', 'codex')

    assert result.exit_code == 0, out
    row = _status_line(out)
    assert 'UNTRUSTED' in row
    assert 'PreToolUse' in row
    assert 'Stop' not in row
    _, raw = env.run('status', '--provider', 'codex', '--json')
    hm = _hook_manager_row(raw)
    assert (hm['stale'], hm['trust']['status'], hm['untrusted_events']) == (
        True, 'modified', ['PreToolUse'])


def test_repair_retrusts_after_the_user_shifts_an_entry(make_env):
    env = make_env()
    env.run('install', '--provider', 'codex')
    _shift_pre_tool_use(env)

    _, out = env.run('status', '--provider', 'codex')
    assert 'PreToolUse' in _status_line(out)

    result, out = env.run('repair', '--provider', 'codex')

    assert result.exit_code == 0, out
    (edit,) = env.calls()[-1]['edits']
    assert list(edit['value']) == [f"{os.path.realpath(env.hooks)}:pre_tool_use:1:0"]
    hm = _hook_manager_row(env.run('status', '--provider', 'codex', '--json')[1])
    assert (hm['trust']['status'], hm['stale']) == ('trusted', False)


def test_remove_drops_only_regin_trust_entries(make_env):
    env = make_env()
    user_key = f"{os.path.realpath(env.hooks)}:stop:0:0"
    env.run('install', '--provider', 'codex')
    (env.home / 'fake-config.json').write_text(json.dumps(
        {'hooks': {'state': {**env.state(), user_key: {'trusted_hash': 'sha256:user'}}}}))
    _shift_pre_tool_use(env)
    env.run('repair', '--provider', 'codex')

    result, out = env.run('remove', '--provider', 'codex')

    assert result.exit_code == 0, out
    assert _commands(env.hooks) == {'Stop': ['node /opt/paseo/codex-hook.js'],
                                    'PreToolUse': ['node /opt/paseo/codex-hook.js']}
    assert env.state() == {user_key: {'trusted_hash': 'sha256:user'}}


def test_install_adds_the_hooks_feature_only_over_the_legacy_switch(make_env):
    env = make_env()
    (env.home / 'fake-config.json').write_text(json.dumps({'features': {'codex_hooks': True}}))

    env.run('install', '--provider', 'codex')

    paths = [e['keyPath'] for e in env.calls()[0]['edits']]
    assert paths == ['features.hooks', 'hooks.state']


def test_hooks_install_without_codex_on_path(make_env):
    env = make_env(with_codex=False)

    result, out = env.run('install', '--provider', 'codex')

    assert result.exit_code != 0
    assert set(_commands(env.hooks)) == set(CodexProvider().hook_events())
    assert '/hooks' in out
    assert 'codex is not on PATH' in out


def test_one_untrusted_hook_marks_its_event_even_beside_a_trusted_twin():
    from lib.providers.codex.trust import _report
    hooks = [{'eventName': 'stop', 'trustStatus': 'modified'},
             {'eventName': 'stop', 'trustStatus': 'trusted'}]
    report = _report(hooks, ['Stop'], '/x')
    assert (report['status'], report['untrusted_events']) == ('modified', ['Stop'])
