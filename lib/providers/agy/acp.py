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
    _pb_sub,
    _table_exists,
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


def cached_models_and_default(provider_id: str) -> tuple[list[dict], str]:
    """Read `agy`'s cached ACP options without spawning `agy`.

    `agy`'s `session/new` puts selectable base model slugs in
    `configOptions[category="model"]` alongside `thought_level`, whereas
    `models.availableModels` lists pre-suffixed slugs without `_meta` effort
    metadata. Prefer `configOptions` when present so model+effort arming
    matches what `session/set_config_option` accepts.
    """
    cache = launch_caps.read_acp_options(provider_id)
    if not cache:
        return [], ""
    model_opt = _config_option(cache, "model")
    listed = launch_caps.option_values(model_opt.get("options"))
    if listed:
        thought_opt = _config_option(cache, "thought_level")
        efforts = [
            o["value"] for o in launch_caps.option_values(thought_opt.get("options"))
        ]
        default_effort = str(thought_opt.get("currentValue") or "")
        models = [
            launch_caps.model_option(
                o["value"], o.get("name") or "", efforts, default_effort
            )
            for o in listed
        ]
        default_model = str(model_opt.get("currentValue") or "")
        return models, default_model
    return launch_caps.acp_models(cache), launch_caps.acp_current_model(cache)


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


def _decode_error_text(error_details: bytes | None, step_payload: bytes | None) -> str:
    payload_pb = _decode_pb(step_payload)
    f24 = _pb_sub(payload_pb, 24)
    if f24:
        f24_3 = _pb_sub(f24, 3)
        for field_num in (2, 1, 3):
            msg = _pb_str(f24_3, field_num)
            if msg:
                return msg.strip()
        for field_num in (1, 2):
            msg = _pb_str(f24, field_num)
            if msg:
                return msg.strip()
    err_pb = _decode_pb(error_details)
    for field_num in (2, 1, 3):
        msg = _pb_str(err_pb, field_num)
        if msg:
            return msg.strip()
    return "agy error step (step_type=17)"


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
    return _decode_error_text(row[2], row[3])
