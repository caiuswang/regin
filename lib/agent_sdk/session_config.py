"""One session's settings and when changes take effect.

Each setting carries a capability that is true to the channel holding the
session, never to the launch form:

| channel holding the session          | capability                          |
|--------------------------------------|-------------------------------------|
| provider does not declare the field  | readonly `not_supported`            |
| provider lists no values to offer    | readonly `no_choices`               |
| live run whose channel can set it    | live — applied, then acknowledged   |
| live run accepting turn overrides    | next_turn — queued until turn start |
| live run whose channel cannot        | resume — a draft for the next resume|
| nothing live, resumable              | resume                              |
| a terminal pane regin types into     | readonly `terminal_pane`            |
| nothing live, not resumable          | readonly `not_resumable`            |

Which channel can set what lives on the channel (`LIVE_SETTINGS` on the SDK
runner, the ACP handle and the codex handle), so this table cannot claim a
setter the code does not have. A launch argument is not one.
"""

from __future__ import annotations

from typing import Literal, TypedDict

from lib.agent_sdk import registry
from lib.providers import launch_caps

SETTING_KEYS = ("model", "effort", "permission_mode")

Mode = Literal["live", "next_turn", "resume", "readonly"]


class Setting(TypedDict, total=False):
    key: str
    effective: str | None
    mode: Mode
    choices: list[str]
    pending: str | None
    reason: str


class SessionConfig(TypedDict):
    trace_id: str
    provider: str
    live: bool
    settings: list[Setting]


def _choices(key: str, caps: dict) -> list[str]:
    if key == "permission_mode":
        return list(caps["permission_modes"])
    if key == "effort":
        return launch_caps.effort_union(caps)
    if key == "model":
        return launch_caps.model_ids(caps)
    return list(caps.get("turn_options", {}).get(key, ()))


def _recorded(trace_id: str) -> dict:
    """The model and effort the transcript last recorded for this session,
    plus the permission mode the last regin launch ran it with."""
    from sqlmodel import select

    from lib.agent_sdk import store
    from lib.orm import SessionLocal
    from lib.orm.models.trace import TurnUsage

    with SessionLocal() as db:
        row = db.exec(
            select(TurnUsage.model, TurnUsage.effort_level)
            .where(TurnUsage.trace_id == trace_id)
            .order_by(TurnUsage.turn_index.desc())
        ).first()
    values: dict[str, str | None] = (
        {"model": row[0], "effort": row[1]} if row is not None else {}
    )
    perm = store.recorded_permission_mode(trace_id)
    if perm:
        values["permission_mode"] = perm
    return values


def _offline_reason(trace_id: str) -> str:
    """'' when the session can be resumed, else why no setter reaches it."""
    from lib.agent_sdk import resumable

    if resumable.is_resumable(trace_id):
        return ""
    from lib.agent_bridge import store as bridge_store
    from lib.settings import settings

    if (settings.agent_bridge.enabled
            and bridge_store.get_reachable_pane(trace_id) is not None):
        return "terminal_pane"
    return "not_resumable"


def _setting(key: str, value: str | None, caps: dict, live, offline: str
             ) -> Setting:
    out: Setting = {"key": key, "effective": value or None}
    if key not in launch_caps.fields_for(caps, "sdk"):
        return {**out, "mode": "readonly", "reason": "not_supported"}
    choices = _choices(key, caps)
    if not choices:
        return {**out, "mode": "readonly", "reason": "no_choices"}
    if live is not None and key in live.live:
        return {**out, "mode": "live", "choices": choices}
    next_turn = (live.next_turn or {}) if live is not None else {}
    if key in next_turn:
        return {**out, "mode": "next_turn", "choices": choices,
                "pending": next_turn[key]}
    if live is not None or not offline:
        return {**out, "mode": "resume", "choices": choices}
    return {**out, "mode": "readonly", "reason": offline}


def session_config(trace_id: str) -> SessionConfig:
    from lib.providers.base import provider_for_trace

    provider = provider_for_trace(trace_id)
    caps = provider.launch_capabilities()
    live = registry.live_settings(trace_id)
    values = dict(_recorded(trace_id))
    rec_mode = values.get("permission_mode")
    if rec_mode and launch_caps.mode_refusal(caps, rec_mode):
        values.pop("permission_mode", None)
    if live is not None:
        values.update({k: v for k, v in live.values.items() if v})
    offline = "" if live is not None else _offline_reason(trace_id)
    return {
        "trace_id": trace_id,
        "provider": provider.provider_id,
        "live": live is not None,
        "settings": [_setting(k, values.get(k), caps, live, offline)
                     for k in (*SETTING_KEYS, *caps.get("turn_options", {}))],
    }


class ApplyResult(TypedDict, total=False):
    applied: bool
    detail: str
    warning: str
    config: SessionConfig


def apply(trace_id: str, key: str, value: str) -> ApplyResult:
    """Apply a live setting or schedule its value for the next turn."""
    from lib.agent_sdk.session_restrictions import is_restricted

    if is_restricted(trace_id):
        return {"applied": False, "detail": "历史讨论会话设置不可修改"}
    current = session_config(trace_id)
    setting = next((s for s in current["settings"] if s["key"] == key), None)
    if setting is None:
        raise ValueError(f"unknown setting {key!r}")
    if setting["mode"] not in ("live", "next_turn"):
        return {"applied": False, "config": current,
                "detail": f"{key} cannot change on this session while it runs"}
    if value not in setting["choices"]:
        raise ValueError(f"{value!r} is not an offered {key}")
    applied, detail = registry.apply_setting(trace_id, key, value)
    result: ApplyResult = {"applied": applied, "detail": detail,
                           "config": session_config(trace_id)}
    if applied and key == "permission_mode":
        from lib.settings import settings

        warning = settings.agent_sdk.shadowed_gating(value)
        if warning:
            result["warning"] = warning
    return result
