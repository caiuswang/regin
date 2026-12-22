# Architecture

System internals for developers working on regin itself. For setup and usage, see [README.md](README.md).

This doc is the **stable map + boundaries**: module layout, database, config, auth, and the frontend stack inline below. The deepest subsystems (rule engines, agent memory, the grader, agent messages) delegate their *mechanism* to a per-subsystem **topic wiki** under `.regin/topics/wiki/` — git-tracked, human-ratified through topic review, and browsable in the app's **Topics** view. Those sections keep the entry points and contracts here and link the full walk-through there, so one fact has one home.

## How It Works

```
              Workbench                      Runs                    Observability
   feature row ─▶ spec ─▶ slices ─▶ tasks ─▶ armed run ─────────▶  session trace
        ▲          (features.body)   (DAG)    Claude: Agent SDK      (spans, turns,
        │                                     Kimi, CodeBuddy: ACP    tokens, grades)
        │                                        │  ▲                      │
   defects ◀── done-claim ◀──────────────────────┘  │ steer / stop         │
   (rounds-to-done)                    /live, agent bridge, inbox ◀────────┘
                                       (regin MCP: send_to_user + pipeline tools)
                                                    │   mods (regin-plugin) ─▶ trace: lineage,
                                                    │   permission verdicts, rate limits, run phase
                  Guidance (underneath every run)   ▼
   patterns & skills ─▶ provider skills dir     hook_manager ◀─ rule engines (Grit, Radon, bundles)
   agent memory, topic wikis ─▶ recalled into prompts on demand

   All four layers share one Flask API + SQLite store, rendered by the Vue 3 SPA (frontend/).
```

regin is a workbench for building software with AI coding agents. Its four
layers follow the loop Spec → Run → Watch → Count:

