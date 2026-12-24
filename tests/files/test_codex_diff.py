import json
import os
from pathlib import Path

import pytest

from lib.orm import SessionLocal
from lib.providers.codex import CodexProvider
from lib.settings import settings
from lib.orm.models.trace import Session
from tests.files.conftest import ADMIN, EDITOR, VIEWER, git


@pytest.fixture
def changes(flask_client, traced_session):
    def register(root, trace="one", spans=(), agent="codex"):
        traced_session(trace, root, spans)
        with SessionLocal() as db:
            row = db.get(Session, trace)
            row.agent_type = agent
            db.commit()

        def fetch(headers=ADMIN, scope="workspace", **params):
            return flask_client.get(f"/api/sessions/{trace}/changes",
                                    query_string={"scope": scope, **params}, headers=headers)
        return fetch
    return register


def details(fetch):
    listing = fetch().json
    assert listing["partial"] is False
    result = {}
    for entry in listing["entries"]:
        assert set(entry) == {"path", "op", "id"}
        item = fetch(id=entry["id"]).json
        assert item.pop("id") == entry["id"]
        assert item.pop("scope") == "workspace"
        result[entry["path"]] = item
    return result


def test_codex_diff_workspace_net(changes, repo):
    _, root = repo
    for name in "abc":
        (root / name).write_text("A\n")
    (root / ".gitignore").write_text("f\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "base")
    for name in "abd":
        (root / name).write_text("B\n")
    git(root, "add", "a", "b", "d")
    (root / "a").write_text("C\n")
    (root / "b").write_text("A\n")
    (root / "c").unlink()
    for name in "ef":
        (root / name).write_text("new\n")
    index = root / ".git/index"
    before = index.read_bytes()
    fetch = changes(root)
    listing = fetch().json
    assert [(e["path"], e["op"]) for e in listing["entries"]] == [
        ("a", "modify"), ("c", "delete"), ("d", "add"), ("e", "untracked")]
    items = details(fetch)
    assert items["a"]["diff"] == "@@ -1 +1 @@\n-A\n+C\n"
    assert items["c"]["diff"].endswith("-A\n")
    assert items["d"]["diff"].endswith("+B\n")
    assert items["e"]["diff"].endswith("+new\n")
    assert fetch().json == listing
    assert index.read_bytes() == before and (root / "a").read_text() == "C\n"
    (root / "a").write_text("A\n")
    assert fetch(id=listing["entries"][0]["id"]).status_code == 404


def test_codex_diff_workspace_states(changes, repo, tmp_path):
    _, root = repo
    sub = root / "sub"
    sub.mkdir()
    (root / "f.py").unlink()
    fetch = changes(sub)
    assert fetch().json == {"scope": "workspace", "entries": [], "partial": False}
    (sub / "file").write_text("old\n")
    git(root, "add", "sub")
    git(root, "commit", "-qm", "sub")
    (sub / "file").write_text("new\n")
    assert details(fetch)["file"]["removed"] == 1
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    get = changes(fresh, "two")
    assert get().json == {"reason": "not_git"}
    git(fresh, "init")
    (fresh / "new").write_text("hello")
    assert details(get)["new"]["added"] == 1
    assert changes(tmp_path / "gone", "gone")().json == {"reason": "no_cwd"}
    (root / ".git/config").write_text("bad config!")
    assert fetch().json == {"reason": "unreadable"}
    (fresh / ".git/index").write_bytes(b"bad")
    assert get().json == {"reason": "unreadable"}


def test_codex_diff_read_scope(changes, repo, tmp_path, flask_client):
    _, root = repo
    outside = tmp_path / "secret"
    outside.write_text("private")
    fetch = changes(root, spans=[("read", "tool.Read", {"file_path": str(outside)})])
    other = changes(root, "two")
    (root / "link").symlink_to(outside)
    (root / "dir").symlink_to(tmp_path)
    os.mkfifo(root / "pipe")
    git(root, "init", "nested")
    (root / "nested/hidden").write_text("hidden")
    (root / "a [*]").write_text("literal\n")
    (root / "f.py").write_text("changed\n")
    (root / ".git/info/attributes").write_text("*.py filter=mark\n")
    for key in ("filter.mark.clean", "core.fsmonitor", "diff.external"):
        git(root, "config", key, "touch marker")
    for headers in (EDITOR, VIEWER):
        assert fetch(headers, path="bad").status_code == 403
        assert fetch(headers, id="x").status_code == 403
    assert changes(root, "three", agent="claude")().status_code == 404
    assert flask_client.get("/api/sessions/unknown/changes", headers=ADMIN).status_code == 404
    for key in ("path", "cwd", "rev", "command", "scope"):
        assert fetch(**{key: str(outside)}).status_code == 400
    items = details(fetch)
    assert list(items) == ["a [*]", "f.py"]
    assert items["a [*]"]["diff"].endswith("+literal\n")
    assert other(id=fetch().json["entries"][0]["id"]).status_code == 404
    assert not (root / "marker").exists()


def test_codex_diff_content_limits(changes, repo, monkeypatch):
    _, root = repo
    (root / "empty").touch()
    (root / "binary").write_bytes(b"a\0b")
    prefix = "@@ -0,0 +1 @@\n+"
    count = 256 * 1024 - len(prefix) - 1
    for extra in range(2):
        (root / str(extra)).write_text("汉" + "x" * (count - 3 + extra) + "\n")
    (root / "controls").write_text("a\fb\u2028c\n")
    (root / "meta").write_text("+++\n---\n")
    (root / "f.py").unlink()
    from lib.agent_codex import workspace
    run = workspace._run

    def missing(base, cmd, *args):
        if cmd == "cat-file":
            raise OSError
        return run(base, cmd, *args)

    monkeypatch.setattr(workspace, "_run", missing)
    items = details(changes(root))
    assert items["empty"] == {"state": "text", "added": 0, "removed": 0, "diff": ""}
    assert items["binary"] == {"state": "binary"}
    assert len(items["0"]["diff"].encode()) == 256 * 1024
    assert items["0"]["added"] == 1 and items["0"]["removed"] == 0
    assert items["1"] == {"state": "too_large"}
    assert items["controls"]["diff"] == "@@ -0,0 +1 @@\n+a\fb\u2028c\n"
    assert items["meta"]["added"] == 2
    assert items["f.py"] == {"state": "missing"}


def test_codex_diff_parent_replaced(changes, repo, tmp_path, monkeypatch):
    from lib.agent_codex import workspace

    _, root = repo
    parent = root / "sub"
    parent.mkdir()
    (parent / "file").write_text("inside")
    (tmp_path / "file").write_text("outside")
    fetch = changes(root)
    key = fetch().json["entries"][0]["id"]
    original = workspace._open_file

    def replace_parent(path):
        parent.rename(root / "saved")
        parent.symlink_to(tmp_path)
        return original(path)

    monkeypatch.setattr(workspace, "_open_file", replace_parent)
    assert fetch(id=key).json == {"scope": "workspace", "id": key, "state": "missing"}


SAMPLE = Path(__file__).parents[1] / "fixtures/codex/item_model.jsonl"
THREAD = "01a19c17-3444-7d70-afb6-220e8e4af5ba"
META = {"type": "session_meta", "payload": {"id": THREAD}}


@pytest.fixture
def history(changes, repo, tmp_path, monkeypatch):
    source = tmp_path / "sessions"
    source.mkdir()
    monkeypatch.setattr(CodexProvider, "transcript_projects_dir", lambda self: source)
    fetch = changes(repo[1], THREAD)
    return source / f"rollout-test-{THREAD}.jsonl", fetch


def completed(turn, content="new", *, thread=THREAD, status="completed", changes=None):
    item = {"type": "FileChange", "status": status, "id": "tool",
            "changes": changes if changes is not None else {"a": {"type": "add", "content": content}}}
    return {"type": "event_msg", "payload": {"type": "item_completed", "thread_id": thread,
                                            "turn_id": turn, "item": item}}


def write_records(path, *records):
    path.write_text("".join(json.dumps(record) + "\n" for record in records))


def committed(output, command="git add . && git commit -m save", **kwargs):
    record = completed("commit", **kwargs)
    record["payload"]["item"].update(type="CommandExecution", command=["/bin/zsh", "-lc", command],
                                     exit_code=0, aggregated_output=output)
    return record


def test_codex_diff_session_commit(history, repo):
    path, fetch = history
    _, root = repo
    (root / "f.py").write_text("mine\n")
    (root / "a b").write_bytes(b"\x00")
    git(root, "add", ".")
    output = git(root, "commit", "-m", "save")
    sha = git(root, "rev-parse", "HEAD").strip()
    event = committed("warning\n" + output, 'set -e\nPATH="bin:$PATH" git commit -m save\ngit status')
    write_records(path, META, event, event)
    listing = fetch(scope="session").json
    assert not listing["partial"]
    binary, edit = listing["entries"]
    assert [(e["path"], e["op"]) for e in (binary, edit)] == [("a b", "add"), ("f.py", "modify")]
    assert edit["event"]["commit"] == sha
    (root / "f.py").write_text("another session\n")
    (root / "other").touch()
    git(root, "add", ".")
    other = git(root, "commit", "-m", "other")
    (root / "other").write_text("dirty")
    write_records(path, META, event, committed(other, thread="foreign"))
    assert fetch(scope="session").json == listing
    diff = fetch(scope="session", id=edit["id"]).json["diff"]
    assert "+mine" in diff and "another" not in diff
    assert fetch(scope="session", id=binary["id"]).json["state"] == "binary"
    write_records(path, META, committed(output, "echo 'git commit'"), committed(output, status="failed"),
                  committed(output, "git commit --dry-run"), committed(output + other),
                  committed(output, "cat <<EOF\ngit commit\nEOF"), dict(event, type="response_item"))
    assert fetch(scope="session").json["entries"] == []
    assert fetch(scope="session", id=edit["id"]).status_code == 404


def test_codex_diff_commit_receipt(history, repo):
    path, fetch = history
    _, root = repo
    (root / "added").touch()
    git(root, "add", ".")
    output = git(root, "commit", "-m", "save")
    skipped = "false && git commit -m save; git log -1 --format='[main %h] %s'"
    for event in [committed(output, skipped), committed(output, "false && git commit -m save && true; git log"),
                  committed(output, "if false; then\ngit commit -m save\nfi\ngit log --shortstat"),
                  committed(output, "if false; then git commit -m save; fi; git log --shortstat"),
                  committed(output, "git commit --porcelain; git log --shortstat"),
                  committed(output, "git commit -q; git log --shortstat"),
                  committed(output, "cat <<EOF\na\nEOF\ngit commit"),
                  committed("", "git commit -qm save"),
                  committed(output, "git commit -m unrelated")]:
        write_records(path, META, event)
        assert fetch(scope="session").json == {"scope": "session", "entries": [], "partial": True}
    write_records(path, META, committed(output, "git commit -m \"$(cat <<'EOF'\nsave\nEOF\n)\""))
    assert [e["path"] for e in fetch(scope="session").json["entries"]] == ["added"]


def test_codex_diff_checked_commit_workflow(history, repo, monkeypatch):
    monkeypatch.setattr(settings, "project_root", Path("/repo"))
    path, fetch = history
    root = repo[1]
    (root / "added").write_text("from commit\n")
    git(root, "add", "--", "added")
    output = git(root, "commit", "-m", "保存改动")
    sha = git(root, "rev-parse", "HEAD").strip()
    command = (
        "/repo/.venv/bin/python /repo/cli/regin.py gate recall-ran --session 0123-abcd\n"
        "git diff --check\ngit add -- added\n"
        "git diff --cached --check && git commit -m '保存改动'\n"
        "git -C /repo merge --no-edit feature/2\n"
        "git -C /repo merge-base --is-ancestor feature/2 master && git rev-parse --short master"
    )
    (root / "added").write_text("later\n")
    write_records(path, META, committed(output + "Fast-forward\n" + sha[:8], command))
    listing = fetch(scope="session").json
    entry, = listing["entries"]
    assert not listing["partial"] and (entry["path"], entry["event"]["commit"]) == ("added", sha)
    assert fetch(scope="session", id=entry["id"]).json["diff"].endswith("+from commit\n")
    for script, receipt in [
        (command + "\ngit log --shortstat", output), (command.replace("保存改动", "别的标题"), output),
        (command.replace("git diff --cached --check", "false"), output), (command, output + output),
        (command, "Fast-forward\n" + sha[:8]),
        (command.replace("/repo/", "/unrelated/").replace(
            "git diff --cached --check", "git merge-base --is-ancestor missing HEAD"), output),
    ]:
        write_records(path, META, committed(receipt, script))
        assert fetch(scope="session").json == {"scope": "session", "entries": [], "partial": True}


def test_codex_diff_commit_boundary(changes, repo, tmp_path, monkeypatch):
    _, root = repo
    sub = root / "sub"
    sub.mkdir()
    (sub / "file").write_text("inside")
    (sub / "link").symlink_to("../f.py")
    (root / "f.py").unlink()
    git(root, "add", ".")
    output = git(root, "commit", "-m", "save")
    monkeypatch.setattr(CodexProvider, "transcript_projects_dir", lambda self: tmp_path)
    path = tmp_path / f"rollout-test-{THREAD}.jsonl"
    fetch = changes(sub, THREAD)
    write_records(path, META, completed("native"), committed(output))
    listing = fetch(scope="session").json
    assert [e["path"] for e in listing["entries"]] == ["file", "a"]
    for stale in ("[main deadbeef] save", output.replace("save", "wrong")):
        write_records(path, META, completed("native"), committed(stale))
        result = fetch(scope="session").json
        assert result["partial"] and result["entries"] == listing["entries"][1:]


def write_child_rollout(path):
    meta = {"type": "session_meta", "payload": {"id": THREAD, "parent_thread_id": "parent",
                                               "subagent_history_start_ordinal": 2}}
    start = completed("started")
    start["payload"]["type"] = "item_started"
    events = [completed("inherited"), start, completed("first", "old"),
              dict(completed("mirror"), type="response_item"), completed("other", thread="x"),
              *(completed(s, status=s) for s in ("failed", "declined", "inProgress", "interrupted")),
              completed("first", "corrected"),
              completed("second", changes={"a": {"type": "update",
                        "unified_diff": "@@ -1 +1 @@\n-corrected\n\\ No newline at end of file\n+new\n"}})]
    write_records(path, meta, *(dict(e, ordinal=i) for i, e in enumerate(events, 1)))


def test_codex_diff_completed_only(history, repo):
    path, fetch = history
    write_child_rollout(path)
    listing = fetch(scope="session").json
    assert listing["partial"] is False
    entry, = listing["entries"]
    assert entry["op"] == "add" and "event" not in entry
    root = repo[1]
    (root / "a").write_text("other")
    git(root, "add", "a")
    git(root, "commit", "-qm", "save")
    assert fetch(scope="session").json == listing
    assert fetch(id=entry["id"]).status_code == 404
    detail = fetch(scope="session", id=entry["id"]).json
    assert detail["id"] == entry["id"] and detail["scope"] == "session"
    assert detail["diff"] == "@@ -0,0 +1 @@\n+new\n"


def test_codex_diff_patch_kinds(history):
    path, fetch = history
    diff = "@@ -1 +1 @@\n-old\n+new\n"
    patch = completed("more", changes={
        "z": {"type": "update", "move_path": "target", "unified_diff": diff},
        "d": {"type": "delete", "content": "gone\n"},
        "m": {"type": "update", "move_path": "dest", "unified_diff": ""},
        "u": {"type": "update", "unified_diff": "--- a\n+++ b\n" + diff},
        "x": {"type": "add"}, "y": {"type": "add", "content": "a\0b"},
        "w": {"type": "update", "unified_diff": diff + "+" * 262144}})
    path.write_text(SAMPLE.read_text() + "\n" + json.dumps(patch))
    entries = fetch(scope="session").json["entries"]
    assert [(e["path"], e["op"], e.get("to")) for e in entries] == [
        ("d", "delete", None), ("m", "move", "dest"), ("u", "modify", None),
        ("w", "modify", None), ("x", "add", None), ("y", "add", None),
        ("z", "move", "target"), ("b.txt", "add", None)]
    assert all(set(e) <= {"id", "path", "op", "event", "to"} for e in entries)
    items = {e["path"]: fetch(scope="session", id=e["id"]).json for e in entries}
    assert items["b.txt"]["diff"].endswith("+bye\n")
    assert items["d"]["diff"].endswith("-gone\n")
    for name in ("u", "z"):
        item = items[name]
        assert item["diff"] == diff and item["added"] == item["removed"] == 1
    for name, state in zip("mwxy", ("move_only", "too_large", "missing", "binary")):
        assert items[name]["state"] == state and "added" not in items[name]


def test_codex_diff_history_gaps(history, tmp_path):
    path, fetch = history
    unavailable = {"reason": "no_record"}
    assert fetch(scope="session").json == unavailable
    outside = tmp_path / "outside"
    write_records(outside, META, completed("other"))
    path.symlink_to(outside)
    assert fetch(scope="session").json == unavailable
    path.unlink()
    write_records(path, {"type": "session_meta", "payload": {"id": "other"}}, completed("a"))
    assert fetch(scope="session").json == unavailable
    write_records(path, META, {"type": "response_item", "payload": {"type": "function_call"}})
    assert fetch(scope="session").json == unavailable
    write_records(path, META, completed("a", status="failed"))
    assert fetch(scope="session").json == {"scope": "session", "entries": [], "partial": False}
    write_records(path, META, completed("a"), completed(""), completed("b", changes={"": {}}))
    broken = fetch(scope="session").json
    assert broken["partial"] and len(broken["entries"]) == 1
    write_records(path, META, completed("a"))
    tail = json.dumps(completed("b", changes={"b": {"type": "add", "content": "second"}}))
    with path.open("a") as stream:
        stream.write(tail[:42])
    assert fetch(scope="session").json == broken
    with path.open("a") as stream:
        stream.write(tail[42:])
    refreshed = fetch(scope="session").json
    assert not refreshed["partial"] and len(refreshed["entries"]) == 2
    write_records(path, META, completed("b"))
    assert fetch(scope="session", id=broken["entries"][0]["id"]).status_code == 404


def update(turn, name, old, new, to=None):
    change = {"type": "update", "unified_diff": f"@@ -1 +1 @@\n-{old}\n+{new}\n"}
    if to:
        change["move_path"] = to
    return completed(turn, changes={name: change})


def test_codex_diff_session_net(history):
    path, fetch = history
    meta = {"type": "session_meta", "payload": {"id": THREAD, "cwd": "/old/tree"}}
    first = update("one", "/old/tree/src/f", "A", "B")
    second = update("two", "src/f", "B", "C")
    write_records(path, meta, first, second, first)
    entry, = fetch(scope="session").json["entries"]
    assert entry["path"] == "src/f" and "event" not in entry
    assert fetch(scope="session", id=entry["id"]).json["diff"] == "@@ -1 +1 @@\n-A\n+C\n"
    write_records(path, meta, first, second, update("three", "src/f", "C", "A"))
    assert fetch(scope="session").json["entries"] == []
    assert fetch(scope="session", id=entry["id"]).status_code == 404
    write_records(path, meta, first, update("two", "src/f", "other", "C"))
    assert fetch(scope="session", id=entry["id"]).json["state"] == "missing"
    write_records(path, meta, first, update("two", "src/f", "B", "C", "src/g"),
                  update("three", "/old/tree/src/g", "C", "D"))
    moved, = fetch(scope="session").json["entries"]
    assert (moved["op"], moved["path"], moved["to"]) == ("move", "src/f", "src/g")
    assert fetch(scope="session", id=moved["id"]).json["diff"] == "@@ -1 +1 @@\n-A\n+D\n"


def test_codex_diff_commit_net(history, repo):
    path, fetch = history
    _, root = repo
    file = root / "f.py"
    initial = file.read_text()
    file.write_text("next\n")
    git(root, "add", ".")
    first = committed(git(root, "commit", "-m", "save"))
    file.write_text("final\n")
    git(root, "add", ".")
    second = committed(git(root, "commit", "-m", "save"))
    native = update("edit", "f.py", "next", "final")
    write_records(path, META, first, native, second, update("tail", "f.py", "final", "last"))
    entry, = fetch(scope="session").json["entries"]
    detail = fetch(scope="session", id=entry["id"]).json
    assert "-" + initial in detail["diff"] and "+last" in detail["diff"]
    assert "next" not in detail["diff"] and "final" not in detail["diff"]
    write_records(path, META, first, update("wrong", "f.py", "next", "uncommitted"), second)
    assert fetch(scope="session", id=entry["id"]).json["state"] == "missing"


def test_codex_diff_move_into_deleted(history):
    path, fetch = history
    write_records(path, META, completed("one", changes={"b": {"type": "delete", "content": "old target"}}),
                  update("two", "a", "before", "after", "b"))
    moved, deleted = fetch(scope="session").json["entries"]
    assert (moved["path"], moved["to"], moved["op"]) == ("a", "b", "move")
    assert (deleted["path"], deleted["op"]) == ("b", "delete")
    assert "-old target" in fetch(scope="session", id=deleted["id"]).json["diff"]
    assert "+after" in fetch(scope="session", id=moved["id"]).json["diff"]


def test_codex_diff_undo_commit(history, repo):
    path, fetch = history
    _, root = repo
    file = root / "f.py"
    initial = file.read_text().strip()
    file.write_text("next\n")
    git(root, "add", ".")
    first = committed(git(root, "commit", "-m", "save"))
    write_records(path, META, first)
    entry, = fetch(scope="session").json["entries"]
    write_records(path, META, first, update("undo", "f.py", "next", initial))
    assert fetch(scope="session").json["entries"] == []
    assert fetch(scope="session", id=entry["id"]).status_code == 404


def test_codex_diff_empty_update(history):
    path, fetch = history
    write_records(path, META, update("edit", "a", "first", "second"))
    entry, = fetch(scope="session").json["entries"]
    write_records(path, META, completed("edit", changes={"a": {"type": "update", "unified_diff": ""}}))
    assert fetch(scope="session").json["entries"] == []
    assert fetch(scope="session", id=entry["id"]).status_code == 404


@pytest.mark.parametrize("with_edit", [False, True])
def test_codex_diff_committed_move(history, repo, with_edit):
    path, fetch = history
    _, root = repo
    initial = (root / "f.py").read_text().strip()
    (root / "f.py").rename(root / "moved.py")
    moves = [completed("first", changes={"f.py": {
        "type": "update", "move_path": "moved.py", "unified_diff": "",
    }})]
    destination = "moved.py"
    if with_edit:
        destination = "final.py"
        (root / "moved.py").rename(root / destination)
        (root / destination).write_text("edited\n")
        moves.append(update("second", "moved.py", initial, "edited", destination))
    git(root, "add", ".")
    commit = committed(git(root, "commit", "-m", "save"))
    write_records(path, META, *moves, commit)
    entry, = fetch(scope="session").json["entries"]
    assert (entry["op"], entry["path"], entry["to"]) == ("move", "f.py", destination)
    assert entry["event"]["commit"] == git(root, "rev-parse", "HEAD").strip()
    detail = fetch(scope="session", id=entry["id"]).json
    if with_edit:
        assert detail["diff"] == f"@@ -1 +1 @@\n-{initial}\n+edited\n"
    else:
        assert detail["state"] == "move_only"
