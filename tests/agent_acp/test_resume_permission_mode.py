"""Defect #472 — persisting and inheriting `permission_mode` across resumes.

A session launched in `bypassPermissions` (via a task run or `/live`) must
preserve `permission_mode` when resumed without an explicit override (such as
from `ResumeSessionBar`, `RefusedSendNotice`, or quota retry). For `agy`,
dropping `permission_mode` on resume omitted `--dangerously-skip-permissions`
from the spawned `agy acp --stdio` command, causing `agy` to park permission
requests on a `bypassPermissions` session.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command

from lib import db_migrate
from lib.agent_acp import client as acp_client
from lib.agent_acp import registry as acp_registry
from lib.agent_acp.launcher import launch_run
from lib.agent_codex import launcher as codex_launcher
from lib.agent_sdk import client as sdk_client
from lib.agent_sdk import runner as runner_mod
from lib.agent_sdk import session_config, supervisor
from lib.agent_sdk import store as sdk_store
from lib.orm import SessionLocal
from lib.orm.models.tasks import AgentTask, AgentTaskRun
from lib.orm.models.trace import Session as TraceSession
from lib.providers.agy import AgyProvider
from lib.providers.codex import CodexProvider
from lib.settings import settings

FAKE = str(Path(__file__).parent / "fake_acp_server.py")

AGY_SESSION_WITH_AUTO = {
    "modes": {
        "currentModeId": "default",
        "availableModes": [
            {"id": "default", "name": "Default"},
            {"id": "accept-edits", "name": "Accept edits"},
            {"id": "auto", "name": "Auto"},
            {"id": "plan", "name": "Plan"},
        ],
    },
    "configOptions": [
        {
            "id": "model",
            "category": "model",
            "type": "select",
            "currentValue": "gemini-4-neon",
            "options": [
                {"value": "gemini-4-neon", "name": "Gemini Neon"},
            ],
        },
    ],
}


@pytest.fixture(autouse=True)
def _close_live_runs():
    yield
    for handle in list(acp_registry._handles.values()):
        handle.close()


def _seed_conv_db(conv_dir: Path, sid: str) -> None:
    conv_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(conv_dir / f"{sid}.db"))
    try:
        conn.execute(
            "CREATE TABLE steps (idx INTEGER PRIMARY KEY, "
            "step_type INTEGER NOT NULL DEFAULT 0, "
            "status INTEGER NOT NULL DEFAULT 3, "
            "error_details BLOB, step_payload BLOB)"
        )
        conn.commit()
    finally:
        conn.close()


def _seed_session(trace_id: str, *, cwd: str, agent_type: str = "agy") -> None:
    with SessionLocal() as db:
        db.add(
            TraceSession(
                trace_id=trace_id,
                status="ended",
                started_at="2026-12-26T22:49:27",
                last_seen="2026-12-26T23:02:45",
                agent_type=agent_type,
                model="gemini-4-neon",
                cwd=cwd,
            )
        )
        db.commit()


def _seed_task_run(trace_id: str, params: dict) -> None:
    with SessionLocal() as db:
        task = AgentTask(title="Fix defect", body="", status="open", source="web")
        db.add(task)
        db.flush()
        db.add(
            AgentTaskRun(
                task_id=task.id,
                trace_id=trace_id,
                attempt=1,
                status="failed",
                params_json=json.dumps(params),
            )
        )
        db.commit()


def _capture_spawned_argv(monkeypatch, provider, tmp_path):
    """Intercept `resolve_acp_command` so the real provider argv (including
    `--dangerously-skip-permissions`) is recorded while spawning the fake
    ACP server."""
    spawned: list[list[str]] = []
    real_resolve = acp_client.resolve_acp_command
    monkeypatch.setattr(
        shutil,
        "which",
        lambda b: f"/opt/bin/{b}" if b == "agy" else None,
    )

    def _recording_resolve(cmd, prov=None, *, permission_mode=""):
        spawned.append(real_resolve(None, prov, permission_mode=permission_mode))
        return [sys.executable, FAKE]

    monkeypatch.setattr(acp_client, "resolve_acp_command", _recording_resolve)
    return spawned


def test_fresh_acp_launch_persists_and_exposes_permission_mode(tmp_path, tmp_db):
    conv_dir = tmp_path / "conversations"
    provider = AgyProvider(overrides={"transcript_projects_dir": str(conv_dir)})
    record = tmp_path / "wire.jsonl"

    handle = launch_run(
        "",
        cwd=str(tmp_path),
        permission_mode="bypassPermissions",
        cmd=[sys.executable, FAKE],
        provider=provider,
        env={
            "FAKE_ACP_RECORD": str(record),
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_WITH_AUTO),
        },
    )
    try:
        assert handle.settings_snapshot()["permission_mode"] == "bypassPermissions"
        row = sdk_store.get_run(handle.trace_id)
        assert row is not None
        assert row["permission_mode"] == "bypassPermissions"

        cfg = session_config.session_config(handle.trace_id)
        perm = next(s for s in cfg["settings"] if s["key"] == "permission_mode")
        assert perm["effective"] == "bypassPermissions"
    finally:
        handle.close()

    # Closing the run must not wipe the recorded permission_mode.
    after = sdk_store.get_run(handle.trace_id)
    assert after is not None
    assert after["status"] == "exited"
    assert after["permission_mode"] == "bypassPermissions"


def test_resume_agy_inherits_bypass_permissions_into_spawn_argv(
    tmp_path, tmp_db, monkeypatch
):
    sid = "agy-d472-bypass"
    conv_dir = tmp_path / "conversations"
    _seed_conv_db(conv_dir, sid)
    _seed_session(sid, cwd=str(tmp_path))
    sdk_store.upsert_run(
        sid, status="exited", cwd=str(tmp_path), permission_mode="bypassPermissions"
    )
    provider = AgyProvider(overrides={"transcript_projects_dir": str(conv_dir)})
    spawned = _capture_spawned_argv(monkeypatch, provider, tmp_path)
    record = tmp_path / "wire.jsonl"

    handle = launch_run(
        "",
        cwd=str(tmp_path),
        resume=sid,
        provider=provider,
        env={
            "FAKE_ACP_RECORD": str(record),
            "FAKE_ACP_RESUME": "1",
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_WITH_AUTO),
        },
    )
    try:
        assert spawned == [["/opt/bin/agy", "acp", "--stdio", "--dangerously-skip-permissions"]]
        assert handle.settings_snapshot()["permission_mode"] == "bypassPermissions"
        assert handle.permissions._permission_mode == "bypassPermissions"
    finally:
        handle.close()


def test_resume_agy_falls_back_to_task_run_params_when_agent_run_column_is_null(
    tmp_path, tmp_db, monkeypatch
):
    """Historical task runs (like D472's 46d36543) have NULL in
    `agent_runs.permission_mode` but carry `bypassPermissions` in
    `agent_task_runs.params_json`."""
    sid = "46d36543-4915-4542-bd93-af71d6e0029c"
    conv_dir = tmp_path / "conversations"
    _seed_conv_db(conv_dir, sid)
    _seed_session(sid, cwd=str(tmp_path))
    sdk_store.upsert_run(sid, status="exited", cwd=str(tmp_path))
    _seed_task_run(sid, {"permission_mode": "bypassPermissions", "provider": "agy"})

    # Ended session config also reflects the recorded permission_mode.
    offline_cfg = session_config.session_config(sid)
    perm_setting = next(
        s for s in offline_cfg["settings"] if s["key"] == "permission_mode"
    )
    assert perm_setting["effective"] == "bypassPermissions"

    provider = AgyProvider(overrides={"transcript_projects_dir": str(conv_dir)})
    spawned = _capture_spawned_argv(monkeypatch, provider, tmp_path)
    record = tmp_path / "wire.jsonl"

    handle = launch_run(
        "",
        cwd=str(tmp_path),
        resume=sid,
        provider=provider,
        env={
            "FAKE_ACP_RECORD": str(record),
            "FAKE_ACP_RESUME": "1",
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_WITH_AUTO),
        },
    )
    try:
        assert spawned == [["/opt/bin/agy", "acp", "--stdio", "--dangerously-skip-permissions"]]
        assert handle.settings_snapshot()["permission_mode"] == "bypassPermissions"
        assert sdk_store.get_run(sid)["permission_mode"] == "bypassPermissions"
    finally:
        handle.close()


def test_explicit_permission_mode_on_resume_overrides_and_updates_stored_mode(
    tmp_path, tmp_db, monkeypatch
):
    sid = "agy-d472-override"
    conv_dir = tmp_path / "conversations"
    _seed_conv_db(conv_dir, sid)
    _seed_session(sid, cwd=str(tmp_path))
    sdk_store.upsert_run(
        sid, status="exited", cwd=str(tmp_path), permission_mode="bypassPermissions"
    )
    provider = AgyProvider(overrides={"transcript_projects_dir": str(conv_dir)})
    spawned = _capture_spawned_argv(monkeypatch, provider, tmp_path)
    record = tmp_path / "wire.jsonl"

    handle = launch_run(
        "",
        cwd=str(tmp_path),
        resume=sid,
        permission_mode="default",
        provider=provider,
        env={
            "FAKE_ACP_RECORD": str(record),
            "FAKE_ACP_RESUME": "1",
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_WITH_AUTO),
        },
    )
    try:
        assert spawned == [["/opt/bin/agy", "acp", "--stdio"]]
        assert handle.settings_snapshot()["permission_mode"] == "default"
        assert sdk_store.get_run(sid)["permission_mode"] == "default"
    finally:
        handle.close()


def test_invalid_recorded_permission_mode_is_ignored_on_resume(
    tmp_path, tmp_db, monkeypatch
):
    sid = "agy-d472-stale-mode"
    conv_dir = tmp_path / "conversations"
    _seed_conv_db(conv_dir, sid)
    _seed_session(sid, cwd=str(tmp_path))
    sdk_store.upsert_run(
        sid, status="exited", cwd=str(tmp_path), permission_mode="yolo"
    )
    provider = AgyProvider(overrides={"transcript_projects_dir": str(conv_dir)})
    spawned = _capture_spawned_argv(monkeypatch, provider, tmp_path)
    record = tmp_path / "wire.jsonl"

    handle = launch_run(
        "",
        cwd=str(tmp_path),
        resume=sid,
        provider=provider,
        env={
            "FAKE_ACP_RECORD": str(record),
            "FAKE_ACP_RESUME": "1",
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_WITH_AUTO),
        },
    )
    try:
        assert spawned == [["/opt/bin/agy", "acp", "--stdio"]]
        assert handle.settings_snapshot()["permission_mode"] is None
        live_cfg = session_config.session_config(sid)
        live_perm = next(s for s in live_cfg["settings"] if s["key"] == "permission_mode")
        assert live_perm["effective"] is None
    finally:
        handle.close()

    offline_cfg = session_config.session_config(sid)
    offline_perm = next(s for s in offline_cfg["settings"] if s["key"] == "permission_mode")
    assert offline_perm["effective"] is None


def test_claude_sdk_resume_inherits_recorded_permission_mode(
    tmp_db, monkeypatch
):
    sdk_trace = "sdk-d472-claude"
    cli_sid = "claude-child-d472"
    sdk_store.upsert_run(
        sdk_trace, status="exited", cwd="/tmp", permission_mode="bypassPermissions"
    )
    sdk_store.set_cli_session(sdk_trace, cli_sid)
    monkeypatch.setattr(settings.agent_sdk, "enabled", True)

    captured: dict = {}

    async def _fake_run_session(trace_id, prompt, **kwargs):
        captured["trace_id"] = trace_id
        captured["options"] = kwargs["options"]
        return None

    monkeypatch.setattr(supervisor, "run_session", _fake_run_session)
    handle = supervisor.launch_run(
        "continue", cwd="/tmp", resume=cli_sid, trace_id=sdk_trace
    )
    handle.wait(timeout=5)
    assert captured["options"].permission_mode == "bypassPermissions"


def test_claude_live_apply_setting_persists_permission_mode(tmp_db):
    trace_id = "sdk-d472-live-apply"
    sdk_store.upsert_run(
        trace_id, status="running", cwd="/tmp", permission_mode="default"
    )

    class _FakeClient:
        async def set_permission_mode(self, mode):
            self.mode = mode

    runner = runner_mod.AgentRunner(trace_id, cwd="/tmp")
    runner._client = _FakeClient()

    asyncio.run(runner.apply_setting("permission_mode", "bypassPermissions"))

    assert sdk_store.get_run(trace_id)["permission_mode"] == "bypassPermissions"
    assert sdk_store.recorded_permission_mode(trace_id) == "bypassPermissions"


def test_claude_runner_start_persists_and_stop_preserves_permission_mode(
    tmp_db, monkeypatch
):
    trace_id = "sdk-d472-fresh-claude"

    class _FakeSdkClient:
        async def connect(self):
            return None

        async def disconnect(self):
            return None

        async def receive_messages(self):
            if False:
                yield None

    monkeypatch.setattr(sdk_client, "new_client", lambda **_kw: _FakeSdkClient())
    monkeypatch.setattr("lib.hook_plugin.post_span", lambda **_kw: True)
    opts = sdk_client.RunOptions(permission_mode="bypassPermissions", model="claude-opus-5")
    runner = runner_mod.AgentRunner(trace_id, cwd="/tmp", options=opts)

    async def _run():
        await runner.start()
        live_row = sdk_store.get_run(trace_id)
        assert live_row is not None
        assert live_row["permission_mode"] == "bypassPermissions"
        assert runner.settings_snapshot()["permission_mode"] == "bypassPermissions"
        await runner.stop(status="exited", detail="done")

    asyncio.run(_run())
    after = sdk_store.get_run(trace_id)
    assert after is not None
    assert after["status"] == "exited"
    assert after["permission_mode"] == "bypassPermissions"


def test_codex_launch_persists_and_resume_inherits_permission_mode(
    tmp_path, tmp_db, monkeypatch
):
    calls: list[tuple[str, dict]] = []

    class _FakeAppServer:
        pid = 12345

        def request(self, method, params):
            calls.append((method, dict(params)))
            tid = params.get("threadId") or "codex-thread-d472"
            return {"thread": {"id": tid}, "model": "gpt-5-codex"}

        def listen(self, **_kw):
            return None

        def close(self):
            return None

    monkeypatch.setattr(codex_launcher, "_spawn", lambda env, cwd: _FakeAppServer())
    monkeypatch.setattr(codex_launcher, "_record_session_start", lambda *a, **kw: None)

    provider = CodexProvider()
    # 1. Fresh launch with explicit "plan" persists and exposes it.
    handle = codex_launcher.launch_run(
        "",
        cwd=str(tmp_path),
        permission_mode="plan",
        provider=provider,
    )
    try:
        assert handle.settings_snapshot()["permission_mode"] == "plan"
        assert sdk_store.get_run(handle.trace_id)["permission_mode"] == "plan"
        assert calls[-1][0] == "thread/start"
        assert calls[-1][1]["approvalPolicy"] == "on-request"
        assert calls[-1][1]["sandbox"] == "read-only"
    finally:
        handle.close()

    # Closing must preserve the recorded mode.
    assert sdk_store.get_run("codex-thread-d472")["permission_mode"] == "plan"

    # 2. Resume without permission_mode inherits "plan" instead of UNATTENDED_MODE.
    resumed = codex_launcher.launch_run(
        "",
        cwd=str(tmp_path),
        resume="codex-thread-d472",
        provider=provider,
    )
    try:
        assert resumed.settings_snapshot()["permission_mode"] == "plan"
        assert calls[-1][0] == "thread/resume"
        assert calls[-1][1]["approvalPolicy"] == "on-request"
        assert calls[-1][1]["sandbox"] == "read-only"
    finally:
        resumed.close()

    # 3. Stale/invalid recorded mode is ignored even when provider is None.
    sdk_store.upsert_run(
        "codex-thread-d472", status="exited", cwd=str(tmp_path), permission_mode="yolo"
    )
    resumed_stale = codex_launcher.launch_run(
        "",
        cwd=str(tmp_path),
        resume="codex-thread-d472",
        provider=None,
    )
    try:
        assert resumed_stale.settings_snapshot()["permission_mode"] is None
        assert calls[-1][0] == "thread/resume"
        assert calls[-1][1]["approvalPolicy"] == "never"
    finally:
        resumed_stale.close()


def test_migration_0067_adds_and_drops_permission_mode_cleanly(tmp_db):
    conn = sqlite3.connect(str(tmp_db))
    try:
        conn.execute("ALTER TABLE agent_runs DROP COLUMN permission_mode")
        conn.commit()
    finally:
        conn.close()

    cfg = db_migrate._config()
    command.stamp(cfg, "0066")
    command.upgrade(cfg, "0067")

    engine = sa.create_engine(f"sqlite:///{tmp_db}")
    try:
        cols = {c["name"] for c in sa.inspect(engine).get_columns("agent_runs")}
        assert "permission_mode" in cols
        create_sql = engine.connect().execute(
            sa.text(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='agent_runs'"
            )
        ).scalar()
        assert "AUTOINCREMENT" in create_sql
    finally:
        engine.dispose()

    command.downgrade(cfg, "0066")
    engine = sa.create_engine(f"sqlite:///{tmp_db}")
    try:
        cols = {c["name"] for c in sa.inspect(engine).get_columns("agent_runs")}
        assert "permission_mode" not in cols
        create_sql = engine.connect().execute(
            sa.text(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='agent_runs'"
            )
        ).scalar()
        assert "AUTOINCREMENT" in create_sql
    finally:
        engine.dispose()
