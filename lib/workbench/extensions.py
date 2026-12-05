"""Workbench extensions: where they are found, whether their code may run,
and where they are switched on.

Two locations. `<data_dir>/extensions/<id>/` is the user location: an admin
put the folder there, so it starts trusted. `<repo>/.regin/extensions/<id>/`
in every registered repo is the repo location: it starts discovered, and its
code is served only while its fingerprint equals the one an admin trusted
(`extension_trust`). Trust and enablement are orthogonal: enablement is a
`workbench_extensions` row per project, or a global (`project_id IS NULL`) row.

Ids are unique across locations. The user copy wins a collision, then repos
in registration order; every losing copy is `invalid`.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

from sqlmodel import select

from lib.activity_log import get_activity_logger
from lib.orm import SessionLocal
from lib.orm.models.sync import Repo
from lib.orm.models.workbench import WorkbenchExtension
from lib.settings import settings
from lib.workbench import extension_trust, manifest as mf
from lib.workbench.core import Contribution

log = get_activity_logger("workbench")

TRUSTED, DISCOVERED, INVALID = "trusted", "discovered", "invalid"
USER, REPO = "user", "repo"
REPO_SUBDIR = Path(".regin") / "extensions"
# After every core surface (core orders run 10…140) unless the manifest says.
DEFAULT_ORDER = 1000

# Non-code files are data (unfingerprinted), served only as inert types:
# nothing here can execute when a browser opens it.
_SERVED_SUFFIXES = extension_trust.CODE_SUFFIXES | frozenset({
    ".json", ".md", ".yaml", ".yml",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".woff", ".woff2"})


class ExtensionError(ValueError):
    status = 400


class ExtensionNotFound(ExtensionError):
    status = 404


class ExtensionForbidden(ExtensionError):
    status = 403


class ExtensionConflict(ExtensionError):
    status = 409


@dataclass
class Extension:
    id: str
    location: str
    root: Path
    manifest: Optional[mf.Manifest] = None
    error: Optional[str] = None
    repo: Optional[str] = None
    repo_path: Optional[str] = None
    fingerprint: Optional[str] = None
    state: str = INVALID
    code_changed: bool = False


def user_dir() -> Path:
    return Path(settings.data_dir) / "extensions"


def _folders(parent: Path) -> Iterator[Path]:
    try:
        children = sorted(parent.iterdir())
    except OSError:
        return
    for child in children:
        if child.is_dir() and not child.name.startswith("."):
            yield child


def _parse(ext: Extension) -> None:
    try:
        text = (ext.root / mf.MANIFEST_FILE).read_text()
    except OSError:
        ext.error = f"no {mf.MANIFEST_FILE}"
        return
    try:
        ext.manifest = mf.load(text)
    except mf.ManifestError as exc:
        ext.error = str(exc)
        return
    if ext.manifest.id != ext.root.name:
        ext.error = (f"folder {ext.root.name!r} does not match manifest id "
                     f"{ext.manifest.id!r}")
        ext.manifest = None


def _trust_state(ext: Extension) -> None:
    if ext.manifest is None:
        return
    ext.fingerprint = extension_trust.fingerprint(ext.root, ext.manifest.entry)
    if ext.location == USER:
        ext.state = TRUSTED
        return
    approved = extension_trust.trusted_fingerprint(ext.repo_path, ext.id)
    ext.state = TRUSTED if approved == ext.fingerprint else DISCOVERED
    ext.code_changed = approved is not None and approved != ext.fingerprint


def _candidates() -> Iterator[Extension]:
    for root in _folders(user_dir()):
        yield Extension(id=root.name, location=USER, root=root)
    with SessionLocal() as session:
        repos = session.exec(select(Repo).order_by(Repo.id)).all()
    for repo in repos:
        for root in _folders(Path(repo.path).expanduser() / REPO_SUBDIR):
            yield Extension(id=root.name, location=REPO, root=root,
                            repo=repo.name, repo_path=repo.path)


def _where(ext: Extension) -> str:
    return "the user location" if ext.location == USER else f"repo {ext.repo}"


def discover() -> list[Extension]:
    """Every extension folder in both locations, each with its trust state."""
    found: list[Extension] = []
    owners: dict[str, Extension] = {}
    for ext in _candidates():
        _parse(ext)
        owner = owners.get(ext.id)
        if ext.manifest is not None and owner is not None:
            ext.manifest = None
            ext.error = f"id {ext.id!r} is already provided by {_where(owner)}"
        elif ext.manifest is not None:
            owners[ext.id] = ext
        _trust_state(ext)
        found.append(ext)
    return found


def find(ext_id: str, repo: Optional[str] = None) -> Extension:
    """The valid extension with this id (in `repo`, when named)."""
    for ext in discover():
        if ext.id == ext_id and ext.state != INVALID and (
                repo is None or ext.repo == repo):
            return ext
    where = f" in repo {repo}" if repo else ""
    raise ExtensionNotFound(f"no valid extension {ext_id!r}{where}")


# ── Trust ──────────────────────────────────────────────────────────────


def trust(ext_id: str, repo: Optional[str] = None,
          seen: Optional[str] = None) -> Extension:
    """Record the current code as trusted. `seen` is the fingerprint (or its
    listed prefix) the admin reviewed; code that moved since is refused rather
    than approved unseen."""
    ext = find(ext_id, repo)
    if ext.location == USER:
        raise ExtensionError(
            f"{ext_id!r} is in the user location and is trusted by being there")
    if seen is not None and not (seen and ext.fingerprint.startswith(seen)):
        raise ExtensionConflict(
            f"{ext_id!r} code changed since it was listed "
            f"(now {ext.fingerprint[:12]}); review it again")
    extension_trust.trust(ext.repo_path, ext.id, ext.fingerprint)
    return find(ext_id, repo)


def untrust(ext_id: str, repo: Optional[str] = None) -> Extension:
    ext = find(ext_id, repo)
    if ext.location == USER:
        raise ExtensionError(f"{ext_id!r} is in the user location; remove "
                             "the folder to stop trusting it")
    extension_trust.untrust(ext.repo_path, ext.id)
    return find(ext_id, repo)


# ── Enablement ─────────────────────────────────────────────────────────


def _scope(ext_id: str, project_id: Optional[int]):
    where = WorkbenchExtension.extension_id == ext_id
    return where & (WorkbenchExtension.project_id.is_(None) if project_id is None
                    else WorkbenchExtension.project_id == project_id)


def require_project(project_id: Optional[int]) -> None:
    if project_id is None:
        return
    with SessionLocal() as session:
        if session.get(Repo, project_id) is None:
            raise ExtensionNotFound(f"unknown project: {project_id}")


def set_enabled(ext_id: str, project_id: Optional[int], enabled: bool) -> None:
    """Switch `ext_id` on or off for one project, or for all (None)."""
    if not mf.EXTENSION_ID_RE.match(ext_id):
        raise ExtensionError(f"not an extension id: {ext_id!r}")
    require_project(project_id)
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    with SessionLocal() as session:
        row = session.exec(select(WorkbenchExtension).where(
            _scope(ext_id, project_id))).first()
        row = row or WorkbenchExtension(extension_id=ext_id,
                                        project_id=project_id)
        row.enabled = enabled
        row.updated_at = now
        session.add(row)
        session.commit()
    log.write("extension_enabled" if enabled else "extension_disabled",
              extension_id=ext_id, project_id=project_id)


def enablement(ext_id: str) -> list[dict]:
    with SessionLocal() as session:
        rows = session.exec(select(WorkbenchExtension).where(
            WorkbenchExtension.extension_id == ext_id)).all()
    return sorted(({"project_id": r.project_id, "enabled": r.enabled}
                   for r in rows),
                  key=lambda r: (r["project_id"] is not None,
                                 r["project_id"] or 0))


def effective_enabled(ext_id: str, project_id: Optional[int]) -> bool:
    """P's row if it has one, else the global row, else off."""
    rows = {r["project_id"]: r["enabled"] for r in enablement(ext_id)}
    if project_id in rows:
        return rows[project_id]
    return rows.get(None, False)


