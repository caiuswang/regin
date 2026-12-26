"""Google Antigravity CLI (`agy`) provider adapter."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

from lib.providers.base import (
    AgentProvider,
    ProviderCapabilities,
    SkillCatalogLayout,
)

if TYPE_CHECKING:
    from hook_manager.core import HookPayload

_SKILL_READ_CONTENT_RE = re.compile(
    r"^(?:\.agents|\.gemini/config|\.gemini|\.agent)/skills/([^/]+)/content\.md$"
)

_TOOL_NAME_MAP: dict[str, str] = {
    "run_command": "Bash",
    "read_file": "Read",
    "view_file": "Read",
    "edit_file": "Edit",
    "replace_file_content": "Edit",
    "multi_replace_file_content": "Edit",
    "write_file": "Write",
    "write_to_file": "Write",
    "grep_search": "Grep",
    "find_by_name": "Glob",
    "invoke_subagent": "Agent",
    "ask_question": "AskUserQuestion",
}

_TOOL_ARG_ALIASES: dict[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "Bash": (("command", ("CommandLine", "command_line")),),
    "Read": (
        ("file_path", ("Path", "path", "AbsolutePath", "absolute_path")),
        ("offset", ("StartLine", "start_line")),
    ),
    "Edit": (
        ("file_path", ("Path", "path", "TargetFile", "target_file")),
        ("old_string", ("Target", "target")),
        ("new_string", ("Replacement", "replacement")),
    ),
    "Write": (
        ("file_path", ("Path", "path", "TargetFile", "target_file")),
        ("content", ("Content", "content", "CodeContent", "code_content")),
    ),
    "Grep": (
        ("pattern", ("Query", "query")),
        ("path", ("SearchPath", "search_path")),
    ),
    "Glob": (
        ("pattern", ("Pattern", "pattern")),
        ("path", ("SearchDirectory", "search_directory")),
    ),
    "Agent": (
        ("prompt", ("Prompt", "prompt")),
        ("description", ("Role", "role")),
    ),
}


def _first_present(mapping: dict, keys: tuple[str, ...]):
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return None


def _strip_tool_summary(mapping: dict) -> dict:
    return {
        k: v for k, v in mapping.items()
        if k not in ("toolSummary", "tool_summary")
    }


_MCP_META_KEYS = frozenset({
    "ServerName", "server_name", "ToolName", "tool_name", "Arguments", "arguments",
})


def _mcp_tool_name(tool_input: dict) -> str:
    server = tool_input.get("ServerName") or tool_input.get("server_name")
    tool = tool_input.get("ToolName") or tool_input.get("tool_name")
    if isinstance(server, str) and server and isinstance(tool, str) and tool:
        return f"mcp__{server}__{tool}"
    return "call_mcp_tool"


def _parse_mcp_args(raw_args: object) -> dict | None:
    if isinstance(raw_args, dict):
        return raw_args
    if not isinstance(raw_args, str):
        return None
    try:
        parsed = json.loads(raw_args)
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _normalize_mcp_tool_call(tool_input: dict) -> tuple[str, dict]:
    canonical = _mcp_tool_name(tool_input)
    raw_args = tool_input.get("Arguments")
    if raw_args is None:
        raw_args = tool_input.get("arguments")
    parsed = _parse_mcp_args(raw_args)
    if parsed is not None:
        return canonical, _strip_tool_summary(parsed)
    return canonical, {
        k: v for k, v in _strip_tool_summary(tool_input).items()
        if k not in _MCP_META_KEYS
    }


class AgyProvider(AgentProvider):
    provider_id = "agy"
    display_name = "Antigravity"
    experimental = False
    capabilities = ProviderCapabilities(
        skills=True,
        hooks=True,
        sessions=True,
        transcript_usage=True,
    )
    hook_config_format = "agy"
    hook_output_format = "agy"
    transcript_format = "agy"
    synthesizes_session_end_from_stop = False
    supports_guard_entries = False
    supports_mods = False
    mcp_cli = None
    acp_unattended_mode = "default"

    def __init__(self, overrides: dict | None = None):
        self._overrides = overrides or {}

    def _path(self, key: str, default: Path) -> Path:
        raw = self._overrides.get(key)
        if raw in (None, ""):
            return default
        return Path(os.path.expanduser(str(raw)))

    def config_root(self) -> Path:
        return Path.home() / ".gemini" / "config"

    def antigravity_cli_dir(self) -> Path:
        return Path.home() / ".gemini" / "antigravity-cli"

    def regin_state_dir(self) -> Path:
        return self.antigravity_cli_dir() / "regin"

    def hook_events(self) -> tuple[str, ...] | None:
        return (
            "SessionStart",
            "PreInvocation",
            "PreToolUse",
            "PostToolUse",
            "Stop",
        )

    def global_skills_dir(self) -> Path:
        return self._path("skills_dir", self.config_root() / "skills")

    def project_skills_subpath(self) -> tuple[str, ...]:
        return (".agents", "skills")

    def skill_catalog_layout(self) -> SkillCatalogLayout:
        return SkillCatalogLayout(
            skill_dirs=(
                (".agents", "skills"),
                (".gemini", "config", "skills"),
                (".gemini", "skills"),
                (".agent", "skills"),
            )
        )

    def skill_invoke_path(self, skill_id: str) -> str:
        return f".agents/skills/{skill_id}/invoke"

    def skill_launch_path(self, skill_id: str) -> str:
        return f".agents/skills/{skill_id}/launch"

    def skill_content_relpath(self, skill_id: str) -> str:
        return f".agents/skills/{skill_id}/content.md"

    def skill_id_from_read_path(
        self, file_path: str, *, home: str | None = None
    ) -> str | None:
        if not file_path:
            return None
        home = home or os.path.expanduser("~")
        rel = file_path[len(home) + 1:] if file_path.startswith(home) else file_path
        m = _SKILL_READ_CONTENT_RE.match(rel)
        return m.group(1) if m else None

    def plans_dir(self) -> Path:
        return self._path("plans_dir", self.regin_state_dir() / "plans")

    def traces_dir(self) -> Path:
        return self._path("traces_dir", self.regin_state_dir() / "traces")

    def hook_settings_path(self) -> Path:
        return self._path("hook_settings_path", self.config_root() / "hooks.json")

    def mcp_config_path(self) -> Path | None:
        return self._path("mcp_config_path", self.config_root() / "mcp_config.json")

    def hook_manager_config_path(self) -> Path:
        return self._path(
            "hook_manager_config_path",
            self.regin_state_dir() / "hook-manager-config.json",
        )

    def hook_payload_log_path(self) -> Path:
        return self._path(
            "hook_payload_log_path",
            self.regin_state_dir() / "hook-payloads.jsonl",
        )

    def transcript_projects_dir(self) -> Path:
        return self._path(
            "transcript_projects_dir",
            self.antigravity_cli_dir() / "conversations",
        )

    def summaries_db_path(self) -> Path:
        return self.transcript_projects_dir().parent / "conversation_summaries.db"

    def find_session_transcript(self, session_id: str) -> str | None:
        if (
            not session_id
            or "/" in session_id
            or "\\" in session_id
            or "\x00" in session_id
            or session_id in (".", "..")
        ):
            return None
        candidate = self.transcript_projects_dir() / f"{session_id}.db"
        return str(candidate) if candidate.is_file() else None

    def resolve_transcript_path(self, payload: HookPayload) -> str | None:
        # Hook payloads point transcriptPath at brain/<id>/.../transcript.jsonl,
        # which omits call_id, execution_id, and in-flight steps; always resolve
        # the authoritative conversations/<id>.db instead.
        return self.find_session_transcript(payload.session_id or "")

    def parse_transcript(self, transcript_path: str, *, max_text_bytes: int | None = None):
        from lib.trace.agy_transcript import read_usage_agy

        return read_usage_agy(
            transcript_path,
            max_text_bytes=max_text_bytes,
            summaries_db_path=self.summaries_db_path(),
        )

    def subagent_transcript_paths(self, main_path: str) -> list[str]:
        from lib.trace.agy_subagents import subagent_db_paths

        return [path for _child_id, path in subagent_db_paths(self, main_path)]

    def reconcile_subagents(self, session_id: str, *, live: bool = False) -> None:
        try:
            from hook_manager.handlers.turn_trace.cache import _load_seen
            from lib.trace.agy_subagents import reconcile_agy_subagents

            reconcile_agy_subagents(
                self, session_id, seen=_load_seen(session_id), live=live
            )
        except Exception:
            from lib.activity_log import get_activity_logger

            get_activity_logger("trace_ingest").error(
                "agy_subagent_reconcile_failed",
                session_id=session_id,
                exc_info=True,
            )

    def normalize_tool_call(
        self, tool_name: str | None, tool_input: dict
    ) -> tuple[str | None, dict]:
        if not tool_name:
            return tool_name, tool_input
        args = tool_input if isinstance(tool_input, dict) else {}
        if tool_name == "call_mcp_tool":
            return _normalize_mcp_tool_call(args)
        canonical = _TOOL_NAME_MAP.get(tool_name, tool_name)
        aliases = _TOOL_ARG_ALIASES.get(canonical)
        if not aliases:
            return canonical, args
        out = dict(args)
        for dest, sources in aliases:
            if out.get(dest) is None:
                val = _first_present(args, sources)
                if val is not None:
                    out[dest] = val
        return canonical, out

    def tool_failure_error_text(self, raw_error: object) -> str:
        if isinstance(raw_error, str):
            return raw_error.strip()
        if isinstance(raw_error, dict):
            for key in ("message", "error", "userMessage", "user_message"):
                val = raw_error.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()
        return ""
