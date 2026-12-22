"""OpenAI Codex CLI provider (codex-cli 0.166 layout)."""

from __future__ import annotations

import functools
import glob
import json
import os
import re
from pathlib import Path

from lib.providers.base import (AgentProvider, LaunchCapabilities, ModelOption,
                                ProviderCapabilities, SkillCatalogLayout)
from lib.providers.launch_caps import TURN_OPTION_FIELDS, model_option
from hook_manager.core import HookPayload, HookResponse, PermissionOption, PermissionRequestInfo


_SKILL_READ_CONTENT_RE = re.compile(r"^\.agents/skills/([^/]+)/content\.md$")


class CodexProvider(AgentProvider):
    provider_id = "codex"
    display_name = "OpenAI Codex"
    capabilities = ProviderCapabilities(
        skills=True,
        hooks=True,
        sessions=True,
        transcript_usage=True,
    )
    experimental = False
    transcript_format = "codex"
    # 0.166 emits a real SessionEnd; synthesizing one from the per-turn Stop
    # would show an interactive session as ended after every turn.
    synthesizes_session_end_from_stop = False
    session_id_env_vars = ("CODEX_THREAD_ID", "CODEX_SESSION_ID")
    mcp_cli = "codex"

    def __init__(self, overrides: dict | None = None):
        self._overrides = overrides or {}

    def hook_events(self) -> tuple[str, ...] | None:
        return (
            "SessionStart",
            "SessionEnd",
            "UserPromptSubmit",
            "PreToolUse",
            "PostToolUse",
            "PermissionRequest",
            "Stop",
            "SubagentStart",
            "SubagentStop",
            "PreCompact",
            "PostCompact",
        )

    def normalize_tool_response(
        self, tool_name: str, tool_input: dict, tool_response: dict | str
    ) -> dict:
        if isinstance(tool_response, str):
            return {"stdout": tool_response}
        return tool_response

    def permission_request_events(self) -> tuple[str, ...]:
        return ("PermissionRequest",)

    def _path(self, key: str, default: Path) -> Path:
        raw = self._overrides.get(key)
        if raw in (None, ""):
            return default
        return Path(os.path.expanduser(str(raw)))

    def global_skills_dir(self) -> Path:
        return self._path("skills_dir", Path.home() / ".agents" / "skills")

    def project_skills_subpath(self) -> tuple[str, ...]:
        return (".agents", "skills")

    def skill_catalog_layout(self) -> SkillCatalogLayout:
        return SkillCatalogLayout(skill_dirs=(self.project_skills_subpath(),
                                              (".agent", "skills")))

    def config_root(self) -> Path:
        # Its skills dir is the shared `~/.agents`, which other agents create.
        return Path.home() / ".codex"

    def build_permission_request_info(self, payload: HookPayload) -> PermissionRequestInfo | None:
        if payload.event != "PermissionRequest":
            return None
        raw = payload.raw
        suggestions = raw.get("permission_suggestions") or raw.get("permission_options") or []
        if not isinstance(suggestions, list):
            suggestions = []
        options = _options_from_suggestions(suggestions)
        if not options:
            options = [
                PermissionOption(
                    id="allow_once",
                    label="Allow once",
                    description="Allow this exact tool call for the current run.",
                ),
                PermissionOption(
                    id="deny",
                    label="Deny",
                    description="Deny this permission request.",
                ),
            ]
        return PermissionRequestInfo(
            tool_name=payload.tool_name,
            tool_input_summary=_summarize_tool_input(payload.tool_input),
            cwd=payload.cwd,
            permission_mode=payload.permission_mode,
            requested_permission=_requested_permission(payload.tool_name, payload.tool_input, raw),
            suggestions=suggestions,
            options=options,
            default_option_id=options[0].id,
        )

    def serialize_permission_decision(
        self,
        info: PermissionRequestInfo,
        selected_option_id: str | None = None,
    ) -> HookResponse:
        return HookResponse(
            permission_decision="ask",
            permission_reason=_format_permission_reason(info),
        )

    def skill_invoke_path(self, skill_id: str) -> str:
        return f".agents/skills/{skill_id}/invoke"

    def skill_content_relpath(self, skill_id: str) -> str:
        return f".agents/skills/{skill_id}/content.md"

    def skill_id_from_read_path(self, file_path: str, *, home: str | None = None) -> str | None:
        if not file_path:
            return None
        home = home or os.path.expanduser("~")
        if file_path.startswith(home):
            rel = file_path[len(home) + 1:]
        else:
            rel = file_path
        m = _SKILL_READ_CONTENT_RE.match(rel)
        return m.group(1) if m else None

    def plans_dir(self) -> Path:
        return self._path("plans_dir", Path.home() / ".codex" / "plans")

    def traces_dir(self) -> Path:
        return self._path("traces_dir", Path.home() / ".codex" / "traces")

    def hook_settings_path(self) -> Path:
        return self._path("hook_settings_path", Path.home() / ".codex" / "hooks.json")

    def hook_manager_config_path(self) -> Path:
        return self._path("hook_manager_config_path", Path.home() / ".codex" / "hook-manager-config.json")

    def mcp_config_path(self) -> Path:
        return self._path("mcp_config_path", Path.home() / ".codex" / "config.toml")

    def hook_payload_log_path(self) -> Path:
        return self._path("hook_payload_log_path", Path.home() / ".codex" / "hook-payloads.jsonl")

    def transcript_projects_dir(self) -> Path:
        return self._path("transcript_projects_dir", Path.home() / ".codex" / "sessions")

    def find_session_transcript(self, session_id: str) -> str | None:
        """`sessions/YYYY/MM/DD/rollout-<ts>-<thread id>.jsonl`. A subagent's
        rollout is named by its own thread id, so the session id only ever
        matches the main rollout."""
        if not session_id:
            return None
        pattern = str(self.transcript_projects_dir() / "**" / f"rollout-*-{session_id}.jsonl")
        matches = glob.glob(pattern, recursive=True)
        return max(matches, key=os.path.getmtime) if matches else None

    def launch_capabilities(self) -> LaunchCapabilities:
        # No tmux: a thread has no rollout before its first turn, so a pane
        # cannot `resume` an id fixed before it starts, and codex takes no
        # caller-chosen id.
        from lib.agent_codex.launcher import UNATTENDED_MODE
        from lib.agent_sdk import client
        models = self._cached_models()
        return {
            "launch_modes": ["sdk"],
            "fields": {"sdk": ["model", "permission_mode", "effort", *TURN_OPTION_FIELDS]},
            "turn_options": {
                "service_tier": ["default", "priority"],
                "reasoning_summary": ["auto", "concise", "detailed", "none"],
            },
            "models": models,
            "default_model": "",
            "permission_modes": list(client.PERMISSION_MODES),
            "default_permission_mode": UNATTENDED_MODE,
            "binary": "codex",
            "pane_commands": [],
            "labels": {"sdk": "app-server"},
        }

    def _cached_models(self) -> list[ModelOption]:
        """The models codex itself lists, from the cache it refreshes on its
        own; regin never fetches the model list."""
        path = self._path("models_cache_path", Path.home() / ".codex" / "models_cache.json")
        try:
            models = json.loads(path.read_text(encoding="utf-8")).get("models") or []
        except (OSError, ValueError, AttributeError):
            return []
        return [_codex_model(m) for m in models
                if isinstance(m, dict) and m.get("slug")
                and m.get("visibility", "list") == "list"]

    def channel_launcher(self):
        from lib.agent_codex.launcher import launch_run
        return functools.partial(launch_run, provider=self)

    def skill_invocation(self, name: str, args: str, also: list[str]) -> str:
        """The armed skill itself rides the turn as a `skill` input item
        (`lib.agent_codex.launcher`), so the prompt carries only its
        arguments and the further skills, named for the agent to load."""
        line = f"{args}\n\n" if args else ""
        if also:
            named = ", ".join(f"`{n}`" for n in also)
            line += ("Also read and follow these skills — each is "
                     "`<name>/SKILL.md` under `.agents/skills`, in the project "
                     f"or in your home: {named}.\n\n")
        return line

    def resolve_transcript_path(self, payload: HookPayload) -> str | None:
        """A subagent's hooks carry the parent's `session_id` and `agent_id`
        but point `transcript_path` at the subagent's own rollout; ingesting
        that as the parent's would post the subagent's turns as the main
        conversation's."""
        if (payload.raw or {}).get("agent_id"):
            return self.find_session_transcript(payload.session_id)
        return super().resolve_transcript_path(payload)

    def subagent_transcript_paths(self, main_path: str) -> list[str]:
        from lib.trace.codex_subagents import subagent_rollouts
        return [path for _agent, _call, path in subagent_rollouts(self, main_path)]

    def reconcile_subagents(self, session_id: str, *, live: bool = False) -> None:
        try:
            from hook_manager.handlers.turn_trace.cache import _load_seen
            from lib.trace.codex_subagents import reconcile_codex_subagents
            reconcile_codex_subagents(self, session_id, seen=_load_seen(session_id))
        except Exception:
            from lib.activity_log import get_activity_logger
            get_activity_logger("trace_ingest").error(
                "codex_subagent_reconcile_failed", session_id=session_id,
                exc_info=True)

    def parse_transcript(self, transcript_path: str, *, max_text_bytes: int | None = None):
        from lib.trace.codex_transcript import read_usage_codex
        return read_usage_codex(transcript_path, max_text_bytes=max_text_bytes)


