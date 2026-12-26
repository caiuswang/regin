"""Google Antigravity CLI (`agy`) provider adapter."""

from __future__ import annotations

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