def renders(ext: Extension, project_id: Optional[int]) -> bool:
    """R1 for an extension's code contributions, before `?safe=1` and the
    layout's `hidden` are applied: trusted and effectively enabled."""
    return ext.state == TRUSTED and effective_enabled(ext.id, project_id)


def rendering_surfaces(project_id: Optional[int]) -> list[Contribution]:
    """Every surface an extension that renders on `project_id` declares (R1,
    before `?safe=1` and the layout's `hidden`)."""
    out = []
    for e in discover():
        if e.manifest is None or not renders(e, project_id):
            continue
        for s in e.manifest.contributes.get("surfaces", []):
            out.append(Contribution(
                id=f"{e.id}.{s['key']}", slot=s["slot"],
                default_order=s.get("default_order", DEFAULT_ORDER)))
    return out


# ── Files ──────────────────────────────────────────────────────────────


def code_file(ext_id: str, rel: str) -> Path:
    """The file to serve, or an `ExtensionError` with its HTTP status (I2)."""
    ext = find(ext_id)
    if ext.state != TRUSTED:
        raise ExtensionForbidden(f"extension {ext_id!r} is not trusted")
    try:
        rel = mf.relative_file(rel, "path")
    except mf.ManifestError as exc:
        raise ExtensionNotFound(str(exc)) from exc
    root = ext.root.resolve()
    path = (root / rel).resolve()
    # Resolved, so a symlink out of the folder or into a dot-directory (which
    # the fingerprint skips) is refused like a missing file.
    if (not path.is_relative_to(root)
            or extension_trust.is_hidden(path.relative_to(root))
            or not path.is_file()
            or path.suffix.lower() not in _SERVED_SUFFIXES):
        raise ExtensionNotFound(f"no file {rel!r} in extension {ext_id!r}")
    return path


