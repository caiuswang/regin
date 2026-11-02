"""Feature #197 S3 — regin's MCP servers registered into Codex through `codex mcp`."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cli import output as cli_output
from cli.app import app
from lib import settings as settings_mod
from lib.providers import build_provider
from lib.providers.base import ProviderCapabilities
from lib.providers.codex import CodexProvider
from lib.providers.mcp_registration import (
    MEMORY,
    NO_SEND_TO_USER,
    REGIN,
    SEND_TO_USER,
    McpCliFailed,
    McpConfigUnreadable,
    register_provider,
    server_entry,
)

GITNEXUS = '[mcp_servers.gitnexus]\ncommand = "npx"\nargs = ["-y", "gitnexus@latest", "mcp"]\n'
LEGACY_SEND_TO_USER = (
    f'[mcp_servers.{SEND_TO_USER}]\ncommand = "/usr/bin/python3"\n'
    'args = ["/old/lib/agent_messages/mcp_server.py"]\n'
)
FAKE_CODEX = (
    '#!/bin/sh\n'
    '[ -d "$CODEX_HOME" ] || { echo "CODEX_HOME points to $CODEX_HOME, which does not exist" >&2; exit 1; }\n'
    'printf \'%s\\t%s\\n\' "$CODEX_HOME" "$*" >> "$FAKE_CODEX_LOG"\n'
)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.setattr(settings_mod.settings, "providers", {})
    return tmp_path


@pytest.fixture
def fake_codex(home, monkeypatch):
    bindir = home / "bin"
    bindir.mkdir()
    script = bindir / "codex"
    script.write_text(FAKE_CODEX)
    script.chmod(0o755)
    log = home / "codex-calls.log"
    monkeypatch.setenv("FAKE_CODEX_LOG", str(log))
    monkeypatch.setenv("PATH", str(bindir))
    return log


@pytest.fixture
def cli_out(monkeypatch):
    buf = io.StringIO()
    monkeypatch.setattr(cli_output, "_stdout", buf)
    return buf


def _calls(log: Path) -> list[tuple[str, str]]:
    if not log.exists():
        return []
    return [tuple(line.split("\t", 1)) for line in log.read_text().splitlines()]


def _config(home: Path, text: str) -> Path:
    cfg = home / ".codex" / "config.toml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(text)
    return cfg


def _toml_server(name: str, entry: dict) -> str:
    return (f"[mcp_servers.{name}]\ncommand = {json.dumps(entry['command'])}\n"
            f"args = {json.dumps(entry['args'])}\n")


def _add_line(name: str, *, hooks: bool = True) -> str:
    entry = server_entry(name, hooks=hooks)
    return " ".join(["mcp", "add", name, "--", entry["command"], *entry["args"]])


class _HooklessCodex(CodexProvider):
    capabilities = ProviderCapabilities(skills=True, hooks=False, sessions=True)


def test_codex_mcp_config_path_is_the_codex_config_toml(home):
    assert build_provider("codex").mcp_config_path() == home / ".codex" / "config.toml"
    moved = CodexProvider({"mcp_config_path": str(home / "alt" / "config.toml")})
    assert moved.mcp_config_path() == home / "alt" / "config.toml"


def test_mcp_register_uses_the_codex_cli(home, fake_codex, cli_out):
    cfg = _config(home, "model = \"gpt-5\"\n\n" + GITNEXUS + "\n" + LEGACY_SEND_TO_USER)
    before = cfg.read_bytes()

    out = CliRunner().invoke(app, ["mcp", "register", "--provider", "codex"])

    assert out.exit_code == 0, out.output
    codex_home = str(home / ".codex")
    assert _calls(fake_codex) == [
        (codex_home, _add_line(MEMORY)),
        (codex_home, _add_line(REGIN)),
        (codex_home, f"mcp remove {SEND_TO_USER}"),
    ]
    assert "gitnexus" not in fake_codex.read_text()
    assert cfg.read_bytes() == before
    assert NO_SEND_TO_USER not in fake_codex.read_text()
    assert "codex: memory, regin" in cli_out.getvalue()
    assert f"removed: {SEND_TO_USER}" in cli_out.getvalue()


def test_explicit_codex_register_works_on_a_fresh_machine(home, fake_codex, cli_out):
    out = CliRunner().invoke(app, ["mcp", "register", "--provider", "codex"])

    assert out.exit_code == 0, out.output
    assert [c[1] for c in _calls(fake_codex)] == [_add_line(MEMORY), _add_line(REGIN)]


def test_repeat_codex_registration_calls_nothing(home, fake_codex):
    _config(home, GITNEXUS + _toml_server(MEMORY, server_entry(MEMORY))
            + _toml_server(REGIN, server_entry(REGIN)))

    result = register_provider(build_provider("codex"))

    assert result.changed is False
    assert result.registered == [MEMORY, REGIN]
    assert result.removed == []
    assert _calls(fake_codex) == []


def test_stale_codex_entry_is_re_added(home, fake_codex):
    stale = {**server_entry(REGIN), "args": ["/old/server.py"]}
    _config(home, _toml_server(MEMORY, server_entry(MEMORY)) + _toml_server(REGIN, stale))

    result = register_provider(build_provider("codex"))

    assert result.changed is True
    assert [c[1] for c in _calls(fake_codex)] == [_add_line(REGIN)]


def test_hookless_codex_launches_regin_without_send_to_user(home, fake_codex):
    register_provider(_HooklessCodex())

    lines = [c[1] for c in _calls(fake_codex)]
    assert lines == [_add_line(MEMORY, hooks=False), _add_line(REGIN, hooks=False)]
    assert lines[1].endswith(NO_SEND_TO_USER)


def test_codex_register_without_codex_on_path(home, monkeypatch, cli_out):
    empty = home / "empty-bin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))

    with pytest.raises(McpCliFailed, match="not on PATH"):
        register_provider(build_provider("codex"))
    out = CliRunner().invoke(app, ["mcp", "register", "--provider", "codex"])
    assert out.exit_code == 1


def test_unreadable_codex_config_is_refused(home, fake_codex):
    cfg = _config(home, "[mcp_servers.gitnexus\ncommand = ")

    with pytest.raises(McpConfigUnreadable):
        register_provider(build_provider("codex"))
    assert _calls(fake_codex) == []
    assert cfg.read_text() == "[mcp_servers.gitnexus\ncommand = "
