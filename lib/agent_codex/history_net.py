import difflib
import re
from itertools import groupby
from pathlib import PurePosixPath

from lib.agent_codex.change_detail import content_detail, text_detail
from lib.agent_codex.commit_changes import commit_detail, read_blob
from lib.agent_codex.compose_diff import apply_details, compose_details, validate_detail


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


def _path(value, cwd):
    path = PurePosixPath(value)
    if isinstance(cwd, str) and path.is_absolute() and path.is_relative_to(cwd):
        return str(path.relative_to(cwd))
    return str(path)


def _normalized_rows(rows, cwd):
    for order, entry, change in sorted(rows, key=lambda row: row[0]):
        entry = {**entry, "path": _path(entry["path"], cwd)}
        if "to" in entry:
            entry["to"] = _path(entry["to"], cwd)
        yield order, entry, change


def _move_source(group):
    source = None
    for _, entry, change in reversed(group):
        if "blobs" in change:
            break
        if entry["op"] == "move":
            source = entry["path"]
    return source


def _commit_rows(batch, files):
    changes = {row[1]["path"]: row for row in batch}
    for target in list(changes):
        row = changes.get(target)
        if not row or row[1]["op"] != "add":
            continue
        source = _move_source(files.get(target, ()))
        deletion = changes.get(source)
        if deletion and deletion[1]["op"] == "delete":
            order, entry, change = row
            root, _, after = change["blobs"]
            before = deletion[2]["blobs"][1]
            del changes[source]
            changes[target] = (order, {**entry, "op": "modify"}, {"blobs": (root, before, after)})
    return changes.values()


def _file_groups(rows, cwd):
    files = {}
    displaced = []
    batches = groupby(_normalized_rows(rows, cwd), key=lambda row: row[1]["event"].get("commit"))
    for commit, batch in batches:
        for row in _commit_rows(batch, files) if commit else batch:
            _append_row(row, files, displaced)
    return sorted([*displaced, *files.values()], key=lambda group: (-group[-1][0], group[0][1]["path"]))


def _append_row(row, files, displaced):
    order, entry, change = row
    path = entry["path"]
    target = entry.get("to", path)
    if target != path and target in files and files[target][-1][1]["op"] == "delete":
        displaced.append(files.pop(target))
    if target != path and target in files:
        # 目标已有独立的历史，两端各自保留基线；移动事件没有提供整文件内容。
        deleted = {**entry, "op": "delete"}
        deleted.pop("to")
        files.setdefault(path, []).append((order, deleted, {}))
        files[target].append((order, {**deleted, "op": "add", "path": target}, {}))
    else:
        group = files.pop(path, [])
        group.append((order, entry, change))
        files[target] = group



def _net_entry(group):
    first = group[0][1]
    last = group[-1][1]
    final_path = last.get("to", last["path"])
    entry = {"id": first["id"], "path": first["path"]}
    commits = [entry for _, entry, change in group if "blobs" in change]
    event = _source_event(group, commits)
    if event:
        entry["event"] = event
    starts_absent = _starts_absent(first, commits)
    if starts_absent and last["op"] == "delete":
        return None
    if starts_absent:
        entry.update(op="add", path=final_path)
    elif last["op"] == "delete":
        entry["op"] = "delete"
    elif final_path != entry["path"]:
        entry.update(op="move", to=final_path)
    else:
        entry["op"] = "modify"
    return entry


def _source_event(group, commits):
    last = group[-1][1]
    if len(group) == 1 or (len(commits) == 1 and last is commits[0]):
        return last["event"]


def _starts_absent(first, commits):
    if first["op"] == "modify" and commits:
        return commits[0]["op"] == "add"
    return first["op"] == "add"


def _native_steps(group):
    return [dict(_detail(entry["op"], change), op=entry["op"]) for _, entry, change in group]


def _same(detail):
    return detail.get("state") == "text" and not detail["added"] and not detail["removed"]


def _commit_bounds(group):
    first = last = None
    for _, _, change in group:
        if "blobs" in change:
            root, before, after = change["blobs"]
            if last is not None and last != before:
                raise ValueError
            if first is None:
                first = before
            last = after
    return (root, first, last) if first is not None else None


def _overlap(native, commit):
    _, entry, change = commit
    root, before, after = change["blobs"]
    steps = _native_steps(native)
    committed = read_blob(root, after)
    recovered = apply_details(committed, steps, reverse=True)
    if recovered is None:
        return False
    if entry["op"] == "add":
        return True
    baseline = read_blob(root, before)
    if recovered == baseline:
        return True
    native_end = apply_details(baseline, steps)
    return native_end is not None and _edits(baseline, native_end) <= _edits(baseline, committed)


def _edits(before, after):
    old = before.splitlines(keepends=True)
    new = after.splitlines(keepends=True)
    matcher = difflib.SequenceMatcher(None, old, new)
    return {(a, b, tuple(new[c:d])) for tag, a, b, c, d in matcher.get_opcodes() if tag != "equal"}


def _mixed_detail(group, bounds):
    pending = []
    for row in group:
        if "blobs" not in row[2]:
            pending.append(row)
        elif pending:
            if not _overlap(pending, row):
                return {"state": "missing"}
            pending.clear()
    root, before, after = bounds
    if not pending:
        return commit_detail(root, before, after)
    final = apply_details(read_blob(root, after), _native_steps(pending))
    if final is None:
        return {"state": "missing"}
    return content_detail(read_blob(root, before), final)


def _single_detail(row):
    _, entry, change = row
    if "blobs" in change:
        return commit_detail(*change["blobs"])
    detail = _detail(entry["op"], change)
    return validate_detail(detail) if entry["op"] in ("modify", "move") else detail


def _single_result(row, selected):
    _, entry, change = row
    if selected:
        return _single_detail(row)
    if entry["op"] == "modify":
        blobs = change.get("blobs")
        if blobs is None:
            return _single_detail(row)
        if blobs[1] == blobs[2]:
            return text_detail("")


def _listing_detail(group, bounds):
    if bounds is None:
        return compose_details(_native_steps(group))
    if bounds[1] == bounds[2] and all("blobs" in change for _, _, change in group):
        return text_detail("")
    return None


def _group_detail(group, selected, op):
    if len(group) == 1:
        return _single_result(group[0], selected)
    try:
        bounds = _commit_bounds(group)
        detail = _listing_detail(group, bounds)
        if detail is None and _needs_blobs(group, selected, op):
            return _mixed_detail(group, bounds)
        return detail
    except (ValueError, OSError):
        return {"state": "missing"}


def _needs_blobs(group, selected, op):
    if selected:
        return True
    return op == "modify" and any("blobs" not in change for _, _, change in group)


def _empty_modification(entry, detail):
    return entry["op"] == "modify" and detail and _same(detail)


def session_result(rows, selected, partial, cwd):
    entries = []
    for group in _file_groups(rows, cwd):
        entry = _net_entry(group)
        if entry is None or (selected is not None and entry["id"] != selected):
            continue
        detail = _group_detail(group, selected, entry["op"])
        if _empty_modification(entry, detail):
            continue
        if selected:
            if entry["op"] == "move" and _same(detail):
                detail = {"state": "move_only"}
            return {"scope": "session", "id": selected, **detail}
        entries.append(entry)
    if selected is None:
        return {"scope": "session", "entries": entries, "partial": partial}
