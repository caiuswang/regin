"""Reading a provider's `LaunchCapabilities`, and the ACP options cache that
feeds it.

The sheet's menus and the server's validation both read through here, so the
vocabulary offered and the vocabulary enforced are one object (F206 I5).
"""

from __future__ import annotations

import json
from pathlib import Path

from lib.activity_log import get_activity_logger

log = get_activity_logger("agent_acp")


TURN_OPTION_FIELDS = ("service_tier", "reasoning_summary")


def fields_for(caps: dict, mode: str) -> list[str]:
    return list((caps.get("fields") or {}).get(mode) or [])


def any_fields(caps: dict) -> set[str]:
    return {f for names in (caps.get("fields") or {}).values() for f in names}


def model_ids(caps: dict) -> list[str]:
    return [m["id"] for m in caps.get("models") or []]


def effort_union(caps: dict) -> list[str]:
    out: list[str] = []
    for model in caps.get("models") or []:
        for effort in model["efforts"]:
            if effort not in out:
                out.append(effort)
    return out


def effort_refusal(caps: dict, model: str, effort: str) -> str:
    """Why `effort` cannot go out with `model`, or "" when it can (R5).

    A model the provider lists is held to its own set; a custom model only to
    the provider's union, the agent being the final word on it. No model is
    the provider's default model, as the sheet reads it.
    """
    model = model or caps.get("default_model") or ""
    listed = next((m for m in caps.get("models") or [] if m["id"] == model),
                  None)
    if listed is not None:
        if effort in listed["efforts"]:
            return ""
        offered = ", ".join(listed["efforts"]) or "none"
        return (f"effort {effort!r} is not offered for model {model!r} "
                f"(its efforts: {offered})")
    union = effort_union(caps)
    if effort in union:
        return ""
    return (f"unknown effort {effort!r} (offered: "
            f"{', '.join(union) or 'none'})")


def mode_refusal(caps: dict, mode: str) -> str:
    if mode in (caps.get("permission_modes") or []):
        return ""
    return f"unknown permission_mode {mode!r}"


def model_option(model_id: str, label: str = "", efforts=(),
                 default_effort: str = "") -> dict:
    return {"id": model_id, "label": label or model_id,
            "efforts": list(efforts), "default_effort": default_effort or ""}


# ── ACP options cache ──────────────────────────────────────────────


def acp_options_path(provider_id: str) -> Path:
    from lib.settings import settings
    return Path(settings.data_dir) / "acp_options" / f"{provider_id}.json"


def write_acp_options(provider_id: str, result: dict) -> None:
    """Record what `session/new` offered, so the launch options can name the
    agent's real models and efforts without spawning it (I7). A failed write
    costs a stale menu, never the session."""
    if not isinstance(result, dict):
        return
    body = {"configOptions": result.get("configOptions") or [],
            "models": result.get("models") or {}}
    if not body["configOptions"] and not body["models"]:
        return
    path = acp_options_path(provider_id)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(body), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        log.error("acp_options_write_failed", provider=provider_id,
                  exc_info=True)
        return
    log.write("acp_options_cached", provider=provider_id)


def read_acp_options(provider_id: str) -> dict:
    try:
        body = json.loads(acp_options_path(provider_id).read_text(
            encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return body if isinstance(body, dict) else {}


def option_values(options) -> list[dict]:
    """ACP select options, flattening the grouped form."""
    out = []
    for opt in options or []:
        if not isinstance(opt, dict):
            continue
        if "options" in opt:
            out.extend(option_values(opt["options"]))
        elif opt.get("value"):
            out.append(opt)
    return out


def _config_option(cache: dict, category: str) -> dict:
    return next((o for o in cache.get("configOptions") or []
                 if isinstance(o, dict) and o.get("category") == category), {})


def _effort_values(meta_options) -> list[str]:
    values = []
    for opt in meta_options or []:
        value = opt.get("value") if isinstance(opt, dict) else opt
        if isinstance(value, str) and value:
            values.append(value)
    return values


def acp_models(cache: dict) -> list[dict]:
    """`ModelOption`s from a cached `session/new` answer: `models.available
    Models` carries per-model efforts; the `model` config option is the
    fallback list when an agent offers only that."""
    available = (cache.get("models") or {}).get("availableModels") or []
    out = [_available_model(m) for m in available
           if isinstance(m, dict) and m.get("modelId")]
    if out:
        return out
    listed = option_values(_config_option(cache, "model").get("options"))
    return [model_option(o["value"], o.get("name") or "") for o in listed]


def _available_model(entry: dict) -> dict:
    meta = entry.get("_meta") or {}
    return model_option(entry["modelId"], entry.get("name") or "",
                        _effort_values(meta.get("effortOptions")))


def acp_current_model(cache: dict) -> str:
    return ((cache.get("models") or {}).get("currentModelId")
            or _config_option(cache, "model").get("currentValue") or "")
