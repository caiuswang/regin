import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

import pytest

from hook_manager.core import HookPayload
from lib.providers.codex import patch


@pytest.fixture
def event(tmp_path):
    fixture = Path(__file__).parents[1] / "fixtures/codex/post_apply_patch.json"
    data = json.loads(fixture.read_text())
    data["cwd"] = str(tmp_path)
    (tmp_path / "a.py").write_text("pass\n")
    return data


def _targets(data):
    payload = HookPayload.from_stdin_json("", data)
    before = deepcopy((payload.raw, payload.tool_input, payload.tool_response))
    targets = patch.patch_targets(payload)
    assert (payload.raw, payload.tool_input, payload.tool_response) == before
    return targets


def _command(body):
    return {"command": f"*** Begin Patch\n{body}\n*** End Patch"}


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_codex_patch_targets(event, tmp_path, monkeypatch, newline):
    monkeypatch.chdir(tmp_path)
    cwd = tmp_path / "中文 项目"
    (cwd / "子目录").mkdir(parents=True)
    for name in ("a.py", "子目录/c d.vue", "b.txt", "d.py", "fake.py"):
        (cwd / name).write_text("内容")
    absolute = tmp_path / "e.py"
    absolute.touch()
    event["cwd"] = str(cwd)
    command = _command(f"""*** Add File: a.py
+*** Add File: fake.py
*** Update File: ./a.py
@@
-*** Delete File: a.py
 *** Update File: fake.py
+新内容
*** Update File: b.txt
*** Move to: 子目录/c d.vue
@@
-旧
+新
*** End of File
*** Delete File: d.py
*** Update File: {absolute}
-旧
+新""")
    event["tool_input"] = {"command": command["command"].replace("\n", newline) + newline}
    assert _targets(event) == [str(cwd / "a.py"), str(cwd / "子目录/c d.vue"), str(absolute)]


@pytest.mark.parametrize("body", [
    "*** Add File: a.py  \n+x",
    "*** Update File: b.txt\n*** Move to: a.py \t\n@@\n+x",
    "*** Update File: a.py\n@@\n+x\n*** End of File\n\n  ",
])
def test_patch_marker_whitespace(event, tmp_path, body):
    event["tool_input"] = _command(body)
    assert _targets(event) == [str(tmp_path / "a.py")]


def test_codex_patch_result_contract(event, tmp_path):
    result = json.loads(event["tool_response"])
    expected = [str(tmp_path / "a.py")]
    (tmp_path / "other.py").touch()
    for output in (result["output"], "失败\n*** Add File: other.py"):
        changed = dict(result, output=output)
        for response in (changed, json.dumps(changed)):
            assert _targets(dict(event, tool_response=response)) == expected
    for code in (1, -1, False, 0.0, "0", None):
        failed = dict(result, metadata={"exit_code": code})
        assert not _targets(dict(event, tool_response=failed))
    for response in ("{", "null", {}, [], {"metadata": []}, json.dumps(event["tool_response"])):
        assert not _targets(dict(event, tool_response=response))
    del event["tool_response"]
    assert not _targets(event)


@pytest.mark.parametrize("fields", [
    {"tool_input": []},
    {"tool_input": {"command": ["apply_patch"]}},
    {"tool_input": {"command": "*** Begin Patch\n*** Add File: a.py\n+隐私"}},
    {"tool_input": _command("*** Environment ID: remote\n*** Add File: a.py\n+隐私")},
    {"cwd": "ssh://host/work"},
    {"tool_input": _command("*** Delete File: a.py")},
    {"tool_input": _command("*** Add File: a.py\n+隐私\n*** Move to: a.py")},
    {"tool_input": _command("*** Add File: a.py\n+隐私\n*** Update File: b\n@@")},
    {"tool_input": _command("*** Add File: a.py\n+隐私\n*** Delete File: ssh://host/x")},
    {"tool_input": _command("*** Update File: //host/x\n*** Move to: a.py\n+x")},
    {"tool_input": _command("*** Add File: a.py\n+x\n*** Update File: b\n*** Move to: " + r"\\host\x" + "\n+y")},
])
def test_skipped_patch_logs_only_reason(event, fields, monkeypatch):
    log = Mock()
    monkeypatch.setattr(patch, "log", log)
    assert not _targets(dict(event, **fields))
    assert log.mock_calls and "reason" in str(log.mock_calls)
    assert "隐私" not in str(log.mock_calls)


@pytest.mark.parametrize("fields", [{"agent_type": "claude"}, {"hook_event_name": "PreToolUse"},
                                    {"tool_name": "Bash"}])
def test_other_events_are_ignored(event, fields):
    assert not _targets(dict(event, **fields))


@pytest.mark.parametrize("cwd", [None, ".", 123, "bad\0cwd", "/bad\0cwd"])
def test_only_absolute_paths_without_base(event, tmp_path, monkeypatch, cwd):
    monkeypatch.chdir(tmp_path)
    absolute = tmp_path / "e.py"
    absolute.touch()
    event.pop("cwd")
    if cwd is not None:
        event["cwd"] = cwd
    event["tool_input"] = _command(f"*** Add File: a.py\n+x\n*** Add File: {absolute}\n+y")
    assert _targets(event) == [str(absolute)]


def test_only_readable_text_after_patch(event, tmp_path):
    (tmp_path / "folder").mkdir()
    (tmp_path / "binary").write_bytes(b"a\0b")
    (tmp_path / "invalid").write_bytes(b"\xff")
    (tmp_path / "alias").symlink_to("a.py")
    paths = ("missing", "binary", "folder", "invalid", "alias", "folder/../a.py")
    event["tool_input"] = _command("\n".join(f"*** Add File: {p}\n+x" for p in paths))
    assert _targets(event) == [str(tmp_path / "a.py")]
