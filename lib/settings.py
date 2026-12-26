"""Typed settings for regin (pydantic-settings).

Single declarative source for every path, port, and mode the app reads
at boot. Replaces the hand-rolled merge of `config/settings.json` +
`config/settings.local.json` + `REGIN_*` env vars that used to live in
`lib/config.py`.

Precedence (highest to lowest), mirroring the old behavior:

    REGIN_* environment variable
    > config/settings.local.json (machine-local, gitignored)
    > config/settings.json        (shared, git-tracked)
    > field default (derived from REGIN_DATA_DIR / XDG_DATA_HOME / ~)

The legacy module-level constants that used to live in `lib/config.py`
(PATTERNS_DIR, PROJECT_ROOT, …) plus the settings.json CRUD helpers
(save_settings, get_current_values, SETTINGS_SCHEMA) now live at the
bottom of this module. New code should prefer the `settings` instance.

Hot-path env vars consumed inside request handlers (`REGIN_INGEST_*`,
`REGIN_TRACE_TEST*`) are intentionally NOT surfaced here — those are
read at call time so tests can monkey-patch them. They will migrate
when their consuming modules are refactored.
"""

from __future__ import annotations

import json
import os
import stat
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Literal, Tuple, Type

import portalocker
from pydantic import AliasChoices, Field
from pydantic_settings import (
    BaseSettings,
    JsonConfigSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from lib.settings_models.agents import (
    AgentBridgeConfig,
    AgentMessagesConfig,
    AgentSdkConfig,
    TaskIntegrationsConfig,
    TasksConfig,
)
from lib.settings_models.memory import (
    AgentMemoryConfig,
    TopicEvolutionConfig,
    TopicProposalExternalAgent,
)
from lib.settings_models.providers import (
    ArchiveConfig,
    GraderAspect,
    GraderConfig,
    ProviderConfig,
    ProviderPathOverrides,
    RuleEngineConfig,
    RuleTriggerThresholds,
    TraceRetentionConfig,
)


def _main_worktree(start: Path) -> Path:
    """The *main* checkout for `start`, or `start` itself.

    A linked worktree's `.git` is a FILE holding
    `gitdir: <main>/.git/worktrees/<name>`, so the main checkout is three
    parents up from there. Deliberately a pure function of the filesystem
    rather than `git rev-parse`: it runs while `Settings` is being
    constructed (`settings_customise_sources` reads the config paths below),
    and must not depend on git being installed at all.

    Every failure degrades to `start`, which is the behaviour regin had before
    this existed. Pointing at the *wrong* main would be far worse than not
    finding one: a submodule's `.git` is also a file, but its gitdir sits under
    `.git/modules/`, which is why the `worktrees` path segment is checked.
    """
    marker = start / ".git"
    try:
        if not marker.is_file():
            return start
        text = marker.read_text().strip()
    except OSError:
        return start
    if not text.startswith("gitdir:"):
        return start
    gitdir = Path(text.split(":", 1)[1].strip())
    if not gitdir.is_absolute():
        gitdir = (start / gitdir).resolve()
    if gitdir.parent.name != "worktrees" or gitdir.parent.parent.name != ".git":
        return start
    return gitdir.parent.parent.parent


# Project-root-relative paths — fixed by where this file lives.
_PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent

# The main checkout, when `_PROJECT_ROOT` is a linked worktree. regin's DATA
# stores (trace DB, agent-memory DB, the exported memory tree) belong to the
# project, not to a branch — a worktree that resolved its own would read an
# empty store and report it as a missing step. Everything that identifies
# *this checkout* — source, schema.sql, hook-command ownership, the relpath
# base the rule engines lint against — stays on `_PROJECT_ROOT`.
_MAIN_WORKTREE: Path = _main_worktree(_PROJECT_ROOT)

# `settings.json` is committed, so it travels with the branch and stays
# project-root-relative. `settings.local.json` is machine config (tokens,
# repo paths, engine overrides) and is gitignored, so a worktree would simply
# not have one — it follows the main checkout.
# REGIN_CONFIG_DIR redirects BOTH settings files, for the same reason
# REGIN_TRACE_DB_PATH exists: the settings API writes `settings.json`, so a
# separate process driving the app (the E2E server) otherwise edits the
# committed config of the checkout it was launched from.
_CONFIG_DIR: Path = Path(os.environ.get("REGIN_CONFIG_DIR") or _PROJECT_ROOT / "config")
_SHARED_SETTINGS_PATH: Path = _CONFIG_DIR / "settings.json"
_LOCAL_SETTINGS_PATH: Path = (
    _CONFIG_DIR / "settings.local.json"
    if os.environ.get("REGIN_CONFIG_DIR")
    else _MAIN_WORKTREE / "config" / "settings.local.json"
)


def _xdg_data_home() -> Path:
    """XDG_DATA_HOME or its portable default (`~/.local/share`)."""
    env = os.environ.get("XDG_DATA_HOME")
    return Path(env) if env else Path.home() / ".local" / "share"


def _default_data_dir() -> Path:
    """Honour REGIN_DATA_DIR for the user-local data root. Evaluated at
    class-definition time so `Settings()` with no env picks up the right
    path from the process env."""
    env = os.environ.get("REGIN_DATA_DIR")
    return Path(env) if env else _xdg_data_home() / "regin"


_DATA_DIR_DEFAULT: Path = _default_data_dir()


class Settings(BaseSettings):
    """Declarative view of every configurable value regin reads at boot."""

    model_config = SettingsConfigDict(
        env_prefix="REGIN_",
        extra="ignore",
        case_sensitive=False,
        # Nested blocks are reachable as REGIN_<BLOCK>__<FIELD> (e.g.
        # REGIN_AGENT_MEMORY__DB_PATH). Out-of-process consumers — a
        # `regin serve` spawned by the E2E harness, a hook subprocess — can
        # only be redirected through the environment; without this they had
        # no way to reach anything but a top-level field.
        env_nested_delimiter="__",
        # JSON sources plug in via `settings_customise_sources` below.
    )

    # ── Paths ────────────────────────────────────────────────
    # The repository checkout root. Fixed by where this file lives, not
    # user-configurable; exposed as a field (rather than a constant) so
    # callers read it via `settings.project_root` and tests can redirect
    # it for isolation.
    project_root: Path = Field(default_factory=lambda: _PROJECT_ROOT)

    # The MAIN checkout when `project_root` is a linked git worktree, else
    # the same path. Anchors the per-PROJECT data stores (trace DB, memory DB,
    # exported memory tree) so a worktree shares them instead of creating its
    # own empty ones. Overridable via REGIN_MAIN_WORKTREE for a split install.
    # Not to be confused with `data_dir` (machine-global XDG) or
    # `project_root` (this checkout, which identifies the branch's source).
    main_worktree: Path = Field(default_factory=lambda: _MAIN_WORKTREE)

    # The trace/pattern/auth SQLite file. None resolves to
    # `<main_worktree>/db/regin.db` — the historical constant. Exposed as a
    # field, and honoured by `lib.orm.engine`, so a *separate process* can be
    # pointed at a scratch DB via REGIN_TRACE_DB_PATH. The in-process
    # monkeypatch of `lib.orm.engine.DB_PATH` cannot reach a `regin serve`
    # the test harness spawns, which is how the E2E suite came to run against
    # the developer's real database.
    trace_db_path: Path | None = None

    # Whether `regin serve` watches for Claude Code workflow runs and ingests
    # them. Off for the E2E suite: the watcher imports whatever workflow
    # transcripts happen to sit in the developer's home directory, which makes
    # the suite's baseline data differ per machine.
    workflow_watch: bool = True

    # The user-local data root. Overridable via REGIN_DATA_DIR.
    data_dir: Path = Field(default_factory=_default_data_dir)

    # Where procedure guides (patterns) live. Default:
    # $REGIN_DATA_DIR/patterns. Honours REGIN_PATTERNS_DIR.
    patterns_dir: Path = Field(default=_DATA_DIR_DEFAULT / "patterns")

    # GritQL rule sources + generated indexes. Default:
    # $REGIN_DATA_DIR/grit. Honours REGIN_GRIT_DIR. Used as the default
    # grit dir for a `rule_engines` entry of kind 'grit' that doesn't set
    # its own `grit_dir`.
    grit_dir: Path = Field(default=_DATA_DIR_DEFAULT / "grit")

    # Rule engines (linters, structural rewriters) regin should load.
    # An empty list means regin runs as a generic harness with no rule
    # enforcement at all (unless `bundle_autoload` discovers a bundle).
    rule_engines: list[RuleEngineConfig] = Field(default_factory=list)

    # When true, scan `patterns_dir/*/regin-bundle.{yaml,json}` and load
    # each as a `BundleEngine`. Explicit `rule_engines` entries with the
    # same `id` always win — auto-discovered entries only fill gaps.
    bundle_autoload: bool = True

    # When true, also scan every *registered* repo's `.regin/rules/` for
    # bundles the repo ships itself, so a rule pack can travel with the code
    # it governs. Discovery alone never executes anything: a repo bundle runs
    # only after `regin rules trust`, keyed to a fingerprint of its checker
    # code (see `lib/rule_engines/bundle_trust.py`). Set false to ignore
    # repo-shipped rules entirely.
    repo_bundle_autoload: bool = True

    # Config-only language→file-extension overrides for the PostToolUse
    # rule gate (hook_manager/handlers/rule_check.py). Maps a language id
    # to the file extensions (leading dot, e.g. ".kt") that identify it.
    # Lets you point a rule engine at a brand-new language with no code
    # change: declare the id→extensions here and list the id in an
    # engine's `language_ids`. Consulted BEFORE the lib/languages registry
    # and the handler's built-in fallback map, so it overrides either.
    language_extensions: dict[str, list[str]] = Field(default_factory=dict)

    # User-curated tag definitions YAML.
    tags_path: Path = Field(default=_DATA_DIR_DEFAULT / "config" / "tags.yaml")

    # ── Activity logs (per-feature JSONL via loguru) ─────────
    # Where activity log files live. Default: <data_dir>/logs.
    # Honours REGIN_LOG_DIR. See lib/activity_log.py.
    log_dir: Path = Field(default=_DATA_DIR_DEFAULT / "logs")
    # Age-based retention for rotated activity logs (days).
    log_retention_days: int = 14
    # Size cap per pre-rotation file. Default 50 MB.
    log_max_bytes_per_file: int = 50 * 1024 * 1024
    # Feature registry — typo guard. Unknown features get tagged
    # `feature=other` with a one-time stderr warning. All features
    # share `regin.log`; this list controls validation only.
    activity_log_features: list[str] = Field(
        default_factory=lambda: [
            "hooks", "patterns", "sync", "web", "cli", "rules",
            "trace_ingest", "topics", "auth", "rebuild",
            "agent_messages", "agent_bridge", "agent_sdk", "agent_acp", "agent_codex",
            "live_session",
            "notifications", "tasks", "defects", "features",
            "memory", "grader",
            "goal", "gate", "prompts", "fulltext", "refs", "files", "workbench", "other",
        ]
    )

    # Auto-tagging rules YAML.
    auto_tag_rules_path: Path = Field(default=_DATA_DIR_DEFAULT / "config" / "auto_tag_rules.yaml")

    # Per-user overlay for PostToolUse payload schemas. The validator
    # merges <overlay>/<agent>/<tool>.schema.json on top of the repo-
    # tracked baseline at lib/trace/payload_schemas/<agent>/. Ratifying
    # a drift finding writes to the overlay, never to the baseline, so
    # `git pull` never conflicts with local schema customizations.
    payload_schemas_overlay_dir: Path = Field(
        default=_DATA_DIR_DEFAULT / "payload_schemas",
    )

    # Master switch for the harness Diagnostics surface: PostToolUse
    # payload schema validation, drift recording, and ~/.claude/
    # hook-payloads.jsonl appends. Default OFF — this is a maintainer
    # tool, and common users shouldn't pay the per-hook overhead they
    # didn't ask for. Toggleable from the Diagnostics page or settings.
    diagnostics_enabled: bool = False

    # ── Provider deploy targets ────────────────────────────
    active_provider: Literal["agy", "claude", "codex", "generic", "kimi"] = "claude"
    providers: dict[str, ProviderConfig] = Field(default_factory=dict)

    # When false, only providers not marked `experimental` (plus the active
    # provider) are exposed to UI surfaces like SettingsView / /api/hooks /
    # /api/providers. Flip to true to surface the experimental ones too.
    experimental_providers: bool = False

    # The CodeBuddy-family CLIs relocate their whole config root through
    # their own unprefixed env vars (WorkBuddy's desktop engine runs with
    # CODEBUDDY_CONFIG_DIR=WORKBUDDY_CONFIG_DIR=~/.workbuddy), so regin
    # honours the same names rather than a REGIN_-prefixed copy.
    codebuddy_config_dir: Path | None = Field(
        default=None,
        validation_alias=AliasChoices("CODEBUDDY_CONFIG_DIR", "codebuddy_config_dir"))
    workbuddy_config_dir: Path | None = Field(
        default=None,
        validation_alias=AliasChoices("WORKBUDDY_CONFIG_DIR", "workbuddy_config_dir"))
    codex_home: Path = Field(
        default_factory=lambda: Path.home() / ".codex",
        validation_alias=AliasChoices("CODEX_HOME", "codex_home"))

    # Gate for the dense (semantic) pattern search UI on the Patterns
    # page. When false (default), the "Dense search" toggle, query
    # input, and Route button are hidden. The /patterns/route backend
    # remains reachable so any direct callers keep working.
    experimental_dense_search: bool = False

    # Hybrid pattern-search reranker threshold. The SkillRouter
    # cross-encoder pass runs only when the fused candidate set has at
    # least this many items. Default = 1 (rerank-always, matching
    # SkillRouter's evaluated pipeline). Raise to skip rerank on tiny
    # candidate sets where it adds latency without lift.
    dense_rerank_min_corpus: int = 1

    # When False, `pattern_router.route()` skips the SkillRouter dense
    # leg and ranks via BM25/FTS5 only — no embedding model load, no
    # ~1.2 GB download, no rerank. Ablation at this corpus size
    # (scripts/ablate_pattern_router.py) shows top-1 unchanged vs the
    # full hybrid; flip back to True once the pattern catalog grows
    # past ~100 overlapping items. Distinct from
    # `experimental_dense_search`, which is a UI feature gate.
    pattern_router_dense_enabled: bool = True

    # Legacy Claude-specific path knob kept for back-compat while
    # provider adapters are introduced.
    skills_dir: Path = Field(default_factory=lambda: Path.home() / ".claude" / "skills")

    # ── Discovery ───────────────────────────────────────────
    # Explicit list of registered repository paths. Each entry MUST point
    # at a git working tree; managed through the /repos web UI or the
    # `regin add-repo` / `regin remove-repo` CLI commands.
    repo_paths: list[Path] = Field(default_factory=list)

    # ── Web ─────────────────────────────────────────────────
    web_port: int = 8321

    # ── Mode + external services ────────────────────────────
    # 'standalone' = local SQLite for auth/audit. 'shared' = MySQL.
    mode: Literal["standalone", "shared"] = "standalone"

    # MySQL URL (shared mode). Honours REGIN_DATABASE_URL.
    database_url: str | None = None

    # Optional regin-skillhub server (for `pattern promote`).
    skillhub_url: str = "http://127.0.0.1:8322"

    # Topic proposals are drafted by an external tool-using agent.
    topic_proposal_external_agents: dict[str, TopicProposalExternalAgent] = Field(default_factory=dict)

    # How many non-latest, non-pinned `graph_snapshots` rows to retain
    # per repo. `apply_diff` prunes beyond this after every accept/merge/
    # replace. Pinned rows and `is_latest=1` always survive. Set to 0 to
    # disable inline pruning entirely.
    topic_snapshot_keep: int = 50

    # ── Rule trigger health ─────────────────────────────────
    # Thresholds for classifying each rule as active / noisy / dead on
    # the /trace/triggers tab. Editable via /settings → rule-trigger
    # thresholds card (PR-3 onward).
    rule_trigger_thresholds: RuleTriggerThresholds = Field(default_factory=RuleTriggerThresholds)

    # ── Trace ───────────────────────────────────────────────
    # Capture each assistant turn's response text into session_spans
    # (`assistant_response` spans). Off-switch for users who don't want
    # response text persisted in the trace DB.
    capture_assistant_response: bool = True
    # Per-response byte cap. Spans are bulk-loaded with the session
    # detail response, so the cap stays conservative — anything larger
    # is truncated with a marker before being POSTed to /api/session-spans.
    assistant_response_max_bytes: int = 50_000
    # User-submitted images in prompts: per-image byte cap (drop if over)
    # and per-prompt image-count cap.
    capture_prompt_images: bool = True
    prompt_image_max_bytes: int = 5_000_000   # 5 MB
    prompt_images_max_count: int = 10
    # Files attached to a feature/task/defect/comment that are not images:
    # per-file byte cap, and the per-owner total including images.
    attachment_max_bytes: int = 25_000_000
    attachments_max_count: int = 20

    # ── Agent → human messages (send_to_user inbox + webhook) ─
    agent_messages: AgentMessagesConfig = Field(default_factory=AgentMessagesConfig)

    # ── Agent bridge (HTTP → guarded tmux keystroke injection) ──
    agent_bridge: AgentBridgeConfig = Field(default_factory=AgentBridgeConfig)
    external_codex_approval_thread: str = ""

    # ── Agent SDK (regin-launched sessions with a typed control channel) ──
    agent_sdk: AgentSdkConfig = Field(default_factory=AgentSdkConfig)

    # ── Task capture (API-key POST → agent_tasks idea rows) ──
    tasks: TasksConfig = Field(default_factory=TasksConfig)

    # ── Task ↔ other issue trackers (Linear, …) ──
    # regin's own tracker holds no credential, so it has no field here and no
    # switch: one able to turn it off would let an operator break the rule
    # that a feature key always resolves.
    task_integrations: TaskIntegrationsConfig = Field(
        default_factory=TaskIntegrationsConfig)

    # ── Trace retention (opt-in prune of superseded pending spans) ──
    trace_retention: TraceRetentionConfig = Field(default_factory=TraceRetentionConfig)

    # ── Cold archive packages (lib/archive) ──
    archive: ArchiveConfig = Field(default_factory=ArchiveConfig)

    # ── Cross-session agent memory (lib/memory, separate DB) ──
    agent_memory: AgentMemoryConfig = Field(default_factory=AgentMemoryConfig)

    # ── Post-hoc session rubric grader (lib/grader) ───────────
    grader: GraderConfig = Field(default_factory=GraderConfig)

    # ── Code-driven topic/memory co-evolution (lib/topics drift) ──
    topic_evolution: TopicEvolutionConfig = Field(
        default_factory=TopicEvolutionConfig)

    # Per-model context-window overrides (model id -> token count). Merged
    # on top of the built-in table in `lib/tokens/model_windows.py`. Use
    # this to track windows for in-house or preview models, or to correct
    # the default if Anthropic ships a new window size mid-cycle.
    model_context_windows: dict[str, int] = Field(default_factory=dict)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: Type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> Tuple[PydanticBaseSettingsSource, ...]:
        """Layer: env > settings.local.json > settings.json > defaults."""
        shared = JsonConfigSettingsSource(settings_cls, json_file=_SHARED_SETTINGS_PATH)
        local = JsonConfigSettingsSource(settings_cls, json_file=_LOCAL_SETTINGS_PATH)
        return (init_settings, env_settings, local, shared, file_secret_settings)

    def model_post_init(self, _context) -> None:
        """If path fields were left at their original defaults, rewrite them
        relative to the resolved `data_dir`. Users who set only
        REGIN_DATA_DIR expect every downstream path to follow."""
        if self.data_dir != _DATA_DIR_DEFAULT:
            self._rebase_default_paths()

        # Expand `~` in path fields so downstream `os.path.join(str(path), ...)`
        # doesn't accidentally produce literal `~` components.
        for field in ("patterns_dir", "grit_dir", "tags_path",
                      "auto_tag_rules_path", "skills_dir", "data_dir",
                      "log_dir", "payload_schemas_overlay_dir"):
            current = getattr(self, field)
            expanded = Path(os.path.expanduser(str(current)))
            if expanded != current:
                object.__setattr__(self, field, expanded)

        # Repo paths may be specified as strings in settings.json; expand `~`.
        self._expand_repo_paths()
        return

    # Tuple of (field_name, subpath under _DATA_DIR_DEFAULT) for every
    # path that should follow data_dir when only REGIN_DATA_DIR was set.
    _DEFAULT_REBASE_FIELDS = (
        ("patterns_dir", ("patterns",)),
        ("grit_dir", ("grit",)),
        ("tags_path", ("config", "tags.yaml")),
        ("auto_tag_rules_path", ("config", "auto_tag_rules.yaml")),
        ("log_dir", ("logs",)),
        ("payload_schemas_overlay_dir", ("payload_schemas",)),
    )

    def _rebase_default_paths(self) -> None:
        for field, parts in self._DEFAULT_REBASE_FIELDS:
            default_value = _DATA_DIR_DEFAULT.joinpath(*parts)
            if getattr(self, field) == default_value:
                object.__setattr__(self, field, self.data_dir.joinpath(*parts))

    def _expand_repo_paths(self) -> None:
        expanded_repos = [Path(os.path.expanduser(str(p))) for p in self.repo_paths]
        if expanded_repos != list(self.repo_paths):
            object.__setattr__(self, "repo_paths", expanded_repos)

        # Provider path overrides are optional; expand any ~ values.
        for provider_id, override in self.providers.items():
            for field in (
                "skills_dir",
                "plans_dir",
                "traces_dir",
                "hook_settings_path",
                "hook_manager_config_path",
                "hook_payload_log_path",
                "transcript_projects_dir",
            ):
                current = getattr(override, field)
                if current is None:
                    continue
                expanded = Path(os.path.expanduser(str(current)))
                if expanded != current:
                    setattr(override, field, expanded)


# Module-level singleton. Re-exported so callers can do:
#
#   from lib.settings import settings
#
# If a caller needs a fresh parse (e.g. after `save_settings()` updated
# the JSON files), they should import `reload_settings` and call it.
settings = Settings()


def reload_settings() -> Settings:
    """Re-read env + JSON files and refresh the module singleton IN PLACE.

    The `settings` object's identity is preserved, so modules and tests
    that captured `from lib.settings import settings` at import time see
    the refreshed values — and `monkeypatch.setattr(settings, ...)` always
    lands on the live instance. Returns the same, mutated instance.
    """
    fresh = Settings()
    for _name in type(settings).model_fields:
        object.__setattr__(settings, _name, getattr(fresh, _name))
    return settings


# ── Config-file paths for the settings.json CRUD below ────────────
#
# Kept as module-level constants because the CRUD helpers
# (save_settings / _load_settings / get_current_values), the /settings
# web UI, and several tests reference and monkeypatch them. Every other
# legacy constant was eliminated — callers now read the typed `settings`
# instance directly (e.g. `settings.patterns_dir`, `settings.mode`).

CONFIG_DIR: str = str(_CONFIG_DIR)
SETTINGS_PATH: str = str(_SHARED_SETTINGS_PATH)
SETTINGS_LOCAL_PATH: str = str(_LOCAL_SETTINGS_PATH)


# Settings that are machine-specific (not shared via git). Keyed by raw
# key name because `save_settings(scope)` and web/blueprints/settings.py
# key on the string. `diagnostics_enabled` is per-machine on purpose: a
# laptop can run diagnostics ON while a shared deploy stays OFF, and
# routing it through local keeps the diagnostics pill and the /settings
# page writing to the same file.
LOCAL_SETTINGS_KEYS: set[str] = {
    "repo_paths", "active_provider", "providers",
    "skills_dir", "skillhub_url",
    "patterns_dir", "grit_dir", "tags_path",
    "auto_tag_rules_path",
    "diagnostics_enabled",
}


# Schema the /settings page renders. Each entry is (key, default,
# description); the default mirrors the corresponding Settings field.
# NOTE: `repo_paths` is intentionally omitted — the /repos UI (and
# `regin add-repo`/`remove-repo`) manage it.
SETTINGS_SCHEMA: list[tuple[str, object, str]] = [
    ("web_port", 8321,
     "Web dashboard port"),
    ("active_provider", "claude",
     "Primary agent provider (agy, claude, codex, generic, kimi). Used as the default for single-provider operations and as the source of truth when no explicit provider is given."),
    ("experimental_providers", False,
     "Surface experimental agent providers (generic) in the Settings hook-manager UI. When off, only agy, claude, codex, kimi, codebuddy, workbuddy and the active provider are shown."),
    ("experimental_dense_search", False,
     "Surface the dense (semantic) pattern search UI on the Patterns page (toggle, query input, Route button). When off, only the standard tag/category filters are shown."),
    ("dense_rerank_min_corpus", 1,
     "Hybrid pattern-search reranker threshold: the SkillRouter cross-encoder runs only when the fused candidate set has at least this many items. Default 1 = rerank always."),
    ("skills_dir", str(Path.home() / ".claude" / "skills"),
     "Claude Code skills deploy directory"),
    ("mode", "standalone",
     "Server mode: standalone (local SQLite) or shared (MySQL for users/audit)"),
    ("skillhub_url", "http://127.0.0.1:8322",
     "Base URL of the optional regin-skillhub server (for `pattern promote`)"),
    ("patterns_dir", str(_xdg_data_home() / "regin" / "patterns"),
     "Directory where procedure guides (patterns) are stored (user-local data)"),
    ("grit_dir", str(_xdg_data_home() / "regin" / "grit"),
     "Directory where GritQL rule sources and generated indexes live (user-local data)"),
    ("tags_path", str(_xdg_data_home() / "regin" / "config" / "tags.yaml"),
     "Path to user-curated tag definitions YAML (user-local data)"),
    ("auto_tag_rules_path", str(_xdg_data_home() / "regin" / "config" / "auto_tag_rules.yaml"),
     "Path to auto-tagging rules YAML: repo-name patterns, annotations, base classes (user-local data)"),
    ("capture_assistant_response", True,
     "Capture each assistant turn's response text into session_spans (assistant_response spans)"),
    ("assistant_response_max_bytes", 50_000,
     "Per-response byte cap before truncation (spans are bulk-loaded with session detail)"),
    ("attachment_max_bytes", 25_000_000,
     "Per-file byte cap for a non-image attachment on a feature, task, defect or comment"),
    ("attachments_max_count", 20,
     "Most attachments (images included) one feature, task, defect or comment may carry"),
    ("diagnostics_enabled", False,
     "Maintainer Diagnostics: payload schema validation, drift detection, and raw payload log appends. Default off; turn on if you're debugging the harness or tracking Anthropic payload-shape changes."),
]


# ── settings.json CRUD (backs the /settings web UI) ───────────────

# Keys whose values are file paths — `~` expanded at read time.
_PATH_KEYS: set[str] = {
    "repo_paths", "skills_dir", "patterns_dir",
    "grit_dir", "tags_path", "auto_tag_rules_path",
    "log_dir", "payload_schemas_overlay_dir", "data_dir",
}


def _load_json(path: str) -> dict:
    """Load a JSON file, returning {} on error."""
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _load_settings() -> dict:
    """Merged settings dict: shared (settings.json) + local overrides.

    Returns a plain dict (not the Settings class) because call sites
    dump this to JSON for the dashboard. Prefer the typed `settings`
    instance in new code.
    """
    shared = _load_json(SETTINGS_PATH)
    local = _load_json(SETTINGS_LOCAL_PATH)
    return {**shared, **local}


def _expand_paths(value):
    """Expand `~` in a path string or list of path strings."""
    if isinstance(value, str):
        return os.path.expanduser(value)
    if isinstance(value, list):
        return [os.path.expanduser(v) if isinstance(v, str) else v for v in value]
    return value


def _get(key: str, default):
    """Read a setting from the merged JSON files, preferring the value
    found there over `default`. Path values get `~` expansion.

    Back-compat for call sites wanting a bespoke setting not on the typed
    Settings class. Prefer adding a typed field for new settings.
    """
    value = _load_settings().get(key, default)
    if key in _PATH_KEYS:
        return _expand_paths(value)
    return value


_lock_state = threading.local()


@contextmanager
def settings_file_lock():
    """Exclusive lock over the settings files for a read-modify-write.

    A file lock because the server and the CLI are separate processes
    writing the same files; `flock` also conflicts between two descriptors in
    one process, so request threads queue too. Reentrant per thread, so a
    caller holding it across its own load→`save_settings` does not deadlock.
    """
    if getattr(_lock_state, "held", False):
        yield
        return
    lock_path = SETTINGS_LOCAL_PATH + ".lock"
    os.makedirs(os.path.dirname(lock_path), exist_ok=True)
    with open(lock_path, "a") as fh:
        portalocker.lock(fh, portalocker.LOCK_EX)
        _lock_state.held = True
        try:
            yield
        finally:
            _lock_state.held = False
            portalocker.unlock(fh)


def _write_json_atomic(path: str, data: dict) -> None:
    """Replace `path` in one rename, so a concurrent reader sees the old file
    or the new one, never a truncated one. Writes through a symlink to its
    target and keeps the target's mode."""
    target = os.path.realpath(path)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(target),
                               prefix=os.path.basename(target) + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
        if os.path.exists(target):
            os.chmod(tmp, stat.S_IMODE(os.stat(target).st_mode))
        os.replace(tmp, target)
    except BaseException:
        os.unlink(tmp)
        raise


def _deep_merge(base: dict, updates: dict) -> dict:
    out = dict(base)
    for key, value in updates.items():
        if isinstance(out.get(key), dict) and isinstance(value, dict):
            value = _deep_merge(out[key], value)
        out[key] = value
    return out


def _save_to_file(path: str, updates: dict) -> None:
    """Merge updates into a JSON file."""
    with settings_file_lock():
        existing = _load_json(path)
        existing.update(updates)
        _write_json_atomic(path, existing)


def _route_updates(updates: dict, scope: str) -> tuple[dict, dict]:
    """Split `updates` into (shared, local) writes."""
    if scope == "local":
        return {}, dict(updates)
    local_keys = set(_load_json(SETTINGS_LOCAL_PATH))
    if scope == "auto":
        local_keys |= LOCAL_SETTINGS_KEYS
    local = {k: v for k, v in updates.items() if k in local_keys}
    return {k: v for k, v in updates.items() if k not in local}, local


def save_settings(updates: dict, scope: str = "auto") -> None:
    """Merge updates into the appropriate settings file and write back.

    scope: 'shared' → settings.json (git-tracked), 'local' →
    settings.local.json (gitignored), 'auto' → route each key by
    LOCAL_SETTINGS_KEYS. Under 'shared' and 'auto', a key the local file
    already sets is written to the local file instead: local wins at load,
    so a write to the shared file would report success and change nothing.
    The value replaces the local one whole, so a caller saving a partial
    block must build it from the effective (shared + local) value.

    The process-wide `settings` singleton is refreshed via
    `reload_settings()` so long-running web processes pick up UI edits.
    """
    os.makedirs(CONFIG_DIR, exist_ok=True)

    with settings_file_lock():
        shared, local = _route_updates(updates, scope)
        if shared:
            _save_to_file(SETTINGS_PATH, shared)
        if local:
            _save_to_file(SETTINGS_LOCAL_PATH, local)

    try:
        reload_settings()
    except Exception:
        pass


def get_current_values() -> list[dict]:
    """Return all settings with current values and metadata (for the UI)."""
    shared = _load_json(SETTINGS_PATH)
    local = _load_json(SETTINGS_LOCAL_PATH)
    merged = {**shared, **local}
    result = []
    for key, default, description in SETTINGS_SCHEMA:
        value = merged.get(key, default)
        is_local = key in LOCAL_SETTINGS_KEYS
        result.append({
            "key": key,
            "default": default,
            "value": value,
            "description": description,
            "is_list": isinstance(default, list),
            "is_bool": isinstance(default, bool),
            "overridden": key in merged,
            "scope": "local" if is_local else "shared",
        })
    return result


__all__ = [
    "AgentMemoryConfig",
    "AgentMessagesConfig",
    "GraderAspect",
    "GraderConfig",
    "ProviderPathOverrides",
    "ProviderConfig",
    "RuleEngineConfig",
    "RuleTriggerThresholds",
    "Settings",
    "TopicProposalExternalAgent",
    "settings",
    "reload_settings",
    # Config-file paths + settings.json CRUD (relocated from lib/config.py).
    "CONFIG_DIR", "SETTINGS_PATH", "SETTINGS_LOCAL_PATH",
    "LOCAL_SETTINGS_KEYS", "SETTINGS_SCHEMA",
    "save_settings", "get_current_values", "settings_file_lock",
    "_load_settings", "_get",
]
