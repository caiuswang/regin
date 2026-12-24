import hashlib
import json
from pathlib import Path

from lib.agent_codex.history_net import session_result
from lib.agent_codex.commit_changes import commit_changes, receipts
from lib.providers import build_provider
from lib.trace.codex_transcript import _is_item_model, parent_thread_id


def _valid(value):
    return isinstance(value, str) and bool(value.strip()) and "\0" not in value


def _entry(event, path, change):
    if not _valid(path) or not isinstance(change, dict):
        return None
    kind = change.get("type")
    if kind not in ("add", "delete", "update"):
        return None
    identity = json.dumps([*event.values(), path]).encode()
    entry = {"id": hashlib.sha256(identity).hexdigest(), "event": event, "path": path,
             "op": "modify" if kind == "update" else kind}
    if kind == "update" and _valid(change.get("move_path")):
        entry.update(op="move", to=change["move_path"])
    return entry


def _collect_commits(summaries, event, ordinal, patches):
    complete = True
    for prefix, subject in summaries:
        try:
            sha, changes = commit_changes(event["thread_id"], prefix, subject)
        except (OSError, ValueError):
            complete = False
            continue
        if changes:
            complete &= _merge(changes, {**event, "commit": sha}, ordinal, patches)
    return complete


def _collect(payload, thread, ordinal, patches):
    item = payload.get("item")
    if not isinstance(item, dict) or item.get("status") != "completed":
        return True
    if item.get("type") not in ("CommandExecution", "FileChange"):
        return True
    event = {"thread_id": payload.get("thread_id"), "turn_id": payload.get("turn_id"),
             "item_id": item.get("id")}
    if _valid(event["thread_id"]) and event["thread_id"] != thread:
        return True
    return _collect_item(item, event, ordinal, patches)


def _collect_item(item, event, ordinal, patches):
    if item["type"] == "CommandExecution":
        summaries = receipts(item)
        if summaries == []:
            return True
        if not summaries or not all(map(_valid, event.values())):
            return False
        return _collect_commits(summaries, event, ordinal, patches)
    if not all(map(_valid, event.values())):
        return False
    return _merge(item.get("changes"), event, ordinal, patches)


def _merge(changes, event, ordinal, patches):
    if not isinstance(changes, dict) or not changes:
        return False
    complete = True
    for path, change in changes.items():
        entry = _entry(event, path, change)
        if entry is None:
            complete = False
        else:
            first, *_ = patches.get(entry["id"], (ordinal,))
            patches[entry["id"]] = (first, entry, change)
    return complete


def _records(stream):
    for line in stream:
        if not line.strip():
            continue
        try:
            record = json.loads(line.decode())
        except (ValueError, RecursionError):
            yield None
            continue
        if isinstance(record, dict) and isinstance(record.get("payload"), dict):
            yield record
        else:
            yield None


def _in_history(record, boundary):
    if not isinstance(boundary, int):
        return True
    ordinal = record.get("ordinal")
    return isinstance(ordinal, int) and ordinal >= boundary


def _read(stream, thread, selected):
    records = _records(stream)
    partial = False
    for record in records:
        if record is None:
            partial = True
        elif record.get("type") == "session_meta":
            meta = record["payload"]
            break
    else:
        return {"reason": "no_record"}
    if meta.get("id") != thread:
        return {"reason": "no_record"}
    boundary = meta.get("subagent_history_start_ordinal") if parent_thread_id(meta) else None
    return _scan(records, thread, selected, boundary, partial, meta.get("cwd"))


def _scan(records, thread, selected, boundary, partial, cwd):
    patches = {}
    modern = False
    for index, record in enumerate(records):
        if record is None:
            partial = True
            continue
        if not _in_history(record, boundary):
            continue
        modern |= _is_item_model([record])
        if record.get("type") == "event_msg" and record["payload"].get("type") == "item_completed":
            partial |= not _collect(record["payload"], thread, index, patches)
    if not (modern or partial):
        return {"reason": "no_record"}
    return session_result(patches.values(), selected, partial, cwd)


def session_changes(thread: str, selected: str | None) -> dict | None:
    provider = build_provider("codex")
    try:
        source = provider.find_session_transcript(thread)
        if not source:
            return {"reason": "no_record"}
        path = Path(source).resolve(strict=True)
        if not path.is_relative_to(provider.transcript_projects_dir().resolve()) or not path.is_file():
            return {"reason": "no_record"}
        with path.open("rb") as stream:
            return _read(stream, thread, selected)
    except FileNotFoundError:
        return {"reason": "no_record"}
    except (OSError, RuntimeError):
        return {"reason": "unreadable"}
    except UnicodeEncodeError:
        return {"scope": "session", "id": selected, "state": "missing"}
