import hashlib
import os
import stat
from pathlib import Path

from lib.agent_bridge.roots import session_dir
from lib.agent_codex.change_detail import content_detail
from lib.files.confine import _inside
from lib.files.reader import _git


def _run(root, *args):
    result = _git(root, "--no-lazy-fetch", "--no-replace-objects", *args)
    if result is None or result.returncode:
        raise OSError
    return result.stdout


def _records(data):
    for record in data.split(b"\0"):
        if record:
            meta, path = record.split(b"\t", 1)
            yield os.fsdecode(path), meta.split()


def _head(root):
    ref = _git(root, "rev-parse", "--verify", "--quiet", "HEAD")
    if ref is None or ref.returncode not in (0, 1):
        raise OSError
    if ref.returncode:
        _run(root, "symbolic-ref", "HEAD")
        return {}
    tree = _run(root, "ls-tree", "-rz", ref.stdout.strip().decode(), "--", ".")
    return {path: (mode, oid) for path, (mode, _, oid) in _records(tree)}


def _paths(root, head):
    index = dict(_records(_run(root, "ls-files", "--stage", "-z")))
    others = _run(root, "ls-files", "--others", "--exclude-standard", "-z")
    paths = set(head) | set(index) | set(os.fsdecode(others).split("\0"))
    modules = {p for p, (mode, _) in head.items() if mode == b"160000"}
    modules.update(p for p, fields in index.items() if fields[0] == b"160000")
    for name in sorted(paths):
        if not name or name.endswith("/") or name in modules:
            continue
        if any(str(parent) in modules for parent in Path(name).parents):
            continue
        yield name, name in index


def _regular_path(root, name):
    path = root / name
    if not _inside(path, root) or ".." in path.parts or ".git" in path.parts:
        return None
    current = root
    for part in Path(name).parts:
        current /= part
        if current.is_symlink():
            return None
        if current != path and os.path.lexists(current / ".git"):
            return None
    return path


def _open_file(path):
    flags = os.O_RDONLY | os.O_NOFOLLOW
    parent = os.open(path.anchor, flags | os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=parent)
            os.close(parent)
            parent = child
        fd = os.open(path.name, flags | os.O_NONBLOCK, dir_fd=parent)
    finally:
        os.close(parent)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise OSError
    return os.fdopen(fd, "rb")


def _matches(path, size, oid):
    digest = hashlib.new("sha1" if len(oid) == 40 else "sha256")
    digest.update(f"blob {size}\0".encode())
    with _open_file(path) as src:
        for block in iter(lambda: src.read(65536), b""):
            digest.update(block)
    return digest.hexdigest().encode() == oid


def _operation(path, old, indexed):
    try:
        info = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return "delete" if old else None
    if not stat.S_ISREG(info.st_mode):
        return "delete" if old and stat.S_ISDIR(info.st_mode) else None
    if not old:
        return "add" if indexed else "untracked"
    if not _matches(path, info.st_size, old[1]):
        return "modify"


def _detail(root, path, old, op):
    try:
        before = _run(root, "cat-file", "blob", old[1].decode()) if old else b""
        after = b""
        if op != "delete":
            with _open_file(path) as src:
                after = src.read()
        return content_detail(before, after)
    except OSError:
        return {"state": "missing"}


def _changes(root, trace_id, selected):
    head = _head(root)
    entries = []
    for name, indexed in _paths(root, head):
        key = hashlib.sha256(os.fsencode(f"{trace_id}\0workspace\0{root}\0{name}")).hexdigest()
        if selected is not None and selected != key:
            continue
        path = _regular_path(root, name)
        if path is None:
            continue
        old = head.get(name)
        if old and old[0] == b"120000":
            old = None
        try:
            op = _operation(path, old, indexed)
        except OSError:
            op = "modify" if old else "add" if indexed else "untracked"
        if not op:
            continue
        if selected is not None:
            return {"scope": "workspace", "id": key, **_detail(root, path, old, op)}
        entries.append({"path": name, "op": op, "id": key})
    if selected is None:
        return {"scope": "workspace", "entries": entries, "partial": False}


def session_root(trace_id):
    root = session_dir(trace_id)
    if root and root.is_absolute() and not any(p.is_symlink() for p in (root, *root.parents)):
        return root


def workspace_changes(trace_id: str, selected: str | None) -> dict | None:
    try:
        root = session_root(trace_id)
        if not root:
            return {"reason": "no_cwd"}
        probe = _git(root, "rev-parse", "--is-inside-work-tree")
        if probe is None:
            return {"reason": "unreadable"}
        if probe.returncode and any(os.path.lexists(p / ".git") for p in (root, *root.parents)):
            return {"reason": "unreadable"}
        if probe.stdout.strip() != b"true":
            return {"reason": "not_git"}
        return _changes(root, trace_id, selected)
    except (OSError, ValueError):
        return {"reason": "unreadable"}
