"""ACP helpers for Google Antigravity (`agy`): cached launch options,
cross-workspace resume guard (`trajectory_metadata_blob`), and post-turn
`step_type=17` error detection in `conversations/<id>.db`.
"""

from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path
from urllib.parse import unquote, urlparse

from lib.providers import launch_caps
from lib.trace.agy_transcript import (
    STEP_ERROR_MESSAGE,
    _connect_ro,
    _decode_pb,
    _pb_str,
    _table_exists,
    decode_error_step_text,
)

_EXPORT_PREFIX_RE = re.compile(r"^export\s+")


def _unquote(val: str) -> str:
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
        return val[1:-1]
    return val


def _parse_env_line(line: str) -> tuple[str, str] | None:
    trimmed = line.strip()
    if not trimmed or trimmed.startswith("#") or "\x00" in trimmed:
        return None
    trimmed = _EXPORT_PREFIX_RE.sub("", trimmed)
    if "=" not in trimmed:
        return None
    key, raw_val = trimmed.split("=", 1)
    key = key.strip()
    if not key or any(ch.isspace() for ch in key):
        return None
    return key, _unquote(raw_val.strip())


def read_env_file(env_path: str | Path) -> dict[str, str]:
    """Read `KEY=VALUE` entries from an `agy` `.env` file.

    Returns `{}` when the file is missing or unreadable. Ignores blank lines,
    comments, and malformed entries without executing shell expressions.
    """
    p = Path(env_path)
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    out: dict[str, str] = {}
    for line in text.splitlines():
        parsed = _parse_env_line(line)
        if parsed is not None:
            out[parsed[0]] = parsed[1]
    return out


def _config_option(cache: dict, category: str) -> dict:
    return next(
        (
            opt for opt in cache.get("configOptions") or []
            if isinstance(opt, dict) and opt.get("category") == category
        ),
        {},
    )


_EFFORT_ORDER = (
    "off",
    "none",
    "minimal",
    "extra-low",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
    "ultra",
)
_EFFORT_RANK = {name: i for i, name in enumerate(_EFFORT_ORDER)}


def _order_efforts(efforts: list[str]) -> list[str]:
    return [
        val
        for _idx, val in sorted(
            enumerate(efforts),
            key=lambda item: (_EFFORT_RANK.get(item[1], len(_EFFORT_ORDER)), item[0]),
        )
    ]


def _available_model_ids(cache: dict) -> list[str]:
    available = (cache.get("models") or {}).get("availableModels") or []
    return [
        entry["modelId"]
        for entry in available
        if isinstance(entry, dict)
        and isinstance(entry.get("modelId"), str)
        and entry["modelId"]
    ]


def _match_base_and_effort(
    mid: str, longest_bases: list[str]
) -> tuple[str, str] | None:
    for base in longest_bases:
        prefix = f"{base}-"
        if mid.startswith(prefix):
            suffix = mid[len(prefix):]
            return (base, suffix) if suffix else None
    return None


def _efforts_from_available(
    base_ids: list[str], avail_ids: list[str]
) -> dict[str, list[str]]:
    efforts_by_base: dict[str, list[str]] = {bid: [] for bid in base_ids}
    base_set = set(base_ids)
    longest_bases = sorted(base_set, key=len, reverse=True)
    for mid in avail_ids:
        if mid in base_set:
            continue
        matched = _match_base_and_effort(mid, longest_bases)
        if matched is None:
            continue
        base, suffix = matched
        vals = efforts_by_base[base]
        if suffix not in vals:
            vals.append(suffix)
    return {bid: _order_efforts(vals) for bid, vals in efforts_by_base.items()}


def _default_effort_for(
    mid: str,
    default_model: str,
    efforts: list[str],
    current_default: str,
    current_model_id: str,
) -> str:
    if mid != default_model or not efforts:
        return ""
    if current_default in efforts:
        return current_default
    prefix = f"{mid}-"
    if current_model_id.startswith(prefix):
        candidate = current_model_id[len(prefix):]
        if candidate in efforts:
            return candidate
    return ""


def _model_efforts(
    listed: list[dict], default_model: str, thought: dict, available: list[str]
) -> dict[str, list[str]]:
    levels = [o["value"] for o in launch_caps.option_values(thought.get("options"))]
    if not available:
        if default_model.startswith("gemini-pro-orchestrator"):
            return {}
        return {default_model: levels}
    variants = _efforts_from_available([o["value"] for o in listed], available)
    if not thought:
        return variants
    return {
        base: [level for level in efforts if level in levels]
        for base, efforts in variants.items()
    }


def _build_cached_model_options(
    listed: list[dict],
    default_model: str,
    current_default: str,
    current_model_id: str,
    by_base: dict[str, list[str]],
) -> list[dict]:
    models: list[dict] = []
    for opt in listed:
        mid = opt["value"]
        efforts = by_base.get(mid, [])
        default_effort = _default_effort_for(
            mid, default_model, efforts, current_default, current_model_id
        )
        models.append(
            launch_caps.model_option(
                mid, opt.get("name") or "", efforts, default_effort
            )
        )
    return models


