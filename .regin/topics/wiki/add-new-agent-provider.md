# Adding a new agent provider

regin captures, steers, and renders sessions from multiple coding-agent CLIs (`claude`, `codex`, `agy`, `kimi`, `codebuddy`, `workbuddy`, plus the `generic` fallback). The capture, steering, and trace-UI pipeline is written against **one canonical payload and span-attribute contract**. The **`AgentProvider` adapter** (`lib/providers/base.py`) is the seam that maps each vendor's paths, hooks, launch protocol, and transcript format onto that shared contract without scattering `if agent == "..."` branches across the codebase.

## Two capture modes — and the recurring UI gap trap

Providers enter regin's trace store through one of two paths:

1. **Hook-first (`claude`, `kimi`)** — `PostToolUse` fires live into `hook_manager/handlers/post_tool_trace.py`, which calls `provider.normalize_tool_response(...)` and then `post_tool_builders.build_tool_attrs(...)` to populate every flat UI attribute (`command_preview`, `stdout`, `diff`, `edit_op`, `content`, `todos`, `questions`, `mcp_input`/`mcp_result`, `user_message`).
2. **Transcript-first (`codex`, `agy`, `codebuddy`, `workbuddy`)** — the provider's transcript parser (`lib/trace/<id>_transcript.py`) emits `TranscriptUsage.tool_spans`, posted by `hook_manager/handlers/turn_trace/transcript_tool_spans.py` and kept fresh by `lib/trace/live_rescan.py`.

**Rule:** A transcript-first parser MUST NOT hand-roll its own ad-hoc tool attribute dict (e.g., dumping everything into `output` or `summarize_tool_input`). It must normalize tool names/args via `provider.normalize_tool_call(...)`, reshape raw tool results via `provider.normalize_tool_response(...)`, and delegate to `hook_manager/handlers/post_tool_builders.py` (`build_tool_attrs`). Every trace UI surface silently falls through to a bare `InlineToolRow` or `"metadata only"` when a required flat key is absent — no exception is raised.

## The span-to-UI attribute contract

Every provider's tool spans (hook or transcript) must satisfy the attributes read by `frontend/src/components/conversation/ConversationSpanCard.vue`, `frontend/src/utils/traceFormatters.js`, `frontend/src/utils/spanBody.js`, `frontend/src/utils/presentModel.js`, `frontend/src/components/files/source.js`, and `web/blueprints/trace/sessions/tasks.py`:

| Canonical span name | Required flat attributes | Consuming surfaces |
|---|---|---|
| `tool.Bash` | `command_preview`, `command` (when > preview cap), `stdout`/`stderr`, optional `command_description`, `background_task_id`, `persisted_output_path` | `BashCard.vue`, `rendersAsBashCard`, `presentModel.termFor`, search & diagnosis |
| `tool.Read` | `file_path`, `content` (string, not `output`), optional `start_line`, `num_lines`, `total_lines` | `InlineToolRow.vue` View button (`readSpanSource`), `spanBody.js`, `presentModel` |
| `tool.Edit` / `tool.MultiEdit` / `tool.Write` | `file_path`, `diff` (unified hunks), `edit_op` (`edit` / `multi_edit` / `write`), `added_lines`, `removed_lines` | `DiffCard.vue`, `presentModel` |
| `tool.TodoList` | `todos: [{task_id, subject, status}]` (whole-list snapshot tools such as Kimi `TodoList` or Agy `update_steps`) | `web/blueprints/trace/sessions/tasks.py` → `TaskListCard.vue` & session header |
| `tool.Agent` | `prompt`, `description`, optional `subagent_type` | `spanBody.js`, `agentLaunchLabel`, `SubagentCard.vue` |
| `tool.AskUserQuestion` | `questions: [{question, header, options: [{label, ...}], multiSelect}]`, optional `answers` | `AskUserQuestionCard.vue`, `presentModel.askFor` |
| `tool.Grep` / `tool.Glob` | `pattern`, optional `file_path` | `fullLabel`, `toolLabel`, search |
| `tool.WebSearch` / `tool.WebFetch` | `query` / `url`, `fetch_prompt` | `fullLabel`, `toolLabel` |
| `tool.mcp__*` | `mcp: true`, `mcp_input`, `mcp_result` (and `user_message` for `send_to_user`) | `McpCallDetail`, `UserNoticeBody.vue`, `presentModel.mcpFor` |
| Unmapped `tool.<Name>` | `tool_input` (capped preview dict), `tool_output` (string, not `output`) | `spanBody.js` generic `tool.*` branch, `CondensedRow`, `presentModel` |
| `task.notification` | `summary`, `status`, optional `task_id`, `result` | `TaskNotificationCard.vue`, `spanBody.js` |

Also check `web/blueprints/trace/sessions/map_view.py` (`_MAP_KEEP_ATTR_KEYS`) whenever a new span type needs an attribute on the light structural `/map` before lazy `/spans/<id>/content` loads, and set `TurnUsage.usage_complete = False` on incomplete/streaming turns so `_post_live_turn_data` does not permanently lock a 0-token turn into the seen-uuid cache.