def _summarize_tool_input(tool_input: dict) -> dict:
    # Codex never carries a `pattern` arg, so drop it from the default key set.
    from lib.trace.tool_input_summary import summarize_tool_input
    return summarize_tool_input(
        tool_input, keys=("command", "description", "file_path", "path", "url"),
    )


def _requested_permission(tool_name: str | None, tool_input: dict, raw: dict) -> str:
    justification = _nonempty_str(raw.get("justification"))
    if justification:
        return justification[:500]
    command = _nonempty_str(tool_input.get("command")) if tool_name == "Bash" else None
    if command:
        return f"Run shell command: {command[:500]}"
    path = _nonempty_str(tool_input.get("file_path") or tool_input.get("path"))
    if path:
        return f"Use {tool_name or 'tool'} on {path[:500]}"
    return f"Use tool: {tool_name or 'unknown'}"


def _nonempty_str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _options_from_suggestions(suggestions: list[dict]) -> list[PermissionOption]:
    options: list[PermissionOption] = []
    for i, suggestion in enumerate(suggestions):
        if not isinstance(suggestion, dict):
            continue
        option_id = str(suggestion.get("id") or f"option_{i + 1}")
        options.append(PermissionOption(
            id=option_id,
            label=str(suggestion.get("label") or option_id.replace("_", " ").title()),
            description=str(suggestion.get("description") or ""),
            updated_permissions=[suggestion],
        ))
    if not any(o.id == "deny" for o in options):
        options.append(PermissionOption(
            id="deny",
            label="Deny",
            description="Deny this permission request.",
        ))
    return options


def _format_permission_reason(info: PermissionRequestInfo) -> str:
    lines = [
        f"Permission requested: {info.requested_permission}",
        f"Tool: {info.tool_name or 'unknown'}",
    ]
    if info.cwd:
        lines.append(f"CWD: {info.cwd}")
    if info.tool_input_summary:
        details = ", ".join(f"{k}={v}" for k, v in info.tool_input_summary.items())
        lines.append(f"Details: {details}")
    if info.options:
        option_text = "; ".join(
            f"{option.id} ({option.label})" for option in info.options
        )
        lines.append(f"Options: {option_text}")
    if info.default_option_id:
        lines.append(f"Default option: {info.default_option_id}")
    return "\n".join(lines)


def _codex_model(entry: dict) -> ModelOption:
    levels = [level.get("effort") if isinstance(level, dict) else level
              for level in entry.get("supported_reasoning_levels") or []]
    return model_option(entry["slug"], entry.get("display_name") or "",
                        [lvl for lvl in levels if isinstance(lvl, str) and lvl],
                        entry.get("default_reasoning_level") or "")