# ── Install ────────────────────────────────────────────────────────────


def _is_git_url(source: str) -> bool:
    return source.startswith(("http://", "https://", "git@", "ssh://",
                              "git://")) or source.endswith(".git")


def _copy_in(src: Path) -> Extension:
    try:
        manifest = mf.load((src / mf.MANIFEST_FILE).read_text())
    except OSError as exc:
        raise ExtensionError(f"no {mf.MANIFEST_FILE} in {src}") from exc
    except mf.ManifestError as exc:
        raise ExtensionError(f"invalid manifest: {exc}") from exc
    dest = user_dir() / manifest.id
    if dest.exists():
        raise ExtensionError(f"{dest} already exists; remove it first")
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns(".git", "node_modules"))
    log.write("extension_installed", extension_id=manifest.id, source=str(src))
    return next(e for e in discover() if e.root == dest)


def install(source: str) -> Extension:
    """Copy a folder, or clone a git URL, into the user location."""
    if not _is_git_url(source):
        src = Path(source).expanduser()
        if not src.is_dir():
            raise ExtensionNotFound(f"not a folder: {source}")
        return _copy_in(src)
    with tempfile.TemporaryDirectory() as tmp:
        clone = Path(tmp) / "src"
        result = subprocess.run(
            ["git", "clone", "--depth", "1", source, str(clone)],
            capture_output=True, text=True, check=False)
        if result.returncode != 0:
            raise ExtensionError(f"git clone failed: {result.stderr.strip()}")
        return _copy_in(clone)


def describe(ext: Extension, project_id: Optional[int] = None) -> dict:
    """The listing row the API, the CLI and Settings → Extensions show."""
    m = ext.manifest
    return {
        "id": ext.id, "name": m.name if m else None,
        "version": m.version if m else None,
        "location": ext.location, "repo": ext.repo, "path": str(ext.root),
        "state": ext.state, "code_changed": ext.code_changed,
        "fingerprint": ext.fingerprint[:12] if ext.fingerprint else None,
        "error": ext.error, "entry": m.entry if m else None,
        "contributes": m.contributes if m else {},
        "enabled": enablement(ext.id),
        "renders": renders(ext, project_id),
        # R2: presets and stage templates need no trust, only enablement.
        "offers_data": m is not None and effective_enabled(ext.id, project_id),
    }


__all__ = ["DISCOVERED", "INVALID", "TRUSTED", "Extension", "ExtensionError",
           "ExtensionForbidden", "ExtensionNotFound", "code_file", "describe",
           "discover", "effective_enabled", "enablement", "find", "install",
           "rendering_surfaces", "renders", "require_project", "set_enabled", "trust", "untrust", "user_dir"]
