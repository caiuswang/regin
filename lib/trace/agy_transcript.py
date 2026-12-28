"""Parse Google Antigravity (`agy`) SQLite conversation databases into regin's
transcript model.

Each conversation lives at ``~/.gemini/antigravity-cli/conversations/<id>.db``
(SQLite WAL mode) with protobuf-encoded rows in ``steps``, ``executor_metadata``,
and ``gen_metadata``, plus a shared sibling ``conversation_summaries.db`` for
titles and parent/subagent lineage.

All correlation is strictly identity-keyed:
- Turns anchor to ``USER_INPUT`` (`step_type=14`) via ``execution_id`` (`metadata.12`).
- Tool calls (`step_type=132`) join their issuing ``PLANNER_RESPONSE`` (`step_type=15`)
  via ``call_id`` (`metadata.4.1 == payload.20.7[].1`), never by step order.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import struct
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from lib.tokens.token_estimator import estimate_tool_use_tokens
from lib.trace.tool_input_summary import summarize_tool_input
from lib.trace.transcript_models import TranscriptUsage, TurnUsage
from lib.trace.transcript_parsers import _truncate_utf8

_DEFAULT_TEXT_CAP = 50_000
_TOOL_OUTPUT_CAP = 8_000

TOOL_SPAN_PREFIX = "trtool-"

STEP_USER_INPUT = 14
STEP_PLANNER_RESPONSE = 15
STEP_ERROR_MESSAGE = 17
STEP_SYSTEM_MESSAGE = 101
STEP_TOOL_CALL = 132

STATUS_RUNNING = 2
STATUS_DONE = 3
STATUS_CANCELED = 6
STATUS_ERROR = 7

# Offline fallback when neither executor_metadata nor gen_metadata names a model.
MODEL_IDS: dict[int, str] = {
    1532: "gemini-4-neon",
}

_DISPLAY_MODEL_RE = re.compile(
    r"^(?:Gemini\s+(Neon|Carbon|Helium|Hydrogen|Argon)|Orchestrator\s*\((Neon|Carbon)\))"
    r"(?:\s*\((Extra[- ]Low|XHigh|Low|Medium|High)\))?$",
    re.IGNORECASE,
)

_SUBAGENT_CONV_ID_RE = re.compile(r'"conversationId"\s*:\s*"([^"]+)"')


def entry_key(session_id: str, entry_id: str) -> str:
    digest = hashlib.sha1(f"{session_id}\x00{entry_id}".encode("utf-8"))
    return digest.hexdigest()[:13]


def _connect_ro(path: str | Path) -> sqlite3.Connection:
    # External third-party SQLite store (agy's conversations/*.db / summaries.db),
    # never regin's own DB — always open read-only with a short busy timeout so
    # WAL writers in agy are never blocked.
    resolved = Path(path).resolve()
    uri = f"file:{quote(str(resolved), safe='/')}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=0.5)
    conn.execute("PRAGMA busy_timeout = 100")
    return conn


def _read_varint(buf: bytes, pos: int) -> tuple[int, int] | None:
    n = len(buf)
    value = 0
    shift = 0
    while pos < n:
        byte = buf[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return value, pos
        shift += 7
        if shift > 70:
            return None
    return None


def _decode_pb(data: bytes | memoryview | None) -> dict[int, list[int | bytes]]:
    if not data:
        return {}
    buf = bytes(data)
    pos = 0
    n = len(buf)
    fields: dict[int, list[int | bytes]] = {}
    while pos < n:
        tag_res = _read_varint(buf, pos)
        if tag_res is None:
            break
        tag, pos = tag_res
        field_num = tag >> 3
        wire_type = tag & 7
        if field_num == 0:
            break
        val_res = _read_pb_value(buf, pos, wire_type)
        if val_res is None:
            break
        val, pos = val_res
        fields.setdefault(field_num, []).append(val)
    return fields


def _read_pb_value(buf: bytes, pos: int, wire_type: int) -> tuple[int | bytes, int] | None:
    n = len(buf)
    if wire_type == 0:
        return _read_varint(buf, pos)
    if wire_type == 1:
        if pos + 8 > n:
            return None
        return struct.unpack("<Q", buf[pos:pos + 8])[0], pos + 8
    if wire_type == 2:
        len_res = _read_varint(buf, pos)
        if len_res is None:
            return None
        length, pos = len_res
        if pos + length > n:
            return None
        return buf[pos:pos + length], pos + length
    if wire_type == 5:
        if pos + 4 > n:
            return None
        return struct.unpack("<I", buf[pos:pos + 4])[0], pos + 4
    return None


def _pb_int(fields: dict, num: int) -> int | None:
    vals = fields.get(num)
    if not vals:
        return None
    val = vals[0]
    return val if isinstance(val, int) else None


def _pb_bytes(fields: dict, num: int) -> bytes | None:
    vals = fields.get(num)
    if not vals:
        return None
    val = vals[0]
    return val if isinstance(val, bytes) else None


def _pb_str(fields: dict, num: int) -> str | None:
    raw = _pb_bytes(fields, num)
    if raw is None:
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return text if text else None


def _pb_sub(fields: dict, num: int) -> dict[int, list[int | bytes]]:
    raw = _pb_bytes(fields, num)
    return _decode_pb(raw) if raw else {}


def _pb_ts_ns(fields: dict, num: int) -> int | None:
    sub = _pb_sub(fields, num)
    if not sub:
        return None
    seconds = _pb_int(sub, 1)
    if seconds is None:
        return None
    nanos = _pb_int(sub, 2) or 0
    return seconds * 1_000_000_000 + nanos


def _ns_to_iso(ns: int | None) -> str | None:
    if ns is None:
        return None
    try:
        # Emit naive local ISO matching codebuddy/codex parsers: tool_spans,
        # title, and subagent markers flow straight into ingest_session_spans
        # without TZ conversion, and mixing aware UTC with naive local crashes
        # active_work_ms arithmetic.
        return datetime.fromtimestamp(ns / 1_000_000_000).isoformat()
    except (ValueError, OSError, OverflowError):
        return None


def _duration_ms(start_ns: int | None, end_ns: int | None) -> int | None:
    if start_ns is None or end_ns is None:
        return None
    return max(0, int((end_ns - start_ns) // 1_000_000))


def _cap(text: str | None, max_bytes: int | None) -> tuple[str | None, bool]:
    if not text:
        return None, False
    if not max_bytes or max_bytes <= 0:
        return text, False
    return _truncate_utf8(text, max_bytes)


def _parse_json_dict(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _display_name_to_slug(display_name: str | None) -> str | None:
    if not display_name:
        return None
    m = _DISPLAY_MODEL_RE.match(display_name.strip())
    if not m:
        return None
    gemini_fam, orch_fam, tier = m.groups()
    base = (
        f"gemini-4-{gemini_fam.lower()}"
        if gemini_fam
        else f"gemini-pro-orchestrator-{orch_fam.lower()}"
    )
    if not tier:
        return base
    tier_slug = tier.lower().replace(" ", "-")
    return f"{base}-{tier_slug}"


def _normalize_summary_timestamp(raw: object) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return text
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt.isoformat()


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ? LIMIT 1",
        (table,),
    ).fetchone()
    return row is not None


def is_agy_conversation_db(path: str | Path) -> bool:
    """True when `path` is a readable SQLite DB containing a `steps` table."""
    p = Path(path)
    if not p.is_file():
        return False
    try:
        conn = _connect_ro(p)
    except sqlite3.Error:
        return False
    try:
        return _table_exists(conn, "steps")
    except sqlite3.Error:
        return False
    finally:
        conn.close()


def conversation_id_from_db(path: str | Path) -> str | None:
    """Return the conversation ID for an agy conversation DB, or None if not one."""
    p = Path(path)
    if not p.is_file():
        return None
    try:
        conn = _connect_ro(p)
    except sqlite3.Error:
        return None
    try:
        if not _table_exists(conn, "steps"):
            return None
        if _table_exists(conn, "trajectory_meta"):
            row = conn.execute(
                "SELECT cascade_id FROM trajectory_meta WHERE cascade_id IS NOT NULL AND cascade_id != '' LIMIT 1"
            ).fetchone()
            if row and isinstance(row[0], str) and row[0]:
                return row[0]
        return p.stem
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def _open_existing_ro(path: str | Path | None) -> sqlite3.Connection | None:
    if not path:
        return None
    p = Path(path)
    if not p.is_file():
        return None
    try:
        return _connect_ro(p)
    except sqlite3.Error:
        return None


def _summary_dict(row: tuple) -> dict:
    return {
        "conversation_id": row[0],
        "title": (row[1] or "").strip() or None,
        "workspace_uris": row[2] or "",
        "status": row[3] or "",
        "parent_conversation_id": row[4] or "",
        "spawner_conversation_id": row[5] or "",
        "last_modified_time": row[6] or "",
    }


def read_summary_row(
    summaries_db_path: str | Path | None, conversation_id: str
) -> dict | None:
    """Read title/status/lineage from `conversation_summaries.db`, or None."""
    if not conversation_id:
        return None
    conn = _open_existing_ro(summaries_db_path)
    if conn is None:
        return None
    try:
        if not _table_exists(conn, "conversation_summaries"):
            return None
        row = conn.execute(
            "SELECT conversation_id, title, workspace_uris, status, "
            "parent_conversation_id, spawner_conversation_id, last_modified_time "
            "FROM conversation_summaries WHERE conversation_id = ? LIMIT 1",
            (conversation_id,),
        ).fetchone()
        return _summary_dict(row) if row else None
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def _query_ids(conn: sqlite3.Connection, table: str, sql: str, params: tuple) -> list[str]:
    if not _table_exists(conn, table):
        return []
    return [row[0] for row in conn.execute(sql, params) if row and row[0]]


def subagent_parent_ids(summaries_db_path: str | Path) -> list[str]:
    conn = _open_existing_ro(summaries_db_path)
    if conn is None:
        return []
    try:
        parents = _query_ids(
            conn, "conversation_parents",
            "SELECT DISTINCT parent_id FROM conversation_parents", (),
        ) + _query_ids(
            conn, "conversation_summaries",
            "SELECT parent_conversation_id FROM conversation_summaries "
            "UNION SELECT spawner_conversation_id FROM conversation_summaries", (),
        )
        return sorted(set(parents))
    finally:
        conn.close()


def discover_subagent_ids(
    summaries_db_path: str | Path | None, parent_id: str
) -> list[str]:
    """Return child conversation IDs for `parent_id` from `conversation_summaries.db`.

    Checks both `conversation_parents` and `conversation_summaries`
    (`parent_conversation_id` / `spawner_conversation_id`), with zero log grepping.
    """
    if not parent_id:
        return []
    conn = _open_existing_ro(summaries_db_path)
    if conn is None:
        return []
    try:
        raw_ids = _query_ids(
            conn,
            "conversation_parents",
            "SELECT conversation_id FROM conversation_parents WHERE parent_id = ? ORDER BY conversation_id",
            (parent_id,),
        ) + _query_ids(
            conn,
            "conversation_summaries",
            "SELECT conversation_id FROM conversation_summaries "
            "WHERE parent_conversation_id = ? OR spawner_conversation_id = ? "
            "ORDER BY last_modified_time ASC, conversation_id ASC",
            (parent_id, parent_id),
        )
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    return list(dict.fromkeys(cid for cid in raw_ids if cid != parent_id))


def is_subagent_conversation(
    summaries_db_path: str | Path | None, conversation_id: str
) -> bool:
    """True when `conversation_summaries.db` records a parent/spawner for `conversation_id`."""
    if not summaries_db_path or not conversation_id:
        return False
    p = Path(summaries_db_path)
    if not p.is_file():
        return False
    try:
        conn = _connect_ro(p)
    except sqlite3.Error:
        return False
    try:
        if _table_exists(conn, "conversation_parents"):
            row = conn.execute(
                "SELECT 1 FROM conversation_parents WHERE conversation_id = ? AND parent_id != '' LIMIT 1",
                (conversation_id,),
            ).fetchone()
            if row is not None:
                return True
        if _table_exists(conn, "conversation_summaries"):
            row = conn.execute(
                "SELECT 1 FROM conversation_summaries "
                "WHERE conversation_id = ? AND (parent_conversation_id != '' OR spawner_conversation_id != '') LIMIT 1",
                (conversation_id,),
            ).fetchone()
            return row is not None
        return False
    except sqlite3.Error:
        return False
    finally:
        conn.close()


@dataclass
class _ExecRow:
    exec_id: str
    end_step_idx: int | None
    model: str | None
    model_id: int | None


@dataclass
class _ModelIndex:
    exec_rows: dict[str, _ExecRow] = field(default_factory=dict)
    exec_model_by_id: dict[int, str] = field(default_factory=dict)
    gen_model_by_id: dict[int, str] = field(default_factory=dict)
    gen_model_by_exec: dict[str, str] = field(default_factory=dict)

    def resolve(self, exec_id: str | None, model_id: int | None) -> str | None:
        if exec_id:
            er = self.exec_rows.get(exec_id)
            if er and er.model:
                return er.model
            gm = self.gen_model_by_exec.get(exec_id)
            if gm:
                return gm
        if model_id is not None:
            if model_id in self.exec_model_by_id:
                return self.exec_model_by_id[model_id]
            if model_id in self.gen_model_by_id:
                return self.gen_model_by_id[model_id]
            if model_id in MODEL_IDS:
                return MODEL_IDS[model_id]
        return None


def _load_executor_metadata(conn: sqlite3.Connection, index: _ModelIndex) -> None:
    if not _table_exists(conn, "executor_metadata"):
        return
    for (blob,) in conn.execute("SELECT data FROM executor_metadata ORDER BY idx ASC"):
        top = _decode_pb(blob)
        exec_id = _pb_str(top, 9)
        end_step_idx = _pb_int(top, 3)
        f10 = _pb_sub(top, 10)
        f10_1 = _pb_sub(f10, 1)
        model = _pb_str(f10_1, 28) or _pb_str(f10, 28)
        model_id = _pb_int(f10_1, 1)
        if exec_id:
            index.exec_rows[exec_id] = _ExecRow(exec_id, end_step_idx, model, model_id)
        if model_id is not None and model:
            index.exec_model_by_id[model_id] = model


def _load_gen_metadata(conn: sqlite3.Connection, index: _ModelIndex) -> None:
    if not _table_exists(conn, "gen_metadata"):
        return
    for (blob,) in conn.execute("SELECT data FROM gen_metadata ORDER BY idx ASC"):
        top = _decode_pb(blob)
        exec_id = _pb_str(top, 4)
        g1 = _pb_sub(top, 1)
        model_id = _pb_int(g1, 3)
        model = _pb_str(g1, 19) or _display_name_to_slug(_pb_str(g1, 21))
        if model_id is not None and model and model_id not in index.gen_model_by_id:
            index.gen_model_by_id[model_id] = model
        if exec_id and model and exec_id not in index.gen_model_by_exec:
            index.gen_model_by_exec[exec_id] = model


def _load_model_index(conn: sqlite3.Connection) -> _ModelIndex:
    index = _ModelIndex()
    _load_executor_metadata(conn, index)
    _load_gen_metadata(conn, index)
    return index


def _extract_error_text(
    error_blob: bytes | None, payload_fields: dict, fallback: str
) -> str:
    for blob in (error_blob, _pb_bytes(payload_fields, 31)):
        if not blob:
            continue
        parsed = _decode_pb(blob)
        for fnum in (2, 3, 1):
            text = _pb_str(parsed, fnum)
            if text and text.strip():
                return text.strip()
    return fallback


def decode_error_step_text(
    error_blob: bytes | None, step_payload: bytes | None
) -> str:
    """The message an `ERROR_MESSAGE` step carries, in the order agy fills it."""
    f24 = _pb_sub(_decode_pb(step_payload), 24)
    if f24:
        f24_3 = _pb_sub(f24, 3)
        for field_num in (2, 1, 3):
            msg = _pb_str(f24_3, field_num)
            if msg and (text := msg.strip()):
                return text
        for field_num in (1, 2):
            msg = _pb_str(f24, field_num)
            if msg and (text := msg.strip()):
                return text
    err_pb = _decode_pb(error_blob)
    for field_num in (2, 1, 3):
        msg = _pb_str(err_pb, field_num)
        if msg and (text := msg.strip()):
            return text
    return "agy error step (step_type=17)"


def _extract_kv_args(p140: dict) -> dict:
    out: dict[str, object] = {}
    for raw_entry in p140.get(1) or ():
        if not isinstance(raw_entry, bytes):
            continue
        entry = _decode_pb(raw_entry)
        k = _pb_str(entry, 1)
        v = _pb_str(entry, 2)
        if k is not None and v is not None:
            out[k] = v
    return out


def _extract_background_task(payload_fields: dict) -> dict | None:
    p148 = _pb_sub(payload_fields, 148)
    if not p148:
        return None
    task_id = _pb_str(p148, 1)
    log_uri = _pb_str(p148, 2)
    if not task_id and not log_uri:
        return None
    info: dict[str, str] = {}
    if task_id:
        info["task_id"] = task_id
    if log_uri:
        info["log_uri"] = log_uri
    return info


@dataclass
class _PlannerRecord:
    idx: int
    turn_uuid: str
    execution_id: str | None
    prompt_uuid: str | None
    message_id: str | None
    model: str | None
    input_tokens: int
    output_tokens: int
    cache_creation_tokens: int
    cache_read_tokens: int
    reasoning_tokens: int | None
    response_text: str | None
    thinking_text: str | None
    timestamp: str | None
    inference_duration_ms: int | None
    usage_complete: bool = True
    tool_calls: list[dict] = field(default_factory=list)


@dataclass
class _DeclaredCall:
    turn_uuid: str
    execution_id: str | None
    call: dict
    tool_name: str
    tool_input: dict


def _normalize_tool(tool_name: str | None, tool_input: dict) -> tuple[str, dict]:
    from lib.providers.agy import AgyProvider

    canon_name, canon_args = AgyProvider().normalize_tool_call(tool_name, tool_input)
    return canon_name or tool_name or "unknown", canon_args


_STATUS_LABELS = {
    STATUS_DONE: "completed",
    STATUS_CANCELED: "canceled",
    STATUS_ERROR: "error",
}


def _generic_tool_input(canon_args: dict) -> dict:
    summary = summarize_tool_input(canon_args, command_cap=2000)
    if summary:
        return summary
    out: dict[str, object] = {}
    for k, v in canon_args.items():
        if len(out) >= 6:
            break
        if isinstance(v, (str, int, float, bool)) and v != "":
            out[k] = v[:500] if isinstance(v, str) else v
    return out


def _attach_generic_tool_attrs(
    attrs: dict[str, object], canon_args: dict, output_text: str | None
) -> None:
    summary = _generic_tool_input(canon_args)
    if summary:
        attrs["tool_input"] = summary
    if output_text:
        capped, truncated = _truncate_utf8(output_text, _TOOL_OUTPUT_CAP)
        attrs["tool_output"] = capped
        if truncated:
            attrs["output_truncated"] = True


def _raw_tool_response(output_text: str | None, bg_task: dict | None) -> dict[str, object]:
    raw: dict[str, object] = {}
    if output_text:
        raw["output"] = output_text
    if bg_task:
        raw["background_task"] = bg_task
    return raw


def _populate_tool_attrs(
    attrs: dict[str, object],
    canon_name: str,
    canon_args: dict,
    output_text: str | None,
    bg_task: dict | None,
) -> None:
    from hook_manager.handlers.post_tool_builders import _file_path, build_tool_attrs
    from lib.providers.agy import AgyProvider

    fp = _file_path(canon_args)
    if fp:
        attrs["file_path"] = fp
    norm_resp = AgyProvider().normalize_tool_response(
        canon_name, canon_args, _raw_tool_response(output_text, bg_task)
    )
    resp_for_builder = "" if (canon_name.startswith("mcp__") and not norm_resp) else norm_resp
    if not build_tool_attrs(attrs, canon_name, canon_args, resp_for_builder):
        _attach_generic_tool_attrs(attrs, canon_args, output_text)


def _build_tool_span(
    session_id: str,
    call_id: str,
    status: int,
    canon_name: str,
    canon_args: dict,
    *,
    turn_uuid: str | None,
    execution_id: str | None,
    start_iso: str | None,
    end_iso: str | None,
    duration_ms: int,
    output_text: str | None,
    output_uri: str | None,
    error_text: str | None,
    bg_task: dict | None,
) -> dict:
    status_code = "OK" if status == STATUS_DONE else "ERROR"
    status_label = _STATUS_LABELS.get(status, "error")
    attrs: dict[str, object] = {
        "tool_name": canon_name,
        "tool_use_id": call_id,
        "transcript_source": True,
        "status": status_label,
    }
    if turn_uuid:
        attrs["turn_uuid"] = turn_uuid
    if execution_id:
        attrs["source_prompt_id"] = execution_id
    _populate_tool_attrs(attrs, canon_name, canon_args, output_text, bg_task)
    if output_uri:
        attrs["output_uri"] = output_uri
    if bg_task:
        attrs["background_task"] = bg_task
    if status_code == "ERROR":
        attrs["error"] = (error_text or status_label)[:2000]

    return {
        "span_id": f"{TOOL_SPAN_PREFIX}{entry_key(session_id, call_id)}",
        "name": f"tool.{canon_name}",
        "status_code": status_code,
        "start_time": start_iso,
        "end_time": end_iso or start_iso,
        "duration_ms": duration_ms,
        "turn_uuid": turn_uuid,
        "attributes": attrs,
    }


def _is_still_running_header(raw_result: str | None) -> bool:
    if not raw_result:
        return False
    first_line = raw_result.lstrip().splitlines()[0].lower() if raw_result.strip() else ""
    return (
        "content=background command is still running after" in first_line
        or first_line.startswith("background command is still running after")
    )


def _notification_status(summary: str | None, raw_result: str | None = None) -> str:
    low = (summary or "").strip().lower()
    if "notification timeout" in low and not low.endswith("finished"):
        return "running"
    if "canceled" in low or "cancelled" in low:
        return "canceled"
    if "failed" in low:
        return "failed"
    if not low.endswith("finished") and _is_still_running_header(raw_result):
        return "running"
    return "completed"


def _build_task_notification_attrs(
    summary: str | None,
    task_id: str | None,
    raw_result: str | None,
    source_prompt_id: str | None,
) -> dict[str, object]:
    attrs: dict[str, object] = {
        "status": _notification_status(summary, raw_result),
        "transcript_source": True,
    }
    if summary:
        attrs["summary"] = summary
    if task_id:
        attrs["task_id"] = task_id
    if raw_result:
        capped, truncated = _truncate_utf8(raw_result, _TOOL_OUTPUT_CAP)
        attrs["result"] = capped
        if truncated:
            attrs["result_truncated"] = True
    if source_prompt_id:
        attrs["source_prompt_id"] = source_prompt_id
    return attrs


class _AgyScanner:
    def __init__(self, session_id: str, model_index: _ModelIndex) -> None:
        self.session_id = session_id
        self.model_index = model_index
        self.prompts: list[tuple[str, str, str | None, str]] = []
        self.exec_to_prompt: dict[str, str] = {}
        self.exec_to_owner: dict[str, tuple[str, str]] = {}
        self.planners: list[_PlannerRecord] = []
        self.declared_calls: dict[str, _DeclaredCall] = {}
        self.settled_call_ids: set[str] = set()
        self.tool_spans: list[dict] = []
        self.has_running_step = False
        self.latest_exec_id: str | None = None

    def _owning_prompt(self, exec_id: str | None) -> tuple[str | None, str | None]:
        """Return ``(prompt_uuid, source_prompt_id)`` for ``exec_id``.

        Direct ``USER_INPUT`` executions match strictly by ``exec_id`` so an
        abandoned ``USER_INPUT`` never steals a later turn. Continuation
        executions (reactive ``task_notification``, ``agent_message``,
        ``plan_mode_handoff``) carry a fresh ``exec_id`` with no ``USER_INPUT``
        and inherit the latest user prompt's anchor and ``source_prompt_id`` so
        downstream spans never stamp a phantom id that matches no prompt.
        """
        if exec_id and exec_id in self.exec_to_owner:
            return self.exec_to_owner[exec_id]
        if self.prompts:
            owner = (self.prompts[-1][0], self.prompts[-1][3])
            if exec_id:
                self.exec_to_owner[exec_id] = owner
            return owner
        return None, None

    def feed_row(self, row: tuple) -> None:
        idx, step_type, status, meta_blob, error_blob, payload_blob = row
        if status == STATUS_RUNNING:
            self.has_running_step = True
        payload = _decode_pb(payload_blob)
        meta = _decode_pb(meta_blob) if meta_blob else _pb_sub(payload, 5)
        exec_id = _pb_str(meta, 12)
        if exec_id:
            self.latest_exec_id = exec_id
        if step_type == STEP_USER_INPUT:
            self._on_user_input(idx, exec_id, meta, payload)
        elif step_type == STEP_PLANNER_RESPONSE and status != STATUS_RUNNING:
            self._on_planner(idx, exec_id, meta, payload)
        elif step_type == STEP_TOOL_CALL:
            self._on_tool_call(status, exec_id, meta, error_blob, payload)
        elif step_type == STEP_SYSTEM_MESSAGE:
            self._on_system_message(idx, exec_id, meta, payload)
        elif step_type == STEP_ERROR_MESSAGE:
            self._on_error_message(idx, exec_id, meta, error_blob, payload_blob)

    def _on_error_message(
        self,
        idx: int,
        exec_id: str | None,
        meta: dict,
        error_blob: bytes | None,
        payload_blob: bytes | None,
    ) -> None:
        prompt_uuid, _ = self._owning_prompt(exec_id)
        text = decode_error_step_text(error_blob, payload_blob)
        ts = _ns_to_iso(_pb_ts_ns(meta, 1))
        self.tool_spans.append({
            "span_id": f"apierr-{entry_key(self.session_id, f'err-{idx}')}",
            "name": "harness.api_error",
            "status_code": "ERROR",
            "start_time": ts,
            "end_time": ts,
            "duration_ms": 0,
            "turn_uuid": None,
            "parent_id": f"prompt-{prompt_uuid[:13]}" if prompt_uuid else None,
            "attributes": {"label": text, "error": text, "step_idx": idx},
        })

    def _on_user_input(
        self, idx: int, exec_id: str | None, meta: dict, payload: dict
    ) -> None:
        p19 = _pb_sub(payload, 19)
        prompt_uuid = _pb_str(p19, 19) or entry_key(self.session_id, f"prompt-{idx}")
        text = _pb_str(p19, 2) or ""
        ts = _ns_to_iso(_pb_ts_ns(meta, 1))
        prompt_source_id = exec_id or prompt_uuid
        if exec_id:
            self.exec_to_prompt[exec_id] = prompt_uuid
            self.exec_to_owner[exec_id] = (prompt_uuid, prompt_source_id)
        self.prompts.append((prompt_uuid, text, ts, prompt_source_id))

    def _on_system_message(
        self, idx: int, exec_id: str | None, meta: dict, payload: dict
    ) -> None:
        p114 = _pb_sub(payload, 114)
        if _pb_str(p114, 3) != "task_notification":
            return
        summary = _pb_str(_pb_sub(p114, 2), 1)
        task_id = _pb_str(_pb_sub(p114, 4), 3)
        raw_result = _pb_str(p114, 1)
        if not summary and not raw_result:
            return
        prompt_uuid, source_prompt_id = self._owning_prompt(exec_id)
        ts = _ns_to_iso(_pb_ts_ns(meta, 1))
        self.tool_spans.append({
            "span_id": f"tn-{entry_key(self.session_id, f'sys-{idx}')}",
            "name": "task.notification",
            "status_code": "OK",
            "start_time": ts,
            "end_time": ts,
            "duration_ms": 0,
            "turn_uuid": None,
            "parent_id": f"prompt-{prompt_uuid[:13]}" if prompt_uuid else None,
            "attributes": _build_task_notification_attrs(
                summary, task_id, raw_result, source_prompt_id
            ),
        })

    def _on_planner(
        self, idx: int, exec_id: str | None, meta: dict, payload: dict
    ) -> None:
        self._owning_prompt(exec_id)
        record = _build_planner_record(
            self.session_id,
            idx,
            exec_id,
            self.exec_to_prompt.get(exec_id) if exec_id else None,
            self.model_index,
            meta,
            payload,
        )
        p20 = _pb_sub(payload, 20)
        for raw_tc in p20.get(7) or ():
            if isinstance(raw_tc, bytes):
                self._register_declared_call(record, _decode_pb(raw_tc))
        self.planners.append(record)

    def _register_declared_call(self, record: _PlannerRecord, tc: dict) -> None:
        call_id = _pb_str(tc, 1)
        raw_name = _pb_str(tc, 2)
        if not call_id or not raw_name:
            return
        raw_args = _parse_json_dict(_pb_str(tc, 3))
        canon_name, canon_args = _normalize_tool(raw_name, raw_args)
        _, source_prompt_id = self._owning_prompt(record.execution_id)
        call_dict: dict[str, object] = {
            "id": call_id,
            "name": canon_name,
            "is_error": None,
            "output_token_estimate": estimate_tool_use_tokens(canon_name, canon_args),
            "input_token_estimate": None,
            "image_token_estimate": None,
            "source_prompt_id": source_prompt_id,
        }
        record.tool_calls.append(call_dict)
        self.declared_calls[call_id] = _DeclaredCall(
            turn_uuid=record.turn_uuid,
            execution_id=record.execution_id,
            call=call_dict,
            tool_name=canon_name,
            tool_input=canon_args,
        )

    def _on_tool_call(
        self,
        status: int,
        exec_id: str | None,
        meta: dict,
        error_blob: bytes | None,
        payload: dict,
    ) -> None:
        m4 = _pb_sub(meta, 4)
        call_id = _pb_str(m4, 1)
        if not call_id or status not in _STATUS_LABELS:
            return
        self.settled_call_ids.add(call_id)
        declared = self.declared_calls.get(call_id)
        p140 = _pb_sub(payload, 140)
        p140_2 = _pb_sub(p140, 2)
        canon_name, canon_args = self._resolve_tool_identity(m4, p140, declared)
        start_iso, end_iso, dur_ms = _tool_call_times(meta)
        is_error = status != STATUS_DONE
        if declared is not None:
            declared.call["is_error"] = is_error
            declared.call["duration_ms"] = dur_ms

        _, source_prompt_id = self._owning_prompt(
            (declared.execution_id if declared else None) or exec_id
        )
        self.tool_spans.append(
            _build_tool_span(
                self.session_id,
                call_id,
                status,
                canon_name,
                canon_args,
                turn_uuid=declared.turn_uuid if declared else None,
                execution_id=source_prompt_id,
                start_iso=start_iso,
                end_iso=end_iso,
                duration_ms=dur_ms,
                output_text=_pb_str(p140_2, 1),
                output_uri=_pb_str(p140_2, 7),
                error_text=(
                    _extract_error_text(error_blob, payload, _STATUS_LABELS[status])
                    if is_error
                    else None
                ),
                bg_task=_extract_background_task(payload),
            )
        )

    def _resolve_tool_identity(
        self, m4: dict, p140: dict, declared: _DeclaredCall | None
    ) -> tuple[str, dict]:
        raw_name = _pb_str(m4, 2)
        raw_args = _parse_json_dict(_pb_str(m4, 3)) or _extract_kv_args(p140)
        if raw_name:
            return _normalize_tool(raw_name, raw_args)
        if declared is not None:
            return declared.tool_name, declared.tool_input
        return "unknown", raw_args

    def compute_main_turn_open(self) -> bool:
        if self.has_running_step:
            return True
        if self.planners:
            latest = self.planners[-1]
            if any(tc["id"] not in self.settled_call_ids for tc in latest.tool_calls):
                return True
        if self.latest_exec_id:
            exec_row = self.model_index.exec_rows.get(self.latest_exec_id)
            if exec_row is not None and exec_row.end_step_idx is None:
                return True
        return False


def _to_turn_usage(rec: _PlannerRecord, cap: int | None) -> TurnUsage:
    text, text_trunc = _cap(rec.response_text, cap)
    think, think_trunc = _cap(rec.thinking_text, cap)
    return TurnUsage(
        model=rec.model,
        input_tokens=rec.input_tokens,
        output_tokens=rec.output_tokens,
        cache_read_tokens=rec.cache_read_tokens,
        cache_creation_tokens=rec.cache_creation_tokens,
        uuid=rec.turn_uuid,
        timestamp=rec.timestamp,
        message_id=rec.message_id,
        text=text,
        text_truncated=text_trunc,
        thinking_text=think,
        thinking_text_truncated=think_trunc,
        thinking_blocks=1 if rec.thinking_text else 0,
        inference_duration_ms=rec.inference_duration_ms,
        prompt_uuid=rec.prompt_uuid,
        tool_calls=tuple(rec.tool_calls),
        reasoning_tokens=rec.reasoning_tokens,
        usage_complete=rec.usage_complete,
    )


def _latest_model(turns: list[TurnUsage]) -> str | None:
    # Prefer the latest user-prompted turn so internal system-triggered worker
    # executions (e.g. `gemini-flash-worker-agy` under Orchestrator) do not
    # overwrite the session's selectable model.
    for turn in reversed(turns):
        if turn.prompt_uuid and turn.model:
            return turn.model
    for turn in reversed(turns):
        if turn.model:
            return turn.model
    return None


def _prompt_maps(prompts: list[tuple[str, str, str | None, str]]) -> tuple[dict, dict, dict]:
    texts: dict[str, str] = {}
    stamps: dict[str, str] = {}
    ids: dict[str, str] = {}
    for prompt_uuid, text, ts, exec_id in prompts:
        texts[prompt_uuid] = text
        if ts:
            stamps[prompt_uuid] = ts
        ids[prompt_uuid] = exec_id
    return texts, stamps, ids


def _build_planner_record(
    session_id: str,
    idx: int,
    exec_id: str | None,
    prompt_uuid: str | None,
    model_index: _ModelIndex,
    meta: dict,
    payload: dict,
) -> _PlannerRecord:
    u = _pb_sub(meta, 9)
    p20 = _pb_sub(payload, 20)
    message_id = _pb_str(u, 7) or _pb_str(p20, 6)
    model_id = _pb_int(u, 1)
    if model_id is None:
        model_id = _pb_int(meta, 11)
    started_ns, completed_ns, ts = _step_times(meta)
    return _PlannerRecord(
        idx=idx,
        turn_uuid=entry_key(session_id, message_id or f"planner-{idx}"),
        execution_id=exec_id,
        prompt_uuid=prompt_uuid,
        message_id=message_id,
        model=model_index.resolve(exec_id, model_id),
        input_tokens=_pb_int(u, 2) or 0,
        output_tokens=_pb_int(u, 3) or 0,
        cache_creation_tokens=_pb_int(u, 4) or 0,
        cache_read_tokens=_pb_int(u, 5) or 0,
        reasoning_tokens=(_pb_int(u, 9) or 0) if u else None,
        response_text=_pb_str(p20, 1),
        thinking_text=_pb_str(p20, 3),
        timestamp=ts,
        inference_duration_ms=_duration_ms(started_ns, completed_ns),
        usage_complete=bool(u),
    )


def _tool_call_times(meta: dict) -> tuple[str | None, str | None, int]:
    started_ns = _pb_ts_ns(meta, 6) or _pb_ts_ns(meta, 7)
    completed_ns = _pb_ts_ns(meta, 8)
    created_ns = _pb_ts_ns(meta, 1)
    dur_ms = _duration_ms(started_ns, completed_ns) or 0
    return (
        _ns_to_iso(started_ns or created_ns),
        _ns_to_iso(completed_ns or started_ns or created_ns),
        dur_ms,
    )


def _step_times(meta: dict) -> tuple[int | None, int | None, str | None]:
    created_ns = _pb_ts_ns(meta, 1)
    started_ns = _pb_ts_ns(meta, 6) or _pb_ts_ns(meta, 7) or created_ns
    completed_ns = _pb_ts_ns(meta, 8)
    return started_ns, completed_ns, _ns_to_iso(completed_ns or started_ns or created_ns)


def _read_db_snapshot(path: Path) -> tuple[str, _ModelIndex, list[tuple]] | None:
    conn = _open_existing_ro(path)
    if conn is None:
        return None
    try:
        if not _table_exists(conn, "steps"):
            return None
        session_id = _session_id_on_conn(conn, path)
        model_index = _load_model_index(conn)
        rows = conn.execute(
            "SELECT idx, step_type, status, metadata, error_details, step_payload "
            "FROM steps ORDER BY idx ASC"
        ).fetchall()
        return session_id, model_index, rows
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def _usage_totals(turns: list[TurnUsage]) -> dict[str, int]:
    return {
        "input_tokens": sum(t.input_tokens for t in turns),
        "output_tokens": sum(t.output_tokens for t in turns),
        "cache_read_tokens": sum(t.cache_read_tokens for t in turns),
        "cache_creation_tokens": sum(t.cache_creation_tokens for t in turns),
        "peak_context_tokens": max((t.context_used for t in turns), default=0),
    }


def _summary_title_fields(
    summaries_db_path: str | Path, session_id: str
) -> tuple[str | None, str | None]:
    summary = read_summary_row(summaries_db_path, session_id)
    if not summary:
        return None, None
    return summary["title"], _normalize_summary_timestamp(summary["last_modified_time"])


def read_usage_agy(
    path: str | Path,
    *,
    max_text_bytes: int | None = None,
    summaries_db_path: str | Path | None = None,
) -> TranscriptUsage | None:
    """Parse an Antigravity ``conversations/<id>.db`` SQLite DB."""
    p = Path(path)
    snapshot = _read_db_snapshot(p)
    if snapshot is None:
        return None
    session_id, model_index, rows = snapshot
    scanner = _AgyScanner(session_id, model_index)
    for row in rows:
        scanner.feed_row(row)

    cap = _DEFAULT_TEXT_CAP if max_text_bytes is None else max_text_bytes
    turns = [_to_turn_usage(rec, cap) for rec in scanner.planners]
    if not turns and not scanner.prompts:
        return None

    title, title_ts = _summary_title_fields(
        summaries_db_path or (p.parent.parent / "conversation_summaries.db"),
        session_id,
    )
    texts, stamps, ids = _prompt_maps(scanner.prompts)
    return TranscriptUsage(
        turns=turns,
        model=_latest_model(turns),
        **_usage_totals(turns),
        prompt_texts=texts,
        prompt_timestamps=stamps,
        prompt_ids=ids,
        tool_use_to_turn_uuid={cid: d.turn_uuid for cid, d in scanner.declared_calls.items()},
        main_turn_open=scanner.compute_main_turn_open(),
        tool_spans=tuple(scanner.tool_spans),
        title=title,
        title_timestamp=title_ts,
    )


def _session_id_on_conn(conn: sqlite3.Connection, path: Path) -> str:
    if _table_exists(conn, "trajectory_meta"):
        row = conn.execute(
            "SELECT cascade_id FROM trajectory_meta WHERE cascade_id IS NOT NULL AND cascade_id != '' LIMIT 1"
        ).fetchone()
        if row and isinstance(row[0], str) and row[0]:
            return row[0]
    return path.stem


def user_prompts(path: str | Path) -> list[tuple[str, str | None, str | None]]:
    """`(text, timestamp, prompt_uuid)` for every USER_INPUT step, oldest first."""
    p = Path(path)
    if not p.is_file():
        return []
    try:
        conn = _connect_ro(p)
    except sqlite3.Error:
        return []
    try:
        if not _table_exists(conn, "steps"):
            return []
        rows = conn.execute(
            "SELECT idx, metadata, step_payload FROM steps WHERE step_type = ? ORDER BY idx ASC",
            (STEP_USER_INPUT,),
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()

    out: list[tuple[str, str | None, str | None]] = []
    session_id = p.stem
    for idx, meta_blob, payload_blob in rows:
        payload = _decode_pb(payload_blob)
        meta = _decode_pb(meta_blob) if meta_blob else _pb_sub(payload, 5)
        p19 = _pb_sub(payload, 19)
        text = _pb_str(p19, 2)
        if text:
            out.append((text, _ns_to_iso(_pb_ts_ns(meta, 1)), _pb_str(p19, 19) or entry_key(session_id, f"prompt-{idx}")))
    return out


def _opt_str(mapping: dict, *keys: str) -> str | None:
    for key in keys:
        val = mapping.get(key)
        if isinstance(val, str) and val:
            return val
    return None


def _parse_spawn_row(
    meta_blob: bytes | None, payload_blob: bytes | None
) -> tuple[str, tuple[str, str | None, str | None]] | None:
    payload = _decode_pb(payload_blob)
    meta = _decode_pb(meta_blob) if meta_blob else _pb_sub(payload, 5)
    m4 = _pb_sub(meta, 4)
    if _pb_str(m4, 2) != "invoke_subagent":
        return None
    call_id = _pb_str(m4, 1)
    out_text = _pb_str(_pb_sub(_pb_sub(payload, 140), 2), 1) or ""
    match = _SUBAGENT_CONV_ID_RE.search(out_text)
    if not call_id or not match:
        return None
    args = _parse_json_dict(_pb_str(m4, 3))
    return (
        match.group(1),
        (call_id, _opt_str(args, "Role", "role"), _opt_str(args, "Prompt", "prompt")),
    )


def spawn_edges(path: str | Path) -> dict[str, tuple[str, str | None, str | None]]:
    """Map `child_conversation_id -> (call_id, description, prompt)` from
    `invoke_subagent` steps."""
    conn = _open_existing_ro(path)
    if conn is None:
        return {}
    try:
        if not _table_exists(conn, "steps"):
            return {}
        rows = conn.execute(
            "SELECT metadata, step_payload FROM steps WHERE step_type = ? ORDER BY idx ASC",
            (STEP_TOOL_CALL,),
        ).fetchall()
    except sqlite3.Error:
        return {}
    finally:
        conn.close()

    edges: dict[str, tuple[str, str | None, str | None]] = {}
    for meta_blob, payload_blob in rows:
        parsed = _parse_spawn_row(meta_blob, payload_blob)
        if parsed is not None:
            edges[parsed[0]] = parsed[1]
    return edges