- **Workbench** — a feature row holds the spec; slices become tasks in a
  dependency DAG; a done-claim that is walked back counts a round, and defects
  are declared against the feature. See
  [Feature pipeline](#feature-pipeline-features-defects-slices).
- **Runs** — a task is armed with a provider and launched: Claude Code through the
  [Agent SDK tier](#agent-sdk-tier-regin-launched-sessions), Kimi Code and
  CodeBuddy Code over ACP, any of them in a tmux pane
  ([Provider launch capabilities](#provider-launch-capabilities-task-runs-on-a-non-claude-agent)).
  A new agent is a provider adapter under `lib/providers/`, not a change to the pipeline.
  Live sessions are steered through the [Agent Bridge](#agent-bridge-humansystem--live-agent)
  (the `regin-bridge` mod's channel, else the session's tmux pane) and report
  back through [Agent Messages](#agent-messages-send_to_user-inbox) on the one
  `regin` MCP server that also carries the feature / task / defect tools.
- **Observability** — hook events and SDK messages project onto one span shape
  and become the session trace, turn/token rollups and post-hoc grades. regin's
  **mods** — Claude Code plugins in `regin-plugin/`, wired by `regin hooks
  install` — add what no hook carries: subagent lineage, permission verdicts,
  rate limits, the run's phase. See
  [Turn & Token Tracing](#turn--token-tracing),
  [Skill Invocation Tracing](#skill-invocation-tracing) and
  [Session Grader](#session-grader-post-hoc-rubric-grades).
- **Guidance** — [patterns](#patterns-procedure-guides) deploy into the active
  provider's skills directory, [rule engines](#rule-engines) run in
  `PostToolUse` hooks, and [agent memory](#agent-memory-cross-session-experience)
  and topic wikis are recalled into context when they match the task.

## Module Layout

### Framework layer

| Module | Purpose |
|--------|---------|
| `lib/settings.py` | Typed `Settings(BaseSettings)` via pydantic-settings — env > `settings.local.json` > `settings.json` > defaults; `reload_settings()` refreshes the singleton in place. Also hosts the settings.json CRUD and the config-file path constants |
| `lib/orm/engine.py` | SQLAlchemy `Engine` + `SessionLocal` / `AuthSessionLocal` factories; also the raw-sqlite helpers (`get_connection`, `init_db`, `db_exists`, `load_schema_sql`) + canonical `DB_PATH` for the paginated trace reads |
| `lib/orm/base.py` | Shared SQLModel base (`Base` + `metadata`) — the single MetaData Alembic targets |
| `lib/orm/models/` | Typed tables grouped by domain: `users.py` (accounts, audit log), `sync.py` (repos, branches), `patterns.py` (pattern docs, tags, deployments), `rules.py` (rule triggers, experiments), `trace.py` (session spans/sessions, turn usage, skill reads, plan sessions, prompt images), `proposals.py` (topic proposal runs/revisions, graph snapshots, feedback), `prompts.py`, `payload_schema_drift.py`, `agent_messages.py` (inbox messages), `grades.py` (session grades) |
| `lib/logging_setup.py` | `configure_logging()` + `get_logger()` using structlog |
| `lib/providers/` | Provider adapters (`claude`, `codex`, `generic`, `kimi`) for skills/hooks/session path conventions and capability gating |
| `alembic/` | Schema migrations; env wires DB URL + MetaData from `lib.orm` |

### Hooks

Two modules handle hook ingestion/tracing. They are complementary:

| Module | Responsibility |
|--------|----------------|
| `hook_manager/` | **Dispatcher.** Single entry `python -m hook_manager <EventName>` reads stdin, runs every registered handler for that event, merges their `HookResponse`s, writes the final JSON to stdout. Used by the new `settings.json` `command` field. The team registry (`registry.py`, or `describe_handlers()` at runtime) is the live list of which events have wired handlers; provider-kind hooks like the worktree/elicitation events are intentionally left unwired (see `hook_manager/README.md`). Owns `core.py` (Handler, matchers), `registry.py` (team-wide handlers), `custom_registry.py` (per-user opt-in), `runner.py` (stdin→stdout pipeline), `merge.py` (precedence rules). |
| `lib/hooks_wiring.py` | **Installer.** Builds the exact command each event is wired to, decides whether a command on disk is ours (scoped to this checkout's interpreter path), writes/removes it in either settings.json or Kimi's TOML, and reports drift — `wiring_status()` returns `stale_events` / `missing_events` / `timeout_drift_events` per provider, plus `foreign_events` for entries belonging to a *different* regin checkout (a moved repo, or a genuine second one). Those are never rewritten implicitly: `adopt` is its own verb, because install would otherwise add a second entry beside the old one and both would fire. The Settings *Hook Installers* panel, `regin hooks`, and the `regin doctor` wiring group are all thin callers, so no surface can write a command another one wouldn't recognise. |
| `lib/hook_plugin.py` | **Tracing/ingest helper.** A library used by standalone hook scripts under `scripts/` that want to POST spans to the regin web server (`/api/session-spans`, `/api/skill-reads`, `/api/rule-triggers`). Provides `HookContext`, retry loop with jitter, error-log rotation. Not invoked by `hook_manager` — scripts call it directly when they need to emit trace events. |

### Domain layer

| Module | Purpose |
|--------|---------|
| `lib/patterns/pattern_importer.py` | Import a versioned skill bundle (from regin-skillhub) as a local pattern |
| `lib/patterns/pattern_promoter.py` | Promote a local pattern to a versioned skill bundle (publishes to regin-skillhub) |
| `lib/patterns/pattern_router.py` | Pattern-to-procedure matching helpers used by rule engines and the web UI |
| `lib/tags/tag_manager.py` | Auto-tagging from layers, annotations, repo names |
| `lib/sync/git_ops.py` | Git subprocess wrapper used by `repo_discovery` |
| `lib/sync/repo_discovery.py` | Manage `settings.repo_paths`: registration, default-branch detection |
| `lib/db_rebuild.py` | Re-derive the file-backed cache tables (patterns, tags, repos); every other table is untouched |
| `lib/auth.py` | JWT authentication, password hashing, role decorators (uses SQLModel) |
| `lib/audit.py` | Audit trail for web dashboard actions (uses SQLModel) |
| `lib/skills/skill_sync.py` | Push/pull skills via the active provider global skills dir (Claude default: `~/.claude/skills/`) |
| `lib/skills/skill_deployer.py` | Deploy patterns as provider skills (Claude fully supported; other providers are capability-gated stubs) |
| `lib/languages/` | Source-language registry (`Language` dataclass + per-language files under `java.py`). Each entry declares `id`, `file_extensions`, a `parse_class_metadata` parser, and an open-ended `framework_hooks` mapping. New languages plug in here. |
| `lib/rule_engines/` | `RuleEngine` Protocol + built-in adapters (`grit.py`, `bundle.py`, `radon_engine.py`). Declared in `settings.rule_engines`. |
| `lib/rules/grit_rule_index.py` | Grit-specific facade: parses `.grit` files via the engine and generates `rules.json` and `RULES.md`. |
| `lib/tokens/` | `model_windows.py` (model → context-window lookup; `window_for` / `infer_window` resolve variants like `claude-opus-4-7[1m]`), `token_estimator.py` (tiktoken-based text + image token estimates used by trace ingest), `pricing.py` (per-model cost table). |
| `lib/trace/transcript_usage.py` | Parses transcript JSONL (Claude default: `~/.claude/projects/*/<session>.jsonl`) into `TurnUsage` / `TranscriptUsage`. Used by the turn-trace hook and `regin trace backfill-tokens`. |
| `lib/trace/trace_service/` | Package — `ingest.py` writes session + span rows; `queries.py` powers `/api/sessions` and `/api/session-spans`. Import path stays `from lib.trace.trace_service import …`. |
| `web/app.py` | Flask JSON API backend; registers all `web/blueprints/*` |
| `frontend/src/` | Vue 3 SPA (views, components, composables, router) |
| `scripts/setup.sh` | New machine setup script |

## Database

Two databases serve different purposes, controlled by the `mode` setting:

### Auth/audit database

- **`standalone` mode** (default): Uses local SQLite (`db/regin.db`). No remote database needed.
- **`shared` mode**: Uses MySQL. All team members connect to the same instance.

| Table | Purpose |
|-------|---------|
| `users` | Accounts, password hashes, roles (admin/editor/viewer) |
| `audit_log` | Who did what in the web dashboard |

In `shared` mode, configure MySQL via `database_url` in `config/settings.local.json` or `REGIN_DATABASE_URL` env var.
Initialize tables: `regin users init-db`

### SQLite (local — per-machine)

At `db/regin.db`. Most tables are regin's own records (sessions, features, tasks, users) and exist nowhere else. `regin rebuild` re-derives only the file-backed cache tables — `pattern_docs`, `tags`, `doc_tags`, the pattern FTS / vector tables, and `repos` / `branches` (reconciled in place, so their ids survive).

| Table | Source / Purpose |
|-------|-----------------|
| `repos`, `branches` | Repos explicitly registered via `regin add-repo` or the `/repos` web UI; one `branches` row per tracked branch |
| `pattern_docs` | Parsed from `$PATTERNS_DIR/*/SKILL.md` (default `~/.local/share/regin/patterns/`) |
| `tags`, `doc_tags` | Seeded from `$TAGS_CONFIG_PATH` (default `~/.local/share/regin/config/tags.yaml`) |
| `experiments` | Ablation experiments (local) |
| `rule_triggers` | Rule-engine check log (local) |

### Trace tables (session analytics)

Populated live by the `hook_manager` handlers and surfaced under the **Trace** menu in the UI.

| Table | Purpose |
|-------|---------|
| `session_spans` | OpenTelemetry-style span log (`session.start`, `turn`, `prompt`, `tool.*`, plan-mode spans, etc.) |
| `turn_usage` | Per-API-call token usage, keyed `(trace_id, turn_uuid)`; see [`docs/trace/TURN_USAGE.md`](docs/trace/TURN_USAGE.md) |
| `sessions` | Per-session aggregates: title, counters, model, token totals (`input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_creation_tokens`, `peak_context_tokens`, `context_window_tokens`) rolled up from `turn_usage` |
| `skill_reads` | Skill-invocation events (`source` = `launch` / `invoke` / `read`); see *Skill Invocation Tracing* below |
| `plan_sessions` | Durable session→plan mapping; populated on attributable plan touches (see *Plan Mode Session Tracing* below) |
| `agent_messages` | Canonical store for `send_to_user` agent→human messages (typed, supersedable, read/ack state); see *Agent Messages (send_to_user inbox)* below |

Token counters on `sessions` are part of the baseline schema (`db/schema.sql`, anchored by `alembic/versions/0001_baseline.py`).

#### Engineering-time analytics (`regin stats`)

`lib/trace/session_stats.py` reads the span log to answer "where does build time go", at three nested scopes: **wall** (first→last event), **attended** (inter-event gaps ≤5 min — someone at the keyboard), and **agent-active** (gaps ≤60 s, the same rule that persists `sessions.active_work_ms`).

Attended time splits into **human** and **agent+harness**, and that split is *event-derived, not duration-derived*. `attended − active` is not human time: 43 h of >60 s gaps across the corpus end at `assistant.thinking` and 17 h at a long `tool.Bash`, none of which is a person. A gap is human only when the event ending it is the user acting — a `prompt` span (excluding `prompt-sa-` subagent launches and any span carrying `attributes.agent_id`), or the gap following a `permission.request` / `tool.AskUserQuestion` the agent was blocked on. Corpus-wide that is 12% human, not the 36% a duration cutoff implies.

Tool and turn spans are point-in-time (PostToolUse fires after the tool returns), so each gap is attributed to the span that **ends** it. Sessions overlap, so per-session attended time is summed *and* deduped against a merged timeline; their ratio is how many agents ran in parallel.

Surfaced by `regin stats time | sessions | daily | by <dim>`, each with `--since/--until/--project` and `--format table|json|csv --out` for offline analysis.

`regin stats session <id>` answers the narrower question — *why was this one slow?* — with named, costed findings rather than a composition breakdown: rework loops, redundant re-reads, failure streaks, approval blocks, ramp-up. An edit's cost is the engaged time since the **previous** edit (the reading and testing that produced it), so first-touch and corrective work partition the session's edit-production time and are directly comparable. A failure streak ends when a successful edit lands, not after an elapsed interval — identifier-driven, not clock-driven. The lenses overlap by design and must never be rendered as a partition.

### Agent memory database

A third database, at `db/regin_memory.db` (override via `settings.agent_memory.db_path`). It is **self-initializing** — the memory engine creates its own schema on first use, so its tables are deliberately absent from `db/schema.sql` and Alembic, and accumulated experience survives `regin init` / `rebuild`. See *Agent Memory (cross-session experience)* below.

## Authentication

- **User storage**: lives in the auth/audit database selected by `mode` — local SQLite in `standalone`, shared MySQL in `shared`. See the **Database** section above.
- **JWT tokens** (HS256, 1-week expiry) signed with `config/jwt_secret.txt` (gitignored, auto-generated per machine)
- **Password hashing**: PBKDF2-HMAC-SHA256 with random salt
- **Three roles**: admin (full access), editor (mutate patterns/skills/rules/settings), viewer (read-only)
- **Decorators**: `@require_auth` (any logged-in user), `@require_editor` (editor or admin), `@require_role('admin')` (admin only)
- GET endpoints are open (no auth required for reading)
- POST endpoints require `@require_editor` or `@require_role('admin')`

## Config System

Two-layer merge: `config/settings.json` (shared, git-tracked) + `config/settings.local.json` (local, gitignored). Local overrides shared.

| Setting | Scope | Default |
|---------|-------|---------|
| `repo_paths` | local | `[]` (managed by `/repos` page and `regin add-repo` / `regin remove-repo`; each entry is an absolute git working tree path) |
| `active_provider` | local | `claude` |
| `providers` | local | `{}` (optional per-provider path overrides) |
| `experimental_providers` | local | `false` — when true, surfaces `generic` in the settings UI and `/api/providers` |
| `skills_dir` | local | `~/.claude/skills` (legacy Claude fallback) |
| `web_port` | shared | 8321 |
| `mode` | local | `standalone` (also: `shared`) |
| `database_url` | local | `None` (required when `mode: shared`) |
| `skillhub_url` | local | `http://127.0.0.1:8322` (regin-skillhub server) |
| `rule_engines` | shared | `[]` — populate to enable lint chrome (see below) |
| `language_extensions` | shared | `{}` — map a language id → file extensions so an engine can target a language `lib/languages/` doesn't ship (see Rule engines → Language routing) |
| `patterns_dir`, `grit_dir`, `tags_path`, `auto_tag_rules_path` | local | user-data paths under `$REGIN_DATA_DIR` (default `~/.local/share/regin/`) |
| `capture_assistant_response`, `assistant_response_max_bytes` | shared | `true`, `50_000` — controls capture of assistant text in trace ingest |
| `experimental_conceal` | shared | `false` — gates the pattern-conceal experiments surface |
| `topic_proposal_external_agents` | local | `{}` — named external agents for topic proposal runs (see [docs/topics/proposals.md](docs/topics/proposals.md)) |

The authoritative schema is `Settings(BaseSettings)` in `lib/settings.py`.

Provider capability metadata is exposed via `GET /api/providers` and
included in `regin doctor`.

## Patterns (procedure guides)

A **pattern** is a `SKILL.md` markdown file under `$PATTERNS_DIR`
(default `~/.local/share/regin/patterns/<slug>/SKILL.md`) describing one
recurring implementation shape — a controller, a repository, a
migration test, whatever convention you want the agent to follow.

A fresh install ships no patterns. Add them through one of:

- **Web UI** — `/patterns/new` creates a blank `SKILL.md` with the slug,
  title, and `manual: true` frontmatter, plus stub *Disciplines* and
  *Anti-Patterns* sections. Edit the body in your editor of choice.
- **Import** — `lib/patterns/pattern_importer.py` accepts a versioned
  skill bundle (typically downloaded from a regin-skillhub server) and
  unpacks it into `$PATTERNS_DIR`.

Once a pattern exists, regin tracks it in `pattern_docs`, auto-tags it
via `lib/tags/tag_manager.py`, and deploys it as a Claude skill via
`lib/skills/skill_deployer.py`. Invocations are observed via the `Skill`
tool / slash-command hooks (see *Skill Invocation Tracing* below), so the
trace layer can show which patterns the agent actually consulted.

### Frontmatter conventions

```yaml
---
title: "Human-readable title"   # live — PatternDoc.title column
procedure: <slug>               # live — the pattern slug
manual: true                    # marker, written but not read back
source_repos: [imported]        # bundle-export metadata only
imported_at: "<ISO timestamp>"  # informational stamp, never read
---
```

Only `title` and `procedure` feed regin's data model: `title` is a
`PatternDoc` column and `procedure` carries the slug. The rest are
written on create/import but not consumed by regin core:

- `manual: true` marks a pattern as user-authored (vs auto-generated,
  which regin no longer does), but nothing reads it back to gate
  deployment.
- `source_repos` and `imported_at` are vestigial. The old `source_repos`
  DB column no longer exists, so `source_repos` now only
  round-trips through skill-bundle export — the promoter copies it into
  the bundle manifest. `imported_at` is a human-readable stamp the
  importer writes and no code consumes.

The body is free-form markdown; the deployer rewrites only the frontmatter
(to `name` + `description`) and keeps the body inline in the deployed `SKILL.md`.

## Rule engines

A `RuleEngine` (`lib/rule_engines/base.py`) is the seam by which regin plugs in lint/rewrite tooling. Built-in adapters are `GritEngine` (`grit.py`), `BundleEngine` (`bundle.py`), and `RadonEngine` (`radon_engine.py`); new adapters slot in next to them without touching the sync engine, blueprint, or hook handler. Configure engines via `settings.rule_engines` — an empty list + an empty `grit_dir` means no engines, no `grit-rules` auto skill, and no PostToolUse enforcement.

On every edit the PostToolUse handler (`hook_manager/handlers/rule_check.py`) routes the file to the engines whose `language_ids` claim its extension; the extensions for a language id resolve from the first non-empty source among a repo-local `<repo>/.regin/config.json` overlay, the global `settings.language_extensions`, the `lib/languages/` registry, then a handler fallback — so an existing engine can be pointed at a new language **without code** (the repo overlay extends `language_extensions` only, never `rule_engines`, which would be an untrusted code-execution surface). Install the hook from the web UI Settings page; run rules manually with `scripts/check_grit.sh <repo-path> [<rule-id>]`.

Deep dive — the adapter Protocol, the three-source registry precedence, the Grit/Bundle/Radon adapters, `@rule triggers=` matching, the in-tree `example/rule/` bundles, and the add-an-engine / add-a-language playbook: **[`.regin/topics/wiki/rule-engine-design.md`](.regin/topics/wiki/rule-engine-design.md)**.

### Repo-shipped bundles

A repo can carry its own rule pack at `<repo>/.regin/rules/<id>/` (same `rule-bundle/v1` manifest as a central bundle), so conventions travel with the code they govern instead of living in one user's `patterns_dir`. Discovery covers every **registered** repo and yields an engine id namespaced `<repo-name>:<bundle-id>`; `settings.repo_bundle_autoload` turns the whole mechanism off.

Two properties make this safe and useful where a plain `rule_engines` overlay would not be:

- **Trust gate** (`lib/rule_engines/bundle_trust.py`). A bundle names a runner script, so discovery alone never executes anything — regin parses and lists the rules, and runs them only after `regin rules trust <repo>` (or the Trust button on the repo page). Approval is keyed to a fingerprint of the bundle's *code* (runner + `checkers/`), not its rule data: editing a threshold in `rules/*.json` keeps trust, while a `git pull` that changes a checker drops the bundle back to discovered-only until re-approved.
- **Repo scope**. A repo engine only sees files inside its own repo (`_engine_covers_file`), its rules are anchored at the repo root so `server/**/*.ts`-style triggers mean what they say, and they bypass `pattern_scope` — a repo's `guide` names its own doc, not a centrally deployed pattern. `_root_for_engine` likewise hands it its own repo as `repo_root`, so a checker that shells out to the project's toolchain runs in the right place.

`GET /api/repos/<name>/bundles` lists them with trust state; POST/DELETE on `…/bundles/<id>/trust` toggles it.

## Frontend Stack

- **Vue 3** (Composition API, `<script setup>`) + **Vue Router**
- **Vite** (dev server + production build)
- **Tailwind CSS v4** (via PostCSS)
- **marked** (client-side markdown rendering)
- Views, shared components, and composables under `frontend/src/`
  (`useFlash` / `useConfirm` are the most-used composables)
- Playwright E2E suite in `frontend/tests/*.spec.js`

### Development

```bash
.venv/bin/python cli/regin.py serve      # Flask API on :8321
cd frontend && npx vite                         # Vite dev server on :5173 (HMR, proxies /api to :8321)

# E2E tests (requires both servers running)
cd frontend && ./node_modules/.bin/playwright test
```

## Skill Invocation Tracing

regin records which skills a session actually used, in the `skill_reads` table,
via three disjoint signals — each a separate hook posting to `POST /api/skill-reads`:

| `source` | Hook | Fires when |
|---|---|---|
| `launch` | `hook_manager.handlers.skill_launch` — `PostToolUse` on the `Skill` tool | the assistant invokes a skill via the native `Skill` tool |
| `invoke` | `hook_manager.handlers.skill_invoke` — `UserPromptExpansion` | the user types a `/slash` command |
| `read` | `hook_manager.handlers.skill_read` — `PostToolUse` on `Read` of `<provider>/skills/*/content.md` | a legacy `content.md` is read (see below) |

`launch` + `invoke` cover every modern invocation, because the native `Skill`
tool loads the skill body on invocation and that call is observable via
`PostToolUse`.

### Single-file SKILL.md

Deployed skills are a **single self-contained `SKILL.md`**: the regin frontmatter
is rewritten to the provider format (`name` + `description`) and the full guide
body is kept inline. `deploy_pattern_as_skill` and `deploy_rules_index_skill`
(`lib/skills/skill_deployer.py`) both produce this shape.

> **History — why no more shim.** Earlier, every skill was split into a thin
> `SKILL.md` shim plus a companion `content.md`, on the assumption that providers
> inject the whole `SKILL.md` into the prompt with no way to observe consultation;
> forcing a `Read content.md` made it an observable tool call. Two things retired
> that: (1) the native `Skill` tool now loads the body on invocation and fires an
> observable `PostToolUse` (captured by `skill_launch`), and (2) measurement showed
> the shim's "read `content.md` first" pointer was skipped ~50% of the time, so the
> real guidance never reached the model. The single-file form fixes that disclosure
> gap while keeping invocation observable.

### content.md back-compat

regin no longer writes `content.md`, but the **read path is retained**: the
`skill_read` hook, the provider `skill_id_from_read_path` helpers, and the
importer/promoter bundle format still recognise a `content.md` when present, so
already-deployed skills and externally-authored bundles keep working until
redeployed. Drift detection (`_deployed_body` in `lib/skills/skill_sync.py`) reads
`content.md` if present and falls back to the `SKILL.md` body otherwise.

### Dashboard

The **Trace** menu in the Vue SPA has a **Skill Reads** tab (`/trace/skill-reads`) showing:
- Per-session stats (reads, distinct skills, linked plan if any)
- Per-skill summary (total reads, last seen)
- Recent read events with links to skills

## Turn & Token Tracing

> Deep-dive docs live in [`docs/trace/`](docs/trace/): see
> [`SPAN_DESIGN.md`](docs/trace/SPAN_DESIGN.md) for the span data
> model, projection pipeline, invariants, and a debugging cookbook,
> and [`TURN_USAGE.md`](docs/trace/TURN_USAGE.md) for per-API-call
> token accounting.

Each `UserPromptSubmit` / `Stop` / `SessionEnd` hook fires
`hook_manager.handlers.turn_trace`, which re-reads the session's
transcript JSONL from the active provider transcript directory (Claude
default: `~/.claude/projects/*/<trace_id>.jsonl`) via
`lib/trace/transcript_usage.py`. It emits a `turn` span (carrying the
latest assistant entry's model, e.g. `claude-opus-4-7[1m]`) and POSTs
one row per assistant API call into the dedicated `turn_usage` table,
keyed `(trace_id, turn_uuid)` for idempotent re-emits.
`lib/trace/trace_service/` rolls those rows up into the `sessions` row
as `peak_context_tokens` / `context_window_tokens`; the window is
resolved by `lib/tokens/model_windows.py::infer_window(model,
peak_tokens)`, which understands variant suffixes like `[1m]`. The full
data model, idempotency rules, and attribution math live in
[`TURN_USAGE.md`](docs/trace/TURN_USAGE.md) and
[`USAGE_ATTRIBUTION.md`](docs/trace/USAGE_ATTRIBUTION.md).

### Dashboard

- **Sessions** list (`/trace/sessions`) shows context usage as
  `peak / window` with a progress bar.
- **Session trace** detail (`/trace/sessions/<trace_id>`) plots per-turn
  context usage plus model/tool metadata.

## Plan Mode Session Tracing

`hook_manager.handlers.plan_trace` runs on `PostToolUse` and tracks
session→plan associations via two attributable paths.

### How It Works

**1. Attributable — `ExitPlanMode` with plan text (Codex-style payload)**

When `ExitPlanMode` carries plan content in its payload, the handler
writes the plan to `<provider plans dir>/` under a deterministic filename
that embeds the session prefix (e.g. `claude-plan-<prefix>-<timestamp>.md`),
emits a `plan.write` span tagged with `plan_filename`, and records the
session→plan mapping in the `plan_sessions` table via a POST to
`/api/plan-sessions`.

**2. Attributable — direct plan-file edits (`Write` / `Edit` / `MultiEdit`)**

When the agent writes or edits a file whose path lives inside `<provider
plans dir>/`, the handler detects it, emits a `plan.write` (on `Write`)
or `plan.update` (on `Edit`/`MultiEdit`) span, and records the
session→plan mapping in `plan_sessions` the same way.

### Dashboard Correlation

- **Session trace** shows `plan.exit` boundary markers, tagged with the plan filename only on the attributable `ExitPlanMode`-with-text path (otherwise a bare marker).
- **Sessions list** joins `plan_sessions` to surface the associated plan name alongside each session; the `plan_sessions` table is the read-optimised cache populated on attributable plan touches.

## Agent Messages (send_to_user inbox)

`send_to_user` is the agent→human MCP channel — a mid-task progress update, partial result, or blocker that needs eyes; distinct from `lib/trace/` (which records what the agent *did*). It is served by the `regin` MCP server (`lib/regin_mcp/server.py`), which also carries the feature / task / defect pipeline tools so any MCP-speaking agent (Claude Code plugin, CodeBuddy, WorkBuddy via `regin mcp register`) manages the pipeline through one server. Because a stdio MCP server is *session-blind*, the tool (defined in `lib/agent_messages/mcp_server.py`) only declares the typed schema; the PostToolUse hook (`post_tool_trace._record_agent_message`) — which knows the session/agent/span — writes the durable row via `lib/agent_messages/store.py`, the **sole writer** (insert, **supersede-by-`key`** so one advancing card replaces itself, inbox, unread count, read/ack/dismiss) and pins the span up front for deep-linking.

The `agent_messages` store is **canonical and mutable** — not reconstructed from `session_spans`, so a dropped span can't make a message vanish, and read/ack timestamps change after insert (deliberately unlike the append-only span convention; DDL in `db/schema.sql`). High-severity messages fan out to pluggable **push channels** (`lib/agent_messages/push/`: `webhook.py`, `telegram.py`, `lark.py` behind the `PushChannel` contract) via `registry.maybe_dispatch`. A `type=lesson` message is additionally teed into [Agent Memory](#agent-memory-cross-session-experience) — the explicit cross-session-experience capture endpoint. The cross-session **Inbox** (`InboxView.vue`, live unread badge via `useInboxUnread.js`) and the per-session **Messages** tab render the same rows.

Deep dive — the declared notification **event bus** (`events.py`: permission/plan/drift/grade/suppression events published through one `emit` to the same writer with a deep-link URL), the opt-in interaction-event pushes, and the push severity gating: **[`.regin/topics/wiki/agent-messages-inbox.md`](.regin/topics/wiki/agent-messages-inbox.md)**.

## Agent Bridge (human/system → live agent)

The inverse channel of Agent Messages above: instead of the agent pushing to a human, an external sender (a phone, `curl`, another agent) pushes a message *into* a live `claude` session as if typed at its prompt. See `docs/agent-bridge-design.md` for the full design and `.regin/topics/wiki/live-session-mobile-card.md` for how the `/live` card consumes it.

**Transport is guarded tmux keystroke injection**, not a hook — hooks are session-blind while the agent idles at its prompt, exactly when delivery matters most. `lib/agent_bridge/delivery.py` types into the session's registered tmux pane (`send-keys -l --`) behind several fail-closed guards: pane-identity re-verification (server pid + pane pid must match the SessionStart-registered triple), a target-process allowlist (refuses a pane that fell back to a shell, closing the injection→shell-execution escalation), copy-mode cancel, control-byte/newline sanitization, and a capture-pane ack before Enter.

**The allowlist is applied twice — at registration and at delivery.** `hook_manager/handlers/bridge_registry.py` reads `#{pane_current_command}` in the same tmux call that fetches the identity triple and writes **no row at all** for a pane whose foreground process is neither in `settings.agent_bridge.allowed_pane_commands` nor in a provider's declared `pane_commands` (`launch_capabilities()`; kimi, a node script, declares `node`) — the setting adds commands, it cannot remove a declared one; the refusal is logged (`bridge_pane_register_refused`, naming the observed command) and deliberately not cached, so a transient mismatch heals on the next turn event. This is what stops a process regin *itself* spawned from claiming the server's own pane: such a child inherits `TMUX_PANE`, and its SessionStart hook would otherwise register the pane `regin serve` runs in, handing `/live` a steer composer that types into the operator's terminal. (`lib/agent_bridge/env.py`'s `child_env` closes the same hole from the other side, forcing `REGIN_BRIDGE=0` for every regin-launched child.) Registration-time refusal costs a session with an allowlisted-but-wrapped `claude` — one behind `caffeinate`/`script`, which reports the wrapper as its foreground command — its composer entirely, where before it got one that failed on send; widening `allowed_pane_commands` is the escape hatch.

**Storage:** `bridge_panes` (the session → pane registry, written by a SessionStart hook when the pane passes the allowlist) and `bridge_messages` (append-only inbox: sender, body, delivery outcome), both in `db/schema.sql`; `lib/agent_bridge/store.py` is the sole writer, mirroring `lib/agent_messages/store.py`.

**Sessions that own no pane can be taken over** (`lib/agent_bridge/attach.py`). Claude Code's *background* conversations run under its own daemon on a private PTY, so no `TMUX_PANE` reaches their hooks and the registry records nothing — leaving them indistinguishable from a session that exited, which is how the trace view came to offer Resume on a running conversation. `claude attach <handle>` is the way in: it is a PTY **client**, so the conversation keeps its pid inside the daemon's tree, survives the attaching terminal dying, and can be attached again — running it inside a pane regin creates therefore puts the session on a pane without moving or restarting it, and every existing bridge verb then works unchanged. Two consequences shape the module: the hook *cannot* register the pane (the session's own process still has no tmux in its environment), so this is the only writer of `bridge_panes` besides the hook; and releasing the pane kills the `attach` client, never the session, which is what makes the whole thing reversible. The pane lives on regin's **own** tmux server (`settings.agent_bridge.attach_socket`, default `regin-bridge`), never the operator's — it has to work when they run no tmux at all, must not appear in their window list, and their `kill-server` must not take regin's panes with it. Taking over is on demand (`POST /api/sessions/<id>/attach`, `DELETE` to release), never on sight: attaching every background session on the machine would hold a client and a pane open for each of them forever.

**Which sessions are actually running is asked of the CLI, not inferred** (`AgentProvider.live_sessions`, implemented for Claude as `claude agents --json`). The pane registry answers a narrower question than callers had been reading it for — which session owns a pane — and only a minority of sessions have a row at all. `None` from the probe means *the CLI could not be asked*, never *nothing is running*: regin ingests traces from installs whose CLI it cannot run, so a failed probe must leave the verdict exactly where the registry left it. Membership in the listing is the whole answer; the per-row `status`/`state` is not liveness (a parked conversation reports `idle`/`done` and is still held, and some rows carry neither field).

**HTTP surface** (`web/blueprints/bridge.py`) is two credential tiers: `POST /api/bridge/messages` + `GET /api/bridge/{sessions,messages}` are bearer-token-guarded (`settings.agent_bridge.token`, a credential separate from the web-UI JWT) for headless/external callers; the session-scoped `/api/sessions/<id>/bridge-{send,key,answer,commands,screen}` routes instead ride the app's JWT gate plus `require_editor`, backing the `/live` card's composer, Q&A answer flow, slash autocomplete, and terminal peek — the bridge token itself never reaches the browser.

Gated off by default (`settings.agent_bridge.enabled = False`); per-session delivery additionally requires the pane's registration to opt in.

## Agent SDK tier (regin-launched sessions)

regin's second capture tier. Everything else observes a session the *user* started; this one regin starts itself, through the Python Claude Agent SDK, and keeps a typed channel to it (`lib/agent_sdk/`).

**Why it exists:** answering an `AskUserQuestion` over the Agent Bridge means driving the question widget with keystrokes and confirming submission by matching on-screen text — a contract with a specific CLI build, not an API. When regin owns the process, the SDK's `can_use_tool` callback parks the tool call and the answer is returned as `updated_input`, so the CLI runs the tool with the operator's choices filled in. The resulting transcript is indistinguishable from one answered in the terminal: the recorded `tool_use.input` still holds only `questions`, and `toolUseResult.answers` matches byte-for-byte.

**Answer shape** (`lib/agent_sdk/answers.py`) is dictated by Claude Code, not chosen: `answers` keys are the **full question text**, not the short `header` the `/live` sheet keys its payload by, and a multi-select value is one comma-joined string.

**Capture goes through the neutral event union** (`lib/agent_events/`): both producers — the hook path and this one — project their events onto the same span shape via `to_span`, so the trace UI never learns there are two sources. The union fixes a row's identity (name, span id, status, the ids the serve-time merge joins on); tool-specific presentation attrs stay a producer concern. An SDK message's blocks each become an event in emission order — `ThinkingBlock` → `assistant.thinking`, `TextBlock` → `assistant_response`, `ToolUseBlock` → `tool.<name>` — so a session records what the agent *said* as well as what it did, under the same span names and the same `capture_assistant_response` / `assistant_response_max_bytes` policy as the hook tier.

**Token spend is the one event with no span.** `to_span` returns `None` for `TurnCompleted`; the runner routes it to `turn_usage` instead (`lib/agent_events/usage.py`), which is what the session aggregates, cost, and the `/live` context meter read. `turn_uuid` is the ingest's PK with `trace_id`: a hook-observed session keys it off the transcript entry's uuid, and an SDK session — which has no transcript at capture time — off the turn's ordinal within the run. The same value is stamped on the turn's `assistant_response` / `assistant.thinking` spans, so a row can be joined back to its spend. The SDK's `cache_*_input_tokens` are renamed to regin's `cache_*_tokens` in `from_sdk`, never downstream.

**Billing totals and context come from different messages, and must.** `ResultMessage.usage` is per-turn (verified against a live CLI — turn N does not carry turn N−1's spend) and is the only trustworthy source of `output_tokens`: the per-message `AssistantMessage.usage` reports streaming partials, measured at 3 and 1 for a turn that really spent 288. But those turn totals **sum `cache_creation` across every API call the turn made**, so deriving context from them describes the turn's traffic rather than any prompt actually sent — measured at 64,614 for a tool-loop turn whose real prompt was 32,467. So `context_used_tokens` comes from the *last* `AssistantMessage.usage` (relayed as a `UsageUpdated` event, which also carries no span), and the totals come from the `ResultMessage`. The `UsageUpdated` is emitted even for a message whose blocks render nothing — a server-tool-only call still moved the context, and skipping it would leave a stale earlier call standing in as the turn's size. Subagent messages (`parent_tool_use_id` set) are excluded from both the context figure and the model used for pricing, mirroring `ingest._handle_transcript_model`. `TurnFailed` carries usage too: an interrupted turn spent its tokens, and interrupting is the likeliest way for a turn to end, so dropping that row would bias cost and the context meter downward on exactly the path the control plane exercises most.

**A run is a session, not a one-shot.** `start()` connects once, then a pump coroutine drains an `asyncio.Queue` of prompts one turn at a time — the Python counterpart of paseo's `createAsyncMessageInput`, and what lets a follow-up arrive from a Flask thread mid-run (the sender hops onto the runner's loop and pushes). The run ends when it is stopped or when `idle_timeout_sec` elapses with nothing queued; an unbounded idle session would hold a child process and a `max_concurrent_runs` slot for the life of the server. `session.start`/`session.end` bracket it.

**Stopping has to reach inside a turn.** Closing the queue only lands *between* turns, and the SDK ends a response stream on the CLI's result message — without one it iterates indefinitely. A stop that only closed the queue would therefore return "stopping" for a session that keeps running until the server restarts. `request_stop` interrupts the turn in flight as well, and `stop_grace_sec` abandons it if the CLI doesn't honour the interrupt; queued prompts are dropped, because someone who pressed Stop did not mean "run three more first". The terminal `agent_runs` row is written in a `finally` — a `running` row nothing backs is the one state that outlives the process and misleads every later reader.

**Cancelling a turn is not stopping the session, and needs its own latch.** `runner.interrupt()` ends the turn in flight and leaves everything else standing — the child, the channel, and the queue, because the operator's objection was to *this* turn and not to the three messages behind it. It raises `_interrupting` before the control message goes out, and `_drain_turn` races the turn against both that latch and `_stopping`: a CLI that honours an interrupt *silently* sends no `ResultMessage`, so without a latch of its own the pump would wait on `await done` forever and leave a session alive on paper that never runs another turn. The two arms differ only in what they leave behind — `_stopping` ends the pump, `_interrupting` returns to it. The latch is cleared at the *top* of each turn rather than the bottom: an interrupt asked for while nothing was running has nothing to cancel, and a latch left raised would abandon the next turn before it had said anything.

**A queued prompt can be corrected before it runs.** `_pending` holds `_Queued(id, text, cancelled)` records rather than bare strings, because `/live` has to name *one* entry to edit or drop and two identical prompts are two entries — position is not identity across the poll that renders a row and the request that acts on it. `edit_pending`/`cancel_pending` answer in-thread under a `threading.Lock` (a list walk and a field write; no reason to hop onto the loop and wait on a future for an answer the operator is holding the UI open for), and the pump takes a record off `_pending` under that same lock, which is what makes the cutoff exact: an edit either lands before the CLI is given the text or finds the record gone and refuses. Cancelling sets a flag instead of removing, since the record is by then inside the `asyncio.Queue`, which cannot be reached into — the pump skips it on the way past. This is a capability the tmux tier structurally lacks: that queue lives inside Claude Code, regin only replays its `queue-operation` entries from the transcript, and the CLI implements an edit as `popAll` + re-enqueue with no write path from outside.

**A run regin owns reports its own status.** Every other session's phase is inferred from span timestamps (`_session_phase`, a short working window and a staleness threshold), and for this tier that inference is actively wrong: a five-minute tool call emits no spans, so a child plainly at work ages past the threshold and the card reads "inactive". `registry.run_phase` answers from the runner in the same process instead — `starting` (id reserved, child not up), `waiting-input`/`waiting-permission` read straight off `_asks` rather than guessed from whether a PENDING span happens to be newest, `stopping`, `working` (a turn open, including one the agent opened for itself after a background task woke it), else `idle`. `_session_summary` passes it as `main_override`, so it replaces main's span-derived phase while subagents keep their roster-derived ones. `None` means "not ours" and the heuristic stands, which is all a terminal session has.

**The raw SDK import is confined to `lib/agent_sdk/client.py`**, which also resolves the user's own `claude` off PATH and passes it as `cli_path`. The SDK ships its own copy inside a platform package and spawns that by default — without the override, traces would record a build the user never installed.

**Storage:** `agent_runs` (one mutable row per regin-launched session — the fact steering routes on, mirroring what `bridge_panes` is to the tmux tier). Parked questions live in a process-local registry rather than the DB, because a runner and its channel share a lifetime; resolving one hops back onto the runner's event loop from the Flask request thread. Note that a *stopped* loop accepts `call_soon_threadsafe` without raising, so `registry.resolve_ask` checks liveness explicitly — otherwise an operator is told their answer landed when nothing received it.

**HTTP surface:** `POST /api/agent-runs` launches (returning a trace id immediately) and `GET /api/agent-runs/<id>` reports status plus `owned` — reachability, which `status` alone can't give since a runner killed with the server leaves a `running` row behind — and `resumable`, whether the run can be continued. `<id>` may be either of the run's two ids — its own `sdk-…` or the child session it is aliased to — since the child's is the canonical one the session list offers, and the body always reports the run's own as `trace_id`. `POST /api/agent-runs/<id>/prompt` queues a follow-up; `…/interrupt` cancels the turn in flight and leaves the session open; `…/stop` ends it. `PATCH`/`DELETE /api/agent-runs/<id>/queue/<prompt_id>` rewrite or drop a prompt still waiting behind the current turn — SDK-only routes because only this tier has a queue regin can write, and both structured refusals rather than 500s, since a prompt whose turn started between the poll that rendered the row and the tap on it is an ordinary outcome. The launch body carries the same per-run overrides `supervisor.launch_run` takes — `model`, `permission_mode`, `one_shot`, `resume` — validated here rather than at the SDK, since an unknown mode reaching the CLI surfaces as a run that died on start. `GET /api/agent-runs/launch-options` describes what a client may offer (registered repos as working directories, the CLI's permission modes, the configured defaults): the `/live` launch sheet renders that answer instead of a hardcoded list, which would drift from the install it is driving. A launch whose chosen mode shadows gating comes back with a `warning`, and the sheet holds on it rather than navigating away — a security control that quietly does nothing must not be reported by a toast that scrolls past. Launching runs the agent *in the web process* (`supervisor.py` owns one shared loop): the registry is process-local, so a runner started elsewhere could not be answered from `/live`. Every route is `require_editor`, matching the bridge's session-scoped routes. Orphaned `running` rows are reaped at app start, scoped by the pid the runner stamped — a row under another pid died with that process, while one under this pid is a live run an app built twice in the same process must not mark dead. The pid scoping assumes the single-process deployment the tier already requires: under a multi-worker WSGI server the registry is per-worker, so a run launched in one worker cannot be answered from another and each worker's reaper would close the others' rows. Run one worker if the tier is on.

**The `/live` composer needs no SDK-specific client code.** `bridge-send` checks `is_sdk_owned` first and queues the prompt instead of typing it, exactly as `bridge-answer` already did for questions — and, like it, is deliberately not gated on `agent_bridge.enabled`: that flag authorizes keystroke injection into someone else's terminal, which talking to a process regin started never performs.

**Cancel is session-scoped for the same reason.** `POST /api/sessions/<id>/bridge-interrupt` is a third route on that pattern rather than a second control on `/api/agent-runs`: both tiers can cancel a turn and the operator pressing it is not thinking about which one they are on, so the route picks the transport — a typed interrupt for a run regin owns, and for one it merely traces the `Escape` a human would press in that pane (`deliver_key`, which spends a `rate_limit_per_minute` token like any keystroke). Stop stays on `/api/agent-runs` because only this tier can be ended from a browser at all.

**A launched run is traced twice, and both ids steer it.** The run has regin's own id (`sdk-…`), while the child — loading the user's hooks like any other session — reports a `claude` session of its own, so `/live` can be opened on either. `registry.register_alias` records the child's id (learned from the first SDK message carrying one) against the run, and every registry entry point normalizes through `owning_run`, so `is_sdk_owned`, the composer, the answer sheet and the decision card resolve the same channel whichever id the operator is looking at. Relatedly, the child inherits this process's environment: `client.py` forces `REGIN_BRIDGE=0` on it, or its own SessionStart hook would register the pane regin's *server* runs in as its bridge pane, and a steer would be typed into the operator's terminal.

**Reachability is transport-neutral.** `_bridge_reachability` (`web/blueprints/trace/sessions/map_view.py`) answers "can regin steer this session", not "does it have a pane" — the `/live` answer sheet gates on that flag, so a pane-only definition would leave this tier's own questions unanswerable.

**Approve-from-phone: the tier decides, it doesn't only answer.** Because regin holds the process, `can_use_tool` can park *any* call, so the operator can allow or deny a plan or a tool call from `/live` — the thing the tmux tier structurally cannot do, where answering means driving whatever widget is on screen with keystrokes. `lib/agent_sdk/policy.py` decides per call which of the three `PERMISSION_KINDS` it parks under, and its **default is the tier's old behaviour exactly**: only `AskUserQuestion` parks, so an existing install is unchanged. `agent_sdk.gate_plan` parks `ExitPlanMode` as `kind='plan'` (the plan text rides the request span, so the card renders what is being approved); `agent_sdk.gated_tools` parks named tools as `kind='tool'`, with `"*"` covering the ones regin cannot enumerate (MCP tools carry server-specific names). Gating is not free: a gated call blocks until someone decides, with no clock on it. A park deliberately never expires — a timer declines a call the operator may never have been shown and reports it to the model as a refusal, so the agent narrates a decision the human did not make. The cost is accepted: an unattended park holds its worker and a `max_concurrent_runs` slot until it is answered or the run is stopped from `/live`.

**`can_use_tool` is a veto the CLI offers, not a hook regin controls** — and that bounds what gating can do. The CLI consults it **only for calls it would otherwise prompt about**, which is a strictly smaller set than "calls regin names". Two separate things shrink it: the operator's `permissions.allow` list, *and* the CLI's own Bash sandbox, which auto-approves read-only commands. Measured against the real CLI: three `Bash echo` calls (allowlisted) → **0** callbacks; `Bash date` (**not** allowlisted) → **0**; three `Write` calls → **3**; `Bash curl`, `Bash touch` outside cwd, `Read /etc/hosts`, `AskUserQuestion`, `ExitPlanMode` → 1 each.

So `gated_tools=["Bash"]` gates the Bash that escapes the sandbox, not Bash in general, and emptying the allowlist does not change that. What this feature can reliably gate: `AskUserQuestion` and `ExitPlanMode` (never bypassed), writes/edits to non-allowlisted paths, reads outside allowlisted roots, network or out-of-tree Bash, and MCP tools. Gating adds a second gate for calls that were already going to prompt; it cannot turn an approved call into one that asks.

A shadowing `permission_mode` removes the callback entirely — `bypassPermissions` makes the SDK warn, `acceptEdits` is **silent**. `AgentSdkConfig.shadowed_gating()` reports that combination and the runner logs it at launch, because a security control that quietly does nothing is worse than one that refuses.

**A session parks many calls, not one.** One assistant message routinely carries several tool calls, so with gating on, several park at once — the registry is keyed per *call*, not per session (by an insertion counter, since a permission context can arrive with no `tool_use_id` and two unnamed parks must still coexist). A session-keyed registry silently evicted the first park, orphaning its future so the turn never ended — reachable by construction, though not reproducible through the SDK as it behaves today: every observed `can_use_tool` dispatch was serial (three approval-requiring calls, max concurrency 1), so this is insurance against a batch the CLI has not yet been seen to send, not a bug caught in the act. Teardown clears every park a session holds; a cancelled call drops only its own. `/live` serves them one at a time rather than showing a queue: each parked call is already its own tail row and card, and the decision card posts that span's `tool_use_id` so it resolves exactly the call the operator tapped — an untargeted resolve takes the oldest of its kind, which is what the answer path (which sends no id) has always meant.

**A parked call rings the phone.** Holding a call is only a feature if someone is told: the hook tier pushes `permission.pending` through `lib/agent_messages/event_notify`, so before the runner did the same a session regin *owned* was the silent one. Since a park waits indefinitely, this push is the only thing standing between "held for you" and "hung". The push runs off the shared loop (the channels do network I/O) and is best-effort in both directions: a dead webhook must not break a park, and a park must not leave a stale card. The card is keyed per *session* while parks are keyed per *call*, so the dismissal waits until the session has nothing else parked — otherwise resolving the first of several calls would retire a notice that is still true.

**Dismissing a card silences the banner; it never retires the park.** A park waits indefinitely, so a dismissal that also removed every surface able to answer one left the agent blocked with nowhere to answer it from — which is what happened once the demotion below had already taken the `/live` answer sheet away. `GET /api/agent-messages/blockers` therefore answers two questions at once: `blockers` is the banner's feed (dismissed cards excluded, so silencing stays silencing) and `parked` names every session still holding a live park, dismissed cards included, under every id it answers to — an SDK run is traced twice and the sessions list shows the child's. That second list is what keeps the row's "awaiting decision" marker up, and it is the operator's way back to `/live/<trace>` to answer. Dismissed cards ride outside the feed's cap for the same reason: a backlog of them must not crowd a live blocker out of the banner.

**A live park is never demoted by a clock.** `merge._demote_stale_pending` renders a stuck PENDING placeholder as `⏹ interrupted`, and a human blocker is exempt while it is the newest thing its own agent did. That newest-ness is read off the **span stream**, keyed `(trace_id, agent_id)` — never `sessions.last_seen`, which is a heartbeat every ingest writer bumps (a transcript rescan, a backfill landing rows stamped in the past). Reading it there overtook a live park 113 seconds after it was raised, demoted the question to `interrupt_source='stale'`, and left `/live` showing "answered" with no answer sheet for an agent that had not moved. The `(trace_id, agent_id)` key is what stops a subagent running beside a parked main loop from counting as the main loop moving on.

**Resuming a session the user drove opens a new trace; resuming regin's own run continues its trace.** `resume` reaches `ClaudeAgentOptions` either way, and `session.start` stamps `resumed_from` with the CLI session being continued (kept through the `/map` attr whitelist). For a session the user drove in a terminal, that id is the trace id and the continuation gets an `sdk-…` trace of its own — writing into a trace regin does not own would be asserting a link it cannot verify. For a run regin launched, `resume` names the `agent_runs` row rather than a CLI session: the route (`_resume_target` in `web/blueprints/agent_runs.py`) reads that row's `cli_session_id`, hands *that* to the CLI, and relaunches under the run's existing `sdk-…` id, so `upsert_run` revives the row and both halves keep landing on one trace. The row is found by *either* id (`store.find_run`) because the id an operator arrives with is normally the child's — that is what the session list shows and `/live` routes on — and resolving only the `sdk-…` one would take the pass-through path and mint a second run against the same child, which `trace_group` then hides. Both resolvers tiebreak an ambiguous child with `ORDER BY trace_id LIMIT 1`, so resume and the trace view always pick the same row. Reviving clears `detail`: it explains how a run *ended*, and a row back at `running` still carrying "stopped" contradicts itself to anything polling it. `fork_session=False` is pinned in `client.build_options` to make this hold — a fork would give the child a new session id and strand the first half's trace under the old one, and `store.set_cli_session` refuses (rather than overwrites) a second, different id for the same reason. A run is offered as resumable only once its child has reported (`cli_session_id IS NOT NULL`) and only while nothing owns it, which is what `resumable` on `GET /api/agent-runs/<id>` reports and the `/live` launch sheet renders.

**A run owns its trace id from the moment it is scheduled, not from the moment its runner exists.** `register_run` fires only after `connect()` has spawned the child, so "nothing owns it" was false for the whole of a run's startup: two resumes landing in that window were both admitted, the second runner replaced the first in `_runs`, and the first's teardown then evicted *it* — a live child `/live` could neither stop nor steer, holding its `max_concurrent_runs` slot until the server restarted. `supervisor.launch_run` therefore claims the id before scheduling anything (`registry.reserve_run` — the test and the claim under one `_lock` acquisition, so of two racing callers exactly one proceeds), and the loser is a `LaunchRefused`, which the launch route already reports as a structured refusal rather than a 500. A reservation counts as owned (`is_sdk_owned`) and against capacity (`active_run_count`, which the runner's own check discounts itself from), but deliberately puts nothing in `_runs`: `stop_run` and `submit_prompt` call methods on whatever they find there, and a run that is still connecting genuinely is *not reachable yet*. The claim is given back on every terminal path — returned, raised, cancelled, and a scheduling failure that never produced a future — because an id held forever could never be resumed again, which is worse than the race it closes; releasing names the token that claimed it, so a run ending late cannot take back an id a successor now holds.

The two payload shapes never cross. An **answer** (which options were picked) resolves through `registry.resolve_ask`, a **decision** (allow/deny + an optional reason the SDK returns to the model as the refusal message) through `registry.resolve_permission`; each checks the parked call's `kind` and refuses the other, so a decision can't silently run a question with no answers. `POST /api/sessions/<id>/bridge-decide` carries the decision — a sibling of `bridge-answer` with the same `require_editor` gate and the same steering-inbox record, and an SDK-only route: a session regin does not own gets a structured refusal rather than a blind keystroke. The resolution is emitted as `PermissionResolved` → `permission.request`(OK) or `permission.denied`(ERROR), which is what retires the parked placeholder and leaves a denial visible in the trace. On the client, `LiveQaSheet` shows `LiveQaDecision` (select→confirm, like the answer surface — a mis-tap must not run a shell command) only when the span carries `kind`, since only this tier stamps one and only this tier can carry a decision back.

**regin's own spawns are the second consumer.** `supervisor.launch_run` is the programmatic entry point: it takes an `env` overlay, a per-run `permission_mode`/`model`, and `one_shot` (end with the turn rather than stay open for follow-ups — a session regin opened to get one job done would otherwise hold a `max_concurrent_runs` slot until `idle_timeout_sec`), and returns a `RunHandle`. That handle is the **completion signal** the launch path lacked: the loop's own `concurrent.futures.Future`, wrapped so one mechanism gives both a callback (`add_done_callback`) and a bounded block (`wait`) — a Flask thread stays non-blocking while a worker that genuinely wants the result needs nothing new; polling `GET /api/agent-runs/<id>` stays the answer for a reader in another process. The outcome is read back from the durable `agent_runs` row rather than the coroutine's return, because the runner writes that row in a `finally` and it is therefore the one report every exit path produces. Per-run options are an explicit `RunOptions` carried by the runner (`AgentRunner(options=…)` → `client.build_options`) rather than anything ambient: every session on the shared loop runs in one thread, so options that didn't travel with their run could leak one run's environment into another's agent.

**The first caller is topic drafting** (`lib/topics/proposal_external.py`, gated by `topic_evolution.proposal_sdk_runner` — on by default — plus `agent_sdk.enabled`, which is not). The completion contract is untouched — `proposal-finish` is still authoritative, the temp-file handshake is still the fallback, `REGIN_LLM_SURFACE` still tags the agent's own session `origin='llm-stage'` — but the run is owned by the shared loop instead of a `Popen` on one worker thread's stack, so it survives the request, is watchable and stoppable on `/live`, and names its own `agent_trace_id` instead of the subprocess path's post-hoc search for the session the spawned CLI happened to open. Stop still routes through `run_control`, which stores a `Popen`-shaped adapter (`_SdkRunProcess`) for these runs. The gate also checks the *configured* agent's command: the tier launches the user's `claude`, so a run bound to codex/kimi keeps its own binary and its own subprocess.

The tier as a whole is gated off by default (`settings.agent_sdk.enabled = False` — the single switch an operator turns on; `proposal_sdk_runner` above only decides whether drafting rides it once it is), and the SDK is an optional extra (`pip install -e ".[agent-sdk]"`) since observing sessions needs nothing from it.

## Provider launch capabilities (task runs on a non-Claude agent)

Collection (hooks, transcripts, skills) was provider-neutral first; the *launch* side — arming a task, `/live` new sessions and Resume, the bridge pane guard — reads one declaration per provider instead of branching on a provider id. Shared code (`lib/tasks/arm.py`, `lib/tasks/runs.py`, `lib/tasks/tmux_runs.py`, `web/blueprints/agent_runs.py`, the arm and launch sheets) holds no `== "kimi"` branch; a difference lives in the adapter under `lib/providers/`.

**`AgentProvider.launch_capabilities()`** returns a `LaunchCapabilities` (`lib/providers/base.py`):

| Field | Meaning | Read by |
|---|---|---|
| `launch_modes` | `sdk` = the provider's structured channel (Claude uses the Agent SDK, kimi and codebuddy use ACP, and Codex uses app-server), `tmux` = a pane. Empty = the provider cannot launch a run, and arming it is a 400 (never a silent fall-back to Claude) | `arm.py`, `runs._channel_launcher`, `tmux_runs._pane_provider`, `agent_runs._refuse_undeclared` |
| `fields` | Arguments accepted per launch mode, including any keys declared in `turn_options`. The launch API rejects undeclared arguments with a 400. Task arming reports undeclared arguments in `dropped` | `arm.py`, `agent_runs._refuse_undeclared`, `session_config`, the sheets |
| `turn_options` | Optional additional choice lists. Codex exposes `service_tier` (Standard or Fast) and `reasoning_summary`. A connected Codex session applies edits when the next new turn starts | session settings, task arming, launch sheets |
| `binary` | The executable `which` must find for the provider to be `available` | launch-options, `lib/doctor.py`, `tmux_runs._pane_provider` |
| `pane_commands` | Foreground process names a pane running this provider reports (kimi is a node script, so `node`); the bridge pane guard admits them next to `settings.agent_bridge.allowed_pane_commands` | `lib/providers/registry.py`, bridge registration |
| `labels` | UI names for each launch mode (`sdk` → "ACP" for kimi) | arm and launch sheets |
| `models` | `ModelOption`s `{id, label, efforts, default_effort}` offered in the menu; empty means a free-text model id. `efforts: []` = the model has no effort knob, so the sheet hides the control. Sources: claude `MODEL_CHOICES` × `EFFORT_LEVELS`; kimi `~/.kimi-code/config.toml` `[models.*]` (`support_efforts`); codex `~/.codex/models_cache.json` (`supported_reasoning_levels`, so `ultra` is legal there); codebuddy the ACP options cache, falling back to `MODELS` | arm and launch sheets, R5 validation |
| `default_model` | The model an unarmed run gets (claude: `agent_sdk.model`; kimi: config.toml `default_model`) | arm and launch sheets |
| `permission_modes` | This provider's mode vocabulary (kimi: `yolo, auto, plan, default`; others Claude's enum) — the sheet's menu and the server's check | sheets, `arm.py`, `agent_runs._launch_params` |
| `default_permission_mode` | What an unarmed run gets (kimi `yolo`, codebuddy/codex `bypassPermissions`) | sheets |

**Effort validation (F206 R5).** An effort for a model the provider lists must be in that model's `efforts`; for an unlisted (custom) model it must be in the union, and the agent stays the final authority. The same check runs on `POST /api/agent-runs`, task arm and slice arm (`lib/providers/launch_caps.py`), so the menu offered and the set enforced are one object.

**ACP options cache.** Every ACP `session/new` / `session/load` writes the `configOptions` and `models` it returned to `<data_dir>/acp_options/<provider>.json` (`AcpClient._cache_options`). `launch_capabilities()` reads that file and never spawns an agent, so codebuddy's real per-model efforts (`models.availableModels[]._meta.effortOptions`) appear after its first session.

`GET /api/agent-runs/launch-options` publishes the declarations per provider plus `available`; the arm and `/live` launch sheets render from it, and `regin doctor` reports a *Task launch providers* group from the same data. A request without a `provider` arms Claude — `active_provider` is not consulted; Resume uses the provider that recorded the session.

### Two launch arms

| | Channel arm (`sdk`) | Pane arm (`tmux`) |
|---|---|---|
| Process lives under | the `regin serve` process (Claude: `lib/agent_sdk/`; kimi: `lib/agent_acp/`) | regin's own tmux server (`settings.agent_bridge.attach_socket`), session `task-<task id>-a<attempt>` |
| Survives a `serve` restart | no | yes |
| Argv | built by the channel | `provider.pane_argv(...)` |
| Session id | known before the first prompt (see D5 below) | `provider.pane_session_id(...)`, fixed before the pane starts |
| First turn | the channel's prompt call | argv, or — when `provider.pane_input()` is set — typed into the composer |

An attempt's `trace_id` is always the real session id the provider's hooks report; there is no placeholder and no alias.

**Session anchoring (D5).** A provider that cannot be told a session id on argv mints its own: kimi's `--session` only resumes one that exists. `KimiProvider.pane_session_id` therefore opens a short ACP channel, calls `session/new` with the realpath of the working directory (a session made under `/tmp/x` is refused from a pane whose cwd resolves to `/private/tmp/x`), closes it, and the pane runs `kimi --session=<id> --yolo`, resuming the empty session under the same id. A provider whose argv takes an id (Claude) returns a fresh uuid.

**Typed first turn (`PaneInput`).** For a pane whose argv cannot carry the prompt, delivery waits for `ready` on the raw capture, pastes the prompt as a bracketed paste, confirms it landed by the echo or a new `paste_chip` counter, then sends `submit_key` (kimi: `C-m` — plain Enter lands in the box without submitting). If the paste cannot be confirmed nothing is submitted: the session is released and the attempt fails.

**Run lifecycle (D6).** A launch turn ending is not the work being done — the agent's `task finish` report is. A channel run (`lib/agent_acp/launcher.py`) therefore settles only on a failure:

| Event | Attempt |
|---|---|
| `task finish` report | settled by the report |
| Turn ends `end_turn`, no report | stays running — steerable until a report or a close |
| Turn ends with another stopReason, no report | `failed` |
| Channel closes (Stop, child exit), no report | `failed` |
| `one_shot`: first turn ends | channel closes, then the rows above apply |

A report written first always wins over the failure the handle would settle. A pane run settles the same way, through `task finish` or its session ending.

**Workspace and skills.** Before either arm starts, `provider.prepare_workspace(cwd)` runs (kimi pre-writes its workspace-trust record, since an untrusted directory blocks an unattended launch behind a Trust dialog); `provider.skill_invocation` renders a task's skill line and `skill_catalog_layout` / `project_config_dir` say where its skills live and which directory a worktree must carry over.

**Not covered.** `codex` and `generic` declare no launch mode. The ACP wire has no real steer, so a steer is cancel then re-prompt. kimi has no `permission_mode` or `effort`; its panes run `--yolo` and its channel runs `yolo` mode. An approval the agent still asks for over ACP parks on the run handle (`lib/agent_acp/permissions.py`) as an answerable blocker until the operator allows or denies it through `bridge-decide`; an interrupt or close answers it `cancelled`. A `/live` terminal session still opens only a Claude pane. Walkthrough for operators: *Run a task with Kimi* in `README.md`.

## Feature pipeline (features, defects, slices)

One number justifies this subsystem: **rounds-to-done** per feature, meaning one build plus each time the work was called done and then walked back. The pipeline is worth keeping only if that number falls for features that go through it compared with features that don't. `lib/experiments.py` is the tool for that comparison. If the number doesn't move, delete the pipeline rather than tune it. The procedure lives in the `feature-pipeline` skill, and the ledger's data model, invariants and acceptance tests are in [`docs/feature-ledger-redesign.md`](docs/feature-ledger-redesign.md).

**Only declarations feed it.** Nothing is inferred from prose, a branch name, a cwd or a clock. An earlier version pulled bug reports out of `prompt` spans with regexes and was deleted because an inferred row makes the metric measure the inference. Unattributed is a first-class state: it's the absence of a row, never a guessed parent.

| Module | Owns |
|---|---|
| `lib/features/` | the `features` row (the population), the append-only `feature_events` log, attribution, cost, the ledger, remote sync |
| `lib/defects/` | `defects` rows, escape blame, the missing-check answer on close |
| `lib/pipeline/` | the `/pipeline` shell's reads: tab counts under one scope, and per-project rollups (status and progress derived from feature stages, nothing stored) |
| `lib/workspaces/` | a workspace is a root directory; its members are the registered repos under it, derived from `Repo.path` and never stored. `scope.py` resolves `?project=ws:<id>`, and a run armed on a workspace starts in its root |
| `lib/tasks/output_language.py` | the language a task run is told to write in: the project's `repos.output_language`, else `settings.tasks.output_language`, else none |
| `lib/specs/` (`read_spec`, `test_index`), `lib/tasks/slicing.py`, `slice_table.py`, `tail.py`, `commands.py`, `transcribe.py`, `deps.py`, `runs.py` | spec → slice table → tasks + DAG → runs → settle. `lib/specs` parses the spec (markdown-it-py, gherkin-official — no `re`) into scenarios, slice rows and `problems` |
| `lib/trace/span_gates.py` `PIPELINE` | `regin gate pipeline-ran`: counts `feature.stage` / `defect.declared` spans |

**Where each artifact lives.** One writer per field; nothing is mirrored from one home into another.

| Artifact | Home | Why |
|---|---|---|
| spec prose | `features.body` (`feature new --spec`, `feature spec <ID> --file -`), or the tracker issue for a remote feature | churns hourly and isn't part of the shipped code. A `docs/` copy is a third copy nothing re-reads |
| acceptance items | tests in the repo: red before the build, green at ship, green in CI afterwards | a test checks behaviour; an anchor or a paragraph doesn't |
| lifecycle | `feature_events` (`specced`, `build_started`, `shipped`, `restarted`, `abandoned`), ordered by `id` and never updated | stage, rounds, claim time and the escape verdict are all queries over it, so no counter can drift |
| defects | `defects`, addressed by `features.id` (`--feature <ID>`, or `--ref CAI-274` resolved to that row) | open/closed and blame are lifecycle axes a memory has no column for |
| post-ship narrative | the owning subsystem's topic wiki | anchors are drift-watched once the code exists. They can't be authored at spec time |

A spec names no files, because at spec time nobody knows which ones will change, and it is never a topic node. A native feature's spec is replaced in place and keeps **no revision history**, so the revision-count signal the original design counted on doesn't exist for native features.

**Rounds and stage come only from the event log.** `events.rounds` = `1 + count(restarted)`. `stage` is the last event's kind, and `shipped` splits into `shipped` / `escaped` on whether a defect is blamed against *that* `shipped` event (`blamed_event_id = last.id`). A defect blamed on an earlier ship stays in the all-time escape count but does not pin a clean re-ship at `escaped`. Nothing on this path reads a tracker, so there is no `unknown` stage and no exit code for an unreachable one.

| Writer | Event it appends |
|---|---|
| operator: `feature new` / `ship` / `abandon` | `specced` / `shipped` / `abandoned` |
| a run of a `build`, `fix` or `task` step under the feature starting (`runs.py` → `events.on_run_start`, `declared_by=run:<id>`) | `spec`→`build_started`, `building`→nothing, `shipped`/`escaped`→`restarted`, `abandoned`→`build_started`. A `spec` step's run appends nothing at any stage |
| `feature new --ref` adopting a tracker issue (`specced`, then its current state), or `feature refresh` on a remote feature (`sync.py` → `events.on_sync`) | the tracker's state category mapped to a kind; appends only when the kind differs from the last event. Leaving `completed` for a started or backlog state over a `shipped`/`escaped` feature appends `restarted`, the same round a run would cost. An unknown word is `sync_error`, never guessed |

**A task declares its kind** (`agent_tasks.kind`: `spec` | `build` | `fix` | `task`), orthogonal to `status`. It is only ever declared — by the feature verbs (`POST /api/features/<id>/steps`, `lib/features/steps.py`), `task add --kind`, the defect fix path (`fix`) or `task transcribe` (`build`) — never inferred from a title, and legacy rows stay `task`. The verbs create at most one `spec` and one `build` step per feature (`external_id=feature:<id>:<kind>`, title `Spec · <feature title>`); a second attempt is another run of that row. Only a `spec` step's launch prompt carries the `task-run-spec` block.

A run *settling* never writes `shipped`: a finished session is not a done-claim. `Defect.round` is `1 + reopens` of one defect. It is never summed to a feature, because it is a separate axis from rounds-to-done, and the UI shows it only as `reopened N×` once it is above 1.

**Escapes are counted by a blame pointer, not by comparing clocks.** When a defect's feature is first set, the row records the feature's current last event, and an escape is `blamed_event.kind == 'shipped'` (`lib/defects/escapes.py`). Filing a defect never walks the feature back. Escapes are reported beside rounds and never folded into them. Closing a defect requires `--check`: the test that would have caught the bug. Summed across a subsystem, those answers rank the missing gates.

**Attribution (`lib/features/attribution.py`) has three provenances**, decided by identity:

| Provenance | How the row arises |
|---|---|
| `declared` | `regin feature attribute <ID>` naming the caller's own trace |
| `recalled` | attributing another trace, or declaring from a shell with no trace |
| `run` | not stored. It is read live through `run.trace_id → run.task_id → task.feature_id`, collapsing a run and the conversation it drove to one session |

Cost is the sum of attributed sessions' `cost_usd`. It is permanently an **upper bound**, because attribution binds whole sessions. Every figure carries its gap counters as counts of sessions, never as a substituted zero.

**From spec to runs.** The slice table in `features.body` is the plan: no draft entity, no approval record.

| Step | Command | Rule |
|---|---|---|
| slice | `regin task slice-check` | lists every `read_spec` problem (no Gherkin acceptance, untitled block, no/duplicate test name, table shape, an acceptance name not owned by exactly one build slice, a Tests entry that is not one) and refuses a schema change split across two slices; transcribe refuses on the same list |
| tail | `regin task tail` | appends integrate → migrate → verify rows rendered from `.regin/commands.json`. A null command renders its stated reason |
| transcribe | `regin task transcribe` | table → `agent_tasks` + `agent_task_deps`, keyed `(feature_id, "S<n>")`. Refuses ambiguous rows rather than guessing. Returns proposed arm params but never arms |
| run | arm (a human act) → `runs.py` | a dependency firing is event-driven: the completion that could unblock a task recomputes its dependents. `requires` waits for success, `after` for any settle. Cycles are refused on insert |
| settle | `runs.finish_run` | the agent's own `task finish` report decides. A session that ends without one settles `failed`. Feature-level correctness is the done-claim → defects chain's job |

## 历史讨论记录

项目讨论的实现和验收材料位于 `feature/discussion`。主体保留历史存储及
[Alembic 修订](alembic/versions/0065_retire_discussion_legacy.py)，历史 trace
沿用普通 trace 读取权限。`lib/agent_sdk/session_restrictions.py` 使用原有
trace 关联阻止历史讨论会话进入普通运行通道。

## Agent Memory (cross-session experience)

`lib/memory/` learns from past sessions and surfaces that experience into future ones — lifecycle **capture → consolidate (`reflect`) → recall → reinforce**; `send_to_user(type=lesson)` is one capture endpoint (see *Agent Messages* above), not the system itself. It lives in its **own self-initializing SQLite DB** (`db/regin_memory.db`, see *Agent memory database* above): `lib/memory/models.py` declares its **own** `MetaData` — load-bearing, so `create_all` / `regin init` / Alembic never build regin's schema into the memory file and accumulated experience survives `rebuild`. The engine depends on four Protocols in `lib/memory/ports.py` (`EmbeddingProvider`, `LLMProvider`, `MemoryStore`, `MemorySink`), each **degrading gracefully** (no embedder → FTS-only recall; no LLM → no contradiction judging / synthesis / distill — the LLM *is* the abstraction step; no sink → no export); concrete adapters live in `lib/memory/adapters.py` and are injected at the edge, so swapping one is a zero-diff change to the engine.

Rows are **mutable by design** — updated, superseded (`superseded_by` chains), retired, forgotten — the opposite of the append-only `session_spans` convention; curation is the point. Reinforcement is asymmetric: deliberate pulls (MCP/CLI/API) bump `recall_count`; speculative auto-inject does not (except an earned same-session resurface). Settings live under `settings.agent_memory`; curation surfaces are `regin memory …` (`cli/commands/memory/`), `/api/memory/*`, and `MemoryView.vue`. Retrieval has **two front-ends over one renderer** (`lib/memory/tree_nav.py`): the `memory` MCP server and the matching `regin memory recall|read|index-root|index-expand|index-fetch` commands — so the skills that walk the topic tree run on a harness with no MCP at all.

Deep dives, all under `.regin/topics/wiki/`:

- **Engine, ports/adapters, tiers & self-initializing DB** — [`agent-memory-architecture.md`](.regin/topics/wiki/agent-memory-architecture.md)
- **Recall ranking stack** (FTS + dense + RRF + cross-encoder rerank, `_quality_factor` weighting, topic boost, MMR, edge expansion) — [`memory-recall-pipeline.md`](.regin/topics/wiki/memory-recall-pipeline.md)
- **Consolidation** (`reflect`: mechanical pre-pass, the one agentic *dream* stage, lifecycle decay & forget-stale, embed + edges) — [`memory-consolidation-reflect.md`](.regin/topics/wiki/memory-consolidation-reflect.md)
- **Capture & distillation** (the `type=lesson` tee + the agentic, self-fetching post-session distiller and its self-scored importance band) — [`memory-distillation-capture.md`](.regin/topics/wiki/memory-distillation-capture.md)
- **Auto-injection & on-demand recall** (`UserPromptSubmit` hook borrowing the warm `serve` embedder, the `<recalled_experience>` block, the long-lived `recall` MCP server) — [`memory-auto-injection.md`](.regin/topics/wiki/memory-auto-injection.md)

## Session Grader (post-hoc rubric grades)

> The **eval-grading** topic wiki ([`.regin/topics/wiki/eval-grading.md`](.regin/topics/wiki/eval-grading.md)) is a higher-level overview of this subsystem; the mechanism detail below is the authoritative reference.

`lib/grader/` grades a *completed* session's trace on two independent axes that are deliberately **never fused into one number**: `correctness` (did the agent's claims hold up against the evidence?) and `process` (was the trajectory efficient?). The core re-framing: every resolved `tool_use` span and its recorded output is a citable source, so the grader's unit of work is *"for every assertion the agent made, find the span that backs it — and judge the link, not the assertion."*

**Correctness axis** — a three-criterion pipeline over a typed **claim ledger** extracted from the final deliverable (`extraction.py`): each claim is typed `state` / `result` / `external` / `diagnostic`, which selects its grounding bar (`grounding.py`: a `state` claim needs a Read/Edit span showing the cited code, a `result` claim needs a Bash span whose command matches and status confirms — "tests pass" with no run is `UNGROUNDED`, a failed run is `CONTRADICTED`, and a run that *predates a later edit* is `STALE` — the timeline rule only regin's timestamped spans make checkable). `coverage.py` checks a required-items checklist derived from the *task alone before grading* (anti-gaming: the agent can't define coverage down), and `source_quality.py` classifies each grounding source authoritative-vs-proxy (a README read or a grep pattern-match is a `PROXY` for a code-behavior claim; Q&A/blog domains are proxies for external facts). Gates fire before ratios: a load-bearing `CONTRADICTED` claim ⇒ `fail`; any `MISSING` item, not-`GROUNDED` claim, or proxy-backed load-bearing claim ⇒ at most `needs_revision`. Every ledger gets the synthetic load-bearing claim `c0` ("the session accomplished the task"), grounded by the checklist, so terse code-only sessions still give the gate something to bite.

**Process axis** (`process.py`) — grades trajectory *properties*, never a prescribed step list: P1 tool-use appropriateness (`SUBOPTIMAL` shell `cat`/`grep` where dedicated tools exist; `WASTED` reads whose output fed nothing downstream), P2 redundancy (re-reads of an unchanged target, ≥K same-shape failing commands with no intervening edit), P3 reliability (errors recovered vs ignored; an ignored error feeding a load-bearing claim caps the verdict at `acceptable`), and P4 cost-proportionality (cost percentile against other captured sessions of the same task class, cost-per-covered-item, and the cache-read-share context-bloat sub-check — the part generic graders can't see because they don't have regin's token split). The axis is *conditioned* on the correctness verdict (high spend on a correct session is proportionate, not wasteful) but never merged with it; the cross-axis aggregate is `pareto.py`'s cost-per-correct-outcome analytics, which flags *cheaply-wrong* and *expensively-right* sessions as the off-frontier cases worth a human look.

**Two-tier cost strategy** (`service.py`): the `screen` tier is fully mechanical — no LLM, deterministic, cheap enough to run on everything. The `deep` tier injects an external judge agent (same subprocess `LLMProvider` contract as memory distill; `settings.grader.external_agent` names a key in `topic_proposal_external_agents`) for claim extraction, a completeness-critic second pass, checklist derivation, and grounding rescue — with two anti-gaming guards baked in: the **verbatim-provenance guard** (an extracted claim whose `raw_text` isn't a substring of the artifact is dropped — the extractor can't invent claims) and the **anti-paraphrase guard** (a judge rescue must quote verbatim from the span excerpt or its answer is discarded — the agent's restatement of a tool result is never evidence). `tier="auto"` screens first and escalates only borderline/failing sessions. Grades are **triage, not truth** — they surface suspicious sessions with evidence-cited bullets for human spot-checking, with tier/judge/rubric provenance stamped on every row. The deep tier runs a **single** self-fetching judge (`combined_agentic.py`) that grades every requested dimension — correctness, process, and any selected **gradeable aspects** (`settings.grader.aspects`, reviewer-defined, `satisfied`/`needs_revision`/`fail` with span-cited findings) — in one investigation, parsed section-by-section through the existing builders/gates.

**Grade→memory loop** — a grade isn't a dead-end verdict; it feeds the systems that improve future runs, both reusing the [Agent Memory](#agent-memory-cross-session-experience) rail rather than a parallel store: (1) *per-session* — when a persisted, non-test grade flags any axis, `service.py` hands the grade's findings (non-`GROUNDED` claims with referents, `MISSING` coverage, `WASTED` spans) to `lib/memory/distill.py` as the highest-priority candidates (with a `distill_importance_bonus`), so the durable rule behind each problem becomes a recallable lesson. (2) *cross-session* — `lib/grader/aggregate.py` buckets every failing session's problems into stable **mode keys** (`failure_modes.py`: `claim:state:UNGROUNDED`, `coverage:MISSING`, …); a mode recurring across ≥ `settings.grader.aggregate_min_sessions` distinct sessions is consolidated into one idempotent lesson (refreshed in place via a `grade-aggregate:<mode>` tag). Both land `proposed` (human-gated).

**Topic-routing feedback loop** — a **gradeable aspect** closes the loop the deterministic engagement proxy can't: with `topic_relevance_feedback` on, every injected `<topic_context>` is recorded in `topic_injections`, the aspect judges whether it fit the goal, and a topic whose fail rate clears the thresholds is surfaced as a **suppression proposal** — but keeps routing. **Withholding is human-gated**: `_route_topic` withholds only on a `suppressed` decision in `topic_route_decisions` (driven from `regin memory topic-decide`, the API, and the Memory view's **Topic routing feedback** panel); each proposal is also pushed to the [agent inbox](#agent-messages-send_to_user-inbox) as a `warning`. The whole loop is best-effort — a feedback fault never costs a route or fails a grade.

| Piece | Role |
|-------|------|
| `lib/grader/rubric.py` | Rubric-as-data (criteria, verdicts, bars, gates) + `RUBRIC_VERSION` stamped onto every grade |
| `lib/grader/extraction.py` → `correctness.py` | Claim ledger → groundedness/coverage/source-quality → gates → the scoreboard-then-bullets report |
| `lib/grader/process.py` + `pareto.py` | P1–P4 trajectory grading + the cost-per-correct-outcome analytics layer |
| `lib/grader/combined_agentic.py` | The single deep judge: one investigation → per-dimension verdicts (axes + gradeable aspects) |
| `lib/grader/store.py` | `session_grades` in the primary DB — append-only; readers take the latest row per (trace, axis) |
| `lib/grader/failure_modes.py` + `aggregate.py` | Grade `detail` → stable mode keys → cross-session consolidation into agent-memory lessons |
| `web/blueprints/grades.py` | `/api/grades*`; the only UI is Settings → Grading (aspects and judge provider) — there is no grades browsing view |
| `cli/commands/grader.py` | `regin grade {run,show,list,pareto,reflect}` |

Settings live under `settings.grader` (`enabled`, `external_agent`, `auto_escalate`, `deep_max_claims`, `distill_on_fail`, `distill_importance_bonus`, `aggregate_min_sessions`); the numeric bars are rubric data in `rubric.py`, versioned with the rubric rather than the deployment.
