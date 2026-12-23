import os

import pytest

from lib.orm import SessionLocal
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
