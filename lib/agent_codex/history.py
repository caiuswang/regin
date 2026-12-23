import hashlib
import json
import re
from pathlib import Path

from lib.agent_codex.change_detail import content_detail, text_detail
from lib.agent_codex.commit_changes import commit_changes, commit_detail, receipts
from lib.providers import build_provider
from lib.trace.codex_transcript import _is_item_model, parent_thread_id


def _valid(value):
    return isinstance(value, str) and bool(value.strip()) and "\0" not in value


def _detail(op, change):
    field = "content" if op in ("add", "delete") else "unified_diff"
    body = change.get(field)
    if not isinstance(body, str):
        return {"state": "missing"}
    if field == "content":
        data = body.encode()
        return content_detail(b"", data) if op == "add" else content_detail(data, b"")
    return _update_detail(op, body)


def _update_detail(op, body):
    if "\0" in body:
        return {"state": "binary"}
    if not body:
        return {"state": "move_only"} if op == "move" else text_detail("")
    hunk = re.search(r"^@@ ", body, re.MULTILINE)
    return text_detail(body[hunk.start():]) if hunk else {"state": "missing"}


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


def _collect_commits(summaries, event, ordinal, patches, selected):
    complete = True
    for prefix, subject in summaries:
        try:
            sha, changes = commit_changes(event["thread_id"], prefix, subject)
        except (OSError, ValueError):
            complete = False
            continue
        if changes:
            complete &= _merge(changes, {**event, "commit": sha}, ordinal, patches, selected)
    return complete


def _collect(payload, thread, ordinal, patches, selected):
    item = payload.get("item")
    if not isinstance(item, dict) or item.get("status") != "completed":
        return True
    if item.get("type") not in ("CommandExecution", "FileChange"):
        return True
    event = {"thread_id": payload.get("thread_id"), "turn_id": payload.get("turn_id"),
             "item_id": item.get("id")}
    if _valid(event["thread_id"]) and event["thread_id"] != thread:
        return True
    return _collect_item(item, event, ordinal, patches, selected)


def _collect_item(item, event, ordinal, patches, selected):
    if item["type"] == "CommandExecution":
        summaries = receipts(item)
        if summaries == []:
            return True
        if not summaries or not all(map(_valid, event.values())):
            return False
        return _collect_commits(summaries, event, ordinal, patches, selected)
    if not all(map(_valid, event.values())):
        return False
    return _merge(item.get("changes"), event, ordinal, patches, selected)


def _merge(changes, event, ordinal, patches, selected):
    if not isinstance(changes, dict) or not changes:
        return False
    complete = True
    for path, change in changes.items():
        entry = _entry(event, path, change)
        if entry is None:
            complete = False
        elif selected is None or selected == entry["id"]:
            patches[entry["id"]] = (ordinal, entry, change if selected else None)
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
    return _scan(records, thread, selected, boundary, partial)


def _scan(records, thread, selected, boundary, partial):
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
            partial |= not _collect(record["payload"], thread, index, patches, selected)
    if not (modern or partial):
        return {"reason": "no_record"}
    return _result(patches, selected, partial)


def _result(patches, selected, partial):
    if selected is None:
        ordered = sorted(patches.values(), key=lambda row: (-row[0], row[1]["path"]))
        return {"scope": "session", "entries": [row[1] for row in ordered], "partial": partial}
    if selected in patches:
        _, entry, change = patches[selected]
        detail = (commit_detail(*change["blobs"]) if "commit" in entry["event"]
                  else _detail(entry["op"], change))
        return {"scope": "session", "id": selected, **detail}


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