def _cold_models() -> list[dict]:
    # agy 1.6.4 session/new. Leave the account's default unset until discovery.
    standard = ("low", "medium", "high")
    extended = (*standard, "xhigh")
    return [
        launch_caps.model_option("gemini-4-neon", efforts=extended),
        launch_caps.model_option("gemini-4-carbon", efforts=standard),
        launch_caps.model_option("gemini-helium", efforts=extended),
        launch_caps.model_option("gemini-4-hydrogen", efforts=extended),
        launch_caps.model_option("gemini-pro-orchestrator-neon"),
        launch_caps.model_option("gemini-pro-orchestrator"),
        launch_caps.model_option("claude-opus-5-5", efforts=standard),
        launch_caps.model_option("claude-sonnet-5-5", efforts=standard),
    ]


def cached_models_and_default(provider_id: str) -> tuple[list[dict], str]:
    """Read `agy`'s cached ACP options without spawning `agy`.

    `agy`'s `session/new` puts selectable base model slugs in
    `configOptions[category="model"]`, while `thought_level` describes only
    the currently active model and `models.availableModels` lists every
    `<base>-<effort>` variant (or exact `<base>` for models with no effort
    knob). Use the advertised levels as a conservative filter on each
    model's variants. A narrower active selection can hide levels until
    the cache is refreshed.
    """
    cache = launch_caps.read_acp_options(provider_id)
    if not cache:
        return _cold_models(), ""
    model_opt = _config_option(cache, "model")
    listed = launch_caps.option_values(model_opt.get("options"))
    if not listed:
        return launch_caps.acp_models(cache), launch_caps.acp_current_model(cache)
    default_model = str(model_opt.get("currentValue") or "")
    thought_opt = _config_option(cache, "thought_level")
    current_default = str(thought_opt.get("currentValue") or "")
    current_model_id = str((cache.get("models") or {}).get("currentModelId") or "")
    by_base = _model_efforts(listed, default_model, thought_opt, _available_model_ids(cache))
    models = _build_cached_model_options(
        listed,
        default_model,
        current_default,
        current_model_id,
        by_base,
    )
    return models, default_model


def _uri_to_realpath(raw: str) -> str | None:
    text = raw.strip()
    if not text:
        return None
    if text.startswith("file://"):
        parsed = urlparse(text)
        path = unquote(parsed.path or "")
        if not path:
            return None
        return os.path.realpath(path)
    if os.path.isabs(text):
        return os.path.realpath(text)
    return None


def _decode_utf8(raw: object) -> str | None:
    if not isinstance(raw, bytes):
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return text or None


def _raw_workspace_uris(pb: dict) -> list[str]:
    uris = [text for raw in pb.get(7) or () if (text := _decode_utf8(raw))]
    for raw in pb.get(1) or ():
        if not isinstance(raw, bytes):
            continue
        sub = _decode_pb(raw)
        for field_num in (1, 2):
            val = _pb_str(sub, field_num)
            if val:
                uris.append(val)
    return uris


def _extract_workspace_paths(blob: bytes | memoryview) -> set[str]:
    pb = _decode_pb(blob)
    paths = (_uri_to_realpath(uri) for uri in _raw_workspace_uris(pb))
    return {p for p in paths if p}


def read_workspace_paths(db_path: str | Path) -> set[str]:
    """Normalized workspace realpaths recorded in `trajectory_metadata_blob`."""
    p = Path(db_path)
    if not p.is_file():
        return set()
    try:
        conn = _connect_ro(p)
    except sqlite3.Error:
        return set()
    try:
        if not _table_exists(conn, "trajectory_metadata_blob"):
            return set()
        paths: set[str] = set()
        for (blob,) in conn.execute(
            "SELECT data FROM trajectory_metadata_blob WHERE data IS NOT NULL"
        ):
            paths |= _extract_workspace_paths(blob)
        return paths
    except sqlite3.Error:
        return set()
    finally:
        conn.close()


def max_step_idx(db_path: str | Path | None) -> int:
    """Return `MAX(idx)` from `steps`, or `-1` when absent/empty."""
    if not db_path:
        return -1
    p = Path(db_path)
    if not p.is_file():
        return -1
    try:
        conn = _connect_ro(p)
    except sqlite3.Error:
        return -1
    try:
        if not _table_exists(conn, "steps"):
            return -1
        row = conn.execute("SELECT MAX(idx) FROM steps").fetchone()
        if row and isinstance(row[0], int):
            return row[0]
        return -1
    except sqlite3.Error:
        return -1
    finally:
        conn.close()


def trailing_error_step(db_path: str | Path | None, prev_max_idx: int) -> str | None:
    """Return the error message if the last new step (`idx > prev_max_idx`)
    written during a turn has `step_type == 17` (`ERROR_MESSAGE`)."""
    if not db_path:
        return None
    p = Path(db_path)
    if not p.is_file():
        return None
    try:
        conn = _connect_ro(p)
    except sqlite3.Error:
        return None
    try:
        if not _table_exists(conn, "steps"):
            return None
        row = conn.execute(
            "SELECT idx, step_type, error_details, step_payload "
            "FROM steps WHERE idx > ? ORDER BY idx DESC LIMIT 1",
            (prev_max_idx,),
        ).fetchone()
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    if not row or row[1] != STEP_ERROR_MESSAGE:
        return None
    return decode_error_step_text(row[2], row[3])
