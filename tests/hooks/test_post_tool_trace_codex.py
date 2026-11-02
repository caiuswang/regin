import pytest

from hook_manager.core import HookPayload
from hook_manager.handlers import post_tool_trace
from lib import hook_plugin
from lib.providers.codex import CodexProvider


@pytest.mark.parametrize("output", ["hello\nworld\n", ""])
def test_codex_bash_string_response_emits_span(monkeypatch, output):
    spans = []
    monkeypatch.setattr(hook_plugin, "post_span", lambda **kw: spans.append(kw))
    payload = HookPayload.from_stdin_json("PostToolUse", {
        "agent_type": "codex",
        "session_id": "session_codex_output",
        "tool_name": "Bash",
        "tool_input": {"command": "echo hello"},
        "tool_use_id": "exec-codex-output",
        "tool_response": output,
    })

    post_tool_trace.handle(payload)

    assert len(spans) == 1
    assert spans[0]["name"] == "tool.Bash"
    attrs = spans[0]["attributes"]
    assert attrs.get("stdout", "") == output
    assert attrs["command_preview"] == "echo hello"
    assert attrs["tool_use_id"] == "exec-codex-output"


@pytest.mark.parametrize("output", ["hello\n", ""])
def test_codex_normalizes_string_response(output):
    assert CodexProvider().normalize_tool_response("Bash", {}, output) == {"stdout": output}


def test_codex_preserves_structured_response():
    response = {"stdout": "hello\n", "stderr": "warning", "interrupted": True}
    assert CodexProvider().normalize_tool_response("Bash", {}, response) is response