## The contract — `lib/providers/base.py`

`AgentProvider` exposes class-level identity/format flags and overridable hooks:

- **Identity & format flags:** `provider_id`, `display_name`, `capabilities: ProviderCapabilities`, `hook_config_format` (`"json"` | `"toml"` | `"agy"`), `hook_output_format` (`"claude"` | `"kimi"` | `"agy"`), `transcript_format` (`"claude"` | `"kimi"` | `"codex"` | `"agy"` | `"codebuddy"`), `synthesizes_session_end_from_stop`, `mcp_cli`.
- **Launch & steering:** `launch_capabilities()`, `channel_launcher()`, `acp_argv()`, `acp_env()`, `acp_client_capabilities()`, `resolve_acp_mode()`, `validate_resume_workspace()`, `acp_turn_snapshot()`, `acp_turn_error_after()`. Providers speaking ACP reuse `lib/agent_acp/`; Codex speaks its own app-server daemon under `lib/providers/codex/` + `lib/agent_codex/`.
- **Transcript & subagents:** `find_session_transcript(session_id)`, `resolve_transcript_path(payload)`, `parse_transcript(path, ...)`, `subagent_transcript_paths(main_path)`, `reconcile_subagents(session_id, live=...)`. For SQLite WAL stores (like `agy`), `lib/trace/live_rescan.py` tracks both `.db` and `.db-wal` freshness and runs first-view rescan inline for transcript-first formats (`codex`, `agy`).
- **Tool & payload normalization:** `normalize_tool_call(tool_name, tool_input)`, `normalize_tool_response(tool_name, tool_input, tool_response)`, `tool_failure_error_text(raw_error)`, `tool_failure_is_user_rejection(raw_error)`.
- **Hooks & permissions:** `hook_events()`, `permission_request_events()`, `build_permission_request_info(payload)`, `serialize_permission_decision(info, ...)`, `permission_awaits_human(payload)`.
- **Paths & skills:** `global_skills_dir()`, `project_skills_subpath()`, `skill_catalog_layout()`, `skill_id_from_read_path()`, `hook_settings_path()`, `mcp_config_path()`, `hook_manager_config_path()`, `hook_payload_log_path()`, `transcript_projects_dir()`.

## Registry, settings, hooks & web wiring

- **Registry (`lib/providers/registry.py`):** add to `_PROVIDER_BUILDERS`, `provider_id_from_model`, and `canonical_agent_kind`. Pass explicit `--agent-type <id>` on installed hook commands so sessions running another vendor's model never mis-resolve.
- **Settings (`lib/settings.py`):** add the id to the `active_provider` literal; path overrides stay strictly within `ProviderPathOverrides`.
- **Hooks & MCP:** wire `hook_config_format` in `lib/hooks_wiring.py` (e.g. `lib/providers/kimi_hooks.py` for TOML, `lib/providers/agy_hooks.py` for named JSON groups), payload field aliasing in `hook_manager/core.py`, stdout serialization in `hook_manager/runner.py`, and MCP config merging in `lib/providers/mcp_registration.py`.
- **Import, pricing & UI:** register the transcript scanner in `lib/trace/transcript_import.py`, model-id normalization in `lib/tokens/pricing.py`, and provider icon/locale/row metadata in `frontend/src/utils/sessionRowFormat.js`, `frontend/src/components/SettingsProviders.vue`, and `frontend/src/locales/`.

## Checklist for adding a new provider

1. Subclass `AgentProvider` in `lib/providers/<id>/__init__.py`; register in `lib/providers/registry.py` and `lib/settings.py`.
2. Wire hook config/normalization/stdout (`lib/hooks_wiring.py`, `hook_manager/core.py`, `hook_manager/runner.py`) and MCP registration (`lib/providers/mcp_registration.py`).
3. Implement `normalize_tool_call` and `normalize_tool_response` on the provider, and route transcript `tool_spans` through `post_tool_builders.build_tool_attrs` so every core tool type (`Bash`, `Read`, `Edit`/`MultiEdit`/`Write`, `TodoList`, `Agent`, `AskUserQuestion`, `WebSearch`, `mcp__*`, generic tools, `task.notification`) satisfies the span-to-UI contract.
4. Wire `lib/trace/live_rescan.py`, `lib/trace/transcript_import.py`, `lib/tokens/pricing.py`, and launch/steer (`lib/agent_acp/` or custom channel).
5. Add the provider to the contract and parity tests and run:

```bash
.venv/bin/python -m pytest -q -n auto --dist=loadfile \
  tests/core/test_providers.py \
  tests/skills/test_provider_parity.py \
  tests/trace/test_provider_span_ui_contract.py \
  tests/trace/test_agy_transcript.py \
  tests/hooks/test_agy_hooks.py \
  tests/hooks/test_kimi_hooks_toml.py \
  tests/trace/test_kimi_transcript.py
```
