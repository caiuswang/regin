"""Defect #471 — resuming an ACP session whose recorded `sessions.model` is
unselectable (e.g. Orchestrator's internal `gemini-flash-worker-agy`) falls
back to `agent_runs.model` or the agent's resumed default, while explicit model
overrides and non-RPC transport failures still refuse.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

from lib.agent_acp import registry as acp_registry
from lib.agent_acp.client import AcpClient, AcpError
from lib.agent_acp.launcher import LaunchRefused, launch_run
from lib.agent_sdk import store as sdk_store
from lib.orm import SessionLocal
from lib.orm.models.trace import Session as TraceSession
from lib.providers.agy import AgyProvider
from lib.settings import settings

FAKE = str(Path(__file__).parent / "fake_acp_server.py")

AGY_SESSION_OPTIONS = {
    "modes": {
        "currentModeId": "default",
        "availableModes": [{"id": "default", "name": "Default"}],
    },
    "configOptions": [
        {
            "id": "model",
            "category": "model",
            "type": "select",
            "currentValue": "gemini-4-neon",
            "options": [
                {"value": "gemini-4-neon", "name": "Gemini Neon"},
                {"value": "gemini-pro-orchestrator-neon", "name": "Orchestrator (Neon)"},
            ],
        },
        {
            "id": "thought_level",
            "category": "thought_level",
            "type": "select",
            "currentValue": "high",
            "options": [
                {"value": "low", "name": "Low"},
                {"value": "high", "name": "High"},
            ],
        },
    ],
}

OPTIONS_BY_MODEL = {
    "gemini-pro-orchestrator-neon": [
        {
            "id": "model",
            "category": "model",
            "type": "select",
            "currentValue": "gemini-pro-orchestrator-neon",
            "options": [
                {"value": "gemini-4-neon", "name": "Gemini Neon"},
                {"value": "gemini-pro-orchestrator-neon", "name": "Orchestrator (Neon)"},
            ],
        },
    ],
}


@pytest.fixture(autouse=True)
def _close_live_runs():
    yield
    for handle in list(acp_registry._handles.values()):
        handle.close()


def _seed_session(
    trace_id: str,
    *,
    cwd: str,
    session_model: str,
    run_model: str | None = None,
    agent_type: str = "agy",
) -> None:
    with SessionLocal() as db:
        db.add(
            TraceSession(
                trace_id=trace_id,
                status="ended",
                started_at="2026-12-26T22:49:27",
                last_seen="2026-12-26T22:57:50",
                agent_type=agent_type,
                model=session_model,
                cwd=cwd,
            )
        )
        db.commit()
    if run_model is not None:
        sdk_store.upsert_run(
            trace_id,
            status="exited",
            cwd=cwd,
            model=run_model,
            detail="quota reached",
        )


def _seed_conv_db(conv_dir: Path, sid: str) -> None:
    conv_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(conv_dir / f"{sid}.db"))
    try:
        conn.execute(
            "CREATE TABLE steps (idx INTEGER PRIMARY KEY, step_type INTEGER NOT NULL DEFAULT 0, "
            "status INTEGER NOT NULL DEFAULT 3, error_details BLOB, step_payload BLOB)"
        )
        conn.commit()
    finally:
        conn.close()


def _config_calls(record: Path) -> list[tuple[str, str]]:
    if not record.exists():
        return []
    return [
        (m["params"]["configId"], m["params"]["value"])
        for line in record.read_text().splitlines()
        if line.strip()
        for m in [json.loads(line)]
        if m.get("method") == "session/set_config_option"
    ]


def test_resume_inherited_unselectable_model_falls_back_to_agent_run_model(
    tmp_path, tmp_db
):
    sid = "agy-d471-orch"
    conv_dir = tmp_path / "conversations"
    _seed_conv_db(conv_dir, sid)
    _seed_session(
        sid,
        cwd=str(tmp_path),
        session_model="gemini-flash-worker-agy",
        run_model="gemini-pro-orchestrator-neon",
    )
    record = tmp_path / "wire.jsonl"
    provider = AgyProvider(overrides={"transcript_projects_dir": str(conv_dir)})

    handle = launch_run(
        "",
        cwd=str(tmp_path),
        model="gemini-flash-worker-agy",
        resume=sid,
        cmd=[sys.executable, FAKE],
        provider=provider,
        env={
            "FAKE_ACP_RECORD": str(record),
            "FAKE_ACP_RESUME": "1",
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_OPTIONS),
            "FAKE_ACP_OPTIONS_BY_MODEL": json.dumps(OPTIONS_BY_MODEL),
            "FAKE_ACP_REJECT_MODELS": json.dumps(["gemini-flash-worker-agy"]),
        },
    )

    assert handle.trace_id == sid
    assert handle.settings_snapshot()["model"] == "gemini-pro-orchestrator-neon"
    assert _config_calls(record) == [
        ("model", "gemini-flash-worker-agy"),
        ("model", "gemini-pro-orchestrator-neon"),
    ]
    run_row = sdk_store.find_run(sid)
    assert run_row is not None and run_row["model"] == "gemini-pro-orchestrator-neon"


def test_resume_inherited_unselectable_model_falls_back_to_agent_default_without_run_row(
    tmp_path, tmp_db
):
    sid = "agy-d471-cli"
    conv_dir = tmp_path / "conversations"
    _seed_conv_db(conv_dir, sid)
    _seed_session(
        sid,
        cwd=str(tmp_path),
        session_model="gemini-flash-worker-agy",
        run_model=None,
    )
    record = tmp_path / "wire.jsonl"
    provider = AgyProvider(overrides={"transcript_projects_dir": str(conv_dir)})

    handle = launch_run(
        "",
        cwd=str(tmp_path),
        model="gemini-flash-worker-agy",
        resume=sid,
        cmd=[sys.executable, FAKE],
        provider=provider,
        env={
            "FAKE_ACP_RECORD": str(record),
            "FAKE_ACP_RESUME": "1",
            "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_OPTIONS),
            "FAKE_ACP_REJECT_MODELS": json.dumps(["gemini-flash-worker-agy"]),
        },
    )

    assert handle.trace_id == sid
    assert handle.settings_snapshot()["model"] == "gemini-4-neon"
    assert _config_calls(record) == [("model", "gemini-flash-worker-agy")]


def test_resume_explicit_invalid_model_override_still_refuses(tmp_path, tmp_db):
    sid = "agy-d471-override"
    conv_dir = tmp_path / "conversations"
    _seed_conv_db(conv_dir, sid)
    _seed_session(
        sid,
        cwd=str(tmp_path),
        session_model="gemini-4-neon-high",
        run_model="gemini-4-neon",
    )
    provider = AgyProvider(overrides={"transcript_projects_dir": str(conv_dir)})

    with pytest.raises(LaunchRefused, match="refused model 'no-such-model'"):
        launch_run(
            "",
            cwd=str(tmp_path),
            model="no-such-model",
            resume=sid,
            cmd=[sys.executable, FAKE],
            provider=provider,
            env={
                "FAKE_ACP_RESUME": "1",
                "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_OPTIONS),
                "FAKE_ACP_REJECT_MODELS": json.dumps(["no-such-model"]),
            },
        )


def test_fresh_launch_invalid_model_still_refuses(tmp_path, tmp_db):
    provider = AgyProvider(overrides={"transcript_projects_dir": str(tmp_path)})

    with pytest.raises(LaunchRefused, match="refused model 'gemini-flash-worker-agy'"):
        launch_run(
            "hi",
            cwd=str(tmp_path),
            model="gemini-flash-worker-agy",
            cmd=[sys.executable, FAKE],
            provider=provider,
            env={
                "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_OPTIONS),
                "FAKE_ACP_REJECT_MODELS": json.dumps(["gemini-flash-worker-agy"]),
            },
        )


def test_resume_inherited_model_transport_failure_never_falls_back(
    tmp_path, tmp_db, monkeypatch
):
    sid = "agy-d471-eof"
    conv_dir = tmp_path / "conversations"
    _seed_conv_db(conv_dir, sid)
    _seed_session(
        sid,
        cwd=str(tmp_path),
        session_model="gemini-flash-worker-agy",
        run_model="gemini-pro-orchestrator-neon",
    )
    provider = AgyProvider(overrides={"transcript_projects_dir": str(conv_dir)})

    def _boom(self, _session_id, _config_id, _value, timeout=30.0):
        raise AcpError("ACP subprocess exited during session/set_config_option")

    monkeypatch.setattr(AcpClient, "session_set_config_option", _boom)

    with pytest.raises(LaunchRefused, match="ACP subprocess exited"):
        launch_run(
            "",
            cwd=str(tmp_path),
            model="gemini-flash-worker-agy",
            resume=sid,
            cmd=[sys.executable, FAKE],
            provider=provider,
            env={
                "FAKE_ACP_RESUME": "1",
                "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_OPTIONS),
            },
        )


def test_resume_route_recovers_from_unselectable_session_model(
    tmp_path, tmp_db, flask_client, monkeypatch
):
    """End-to-end POST /api/agent-runs matching ResumeSessionBar.vue's payload."""
    sid = "agy-d471-route"
    conv_dir = tmp_path / "conversations"
    _seed_conv_db(conv_dir, sid)
    _seed_session(
        sid,
        cwd=str(tmp_path),
        session_model="gemini-flash-worker-agy",
        run_model="gemini-pro-orchestrator-neon",
    )
    record = tmp_path / "wire-route.jsonl"
    provider = AgyProvider(overrides={"transcript_projects_dir": str(conv_dir)})

    monkeypatch.setattr(settings.agent_sdk, "enabled", True)
    monkeypatch.setattr(
        "web.blueprints.agent_runs.provider_for_trace", lambda _tid: provider
    )
    monkeypatch.setattr(
        provider,
        "channel_launcher",
        lambda: (
            lambda prompt, **kw: launch_run(
                prompt,
                cmd=[sys.executable, FAKE],
                provider=provider,
                env={
                    "FAKE_ACP_RECORD": str(record),
                    "FAKE_ACP_RESUME": "1",
                    "FAKE_ACP_SESSION_EXTRA": json.dumps(AGY_SESSION_OPTIONS),
                    "FAKE_ACP_OPTIONS_BY_MODEL": json.dumps(OPTIONS_BY_MODEL),
                    "FAKE_ACP_REJECT_MODELS": json.dumps(["gemini-flash-worker-agy"]),
                },
                **kw,
            )
        ),
    )

    res = flask_client.post(
        "/api/agent-runs",
        json={
            "resume": sid,
            "cwd": str(tmp_path),
            "model": "gemini-flash-worker-agy",
        },
    )
    assert res.status_code == 200
    body = res.get_json()
    assert body["launched"] is True
    assert body["trace_id"] == sid
    assert body["provider"] == "agy"
    assert _config_calls(record) == [
        ("model", "gemini-flash-worker-agy"),
        ("model", "gemini-pro-orchestrator-neon"),
    ]
