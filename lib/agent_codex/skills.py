from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, replace
from os.path import commonprefix
from pathlib import Path

import yaml

from lib.providers.codex.app_server import AppServer, AppServerError
from lib.tasks.skill_catalog import _project_dirs


_NAME = r"[\w:-]+"
_SCOPE = {"project": 0, "user": 1, "other": 2}


class SkillError(ValueError):
    pass


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    path: str
    source: str
    native: bool
    resolved: Path
    digest: str

    def identity(self, cwd: Path) -> str:
        fields = (str(cwd), self.name, self.path, str(self.resolved), self.native,
                  self.source, self.description, self.digest)
        return hashlib.sha256(json.dumps(fields).encode()).hexdigest()

    def option(self, cwd: Path) -> dict:
        return {"name": self.name, "description": self.description,
                "path": self.path, "source": self.source, "native": self.native,
                "id": self.identity(cwd)}


@dataclass(frozen=True)
class SkillBinding:
    skill: Skill
    id: str
    start: int

    def edited(self, before: str, after: str) -> SkillBinding | None:
        end = self.start + len(self.skill.name) + 1
        prefix = len(commonprefix([before, after]))
        if prefix >= end and _token_at(after, self.skill.name, self.start):
            return self
        shift = len(after) - len(before)
        if (prefix <= self.start and self.start + shift >= 0
                and after[self.start + shift:] == before[self.start:]
                and _token_at(after, self.skill.name, self.start + shift)):
            return replace(self, start=self.start + shift)
        return None


def _token_at(text: str, name: str, start: int) -> bool:
    if start < 0 or (start and re.match(r"[\w$:-]", text[start - 1:start])):
        return False
    return bool(re.match(rf"\${re.escape(name)}(?!{_NAME})", text[start:]))


def _metadata(raw: bytes, fallback: str) -> tuple[str, str]:
    lines = raw.decode("utf-8").splitlines()
    data = {}
    if lines and lines[0].strip() == "---":
        stop = next(i for i, line in enumerate(lines[1:], 1) if line.strip() == "---")
        data = yaml.safe_load("\n".join(lines[1:stop]))
        if data is None:
            data = {}
    if not isinstance(data, dict):
        raise ValueError("invalid skill frontmatter")
    name, description = data.get("name", fallback), data.get("description", "")
    if not isinstance(name, str) or not isinstance(description, str):
        raise ValueError("invalid skill metadata")
    return name or fallback, description


def _read_local(root: Path):
    try:
        children = list(root.iterdir())
    except OSError:
        return
    for child in children:
        if child.name.startswith("."):
            continue
        path = child / "SKILL.md"
        try:
            if not path.is_file():
                continue
            raw = path.read_bytes()
            name, description = _metadata(raw, child.name)
            if re.fullmatch(_NAME, name):
                yield name, description, path.resolve(), hashlib.sha256(raw).hexdigest()
        except (OSError, ValueError, RuntimeError, StopIteration, yaml.YAMLError):
            continue


def _native_rows(cwd: Path, server: AppServer | None) -> list:
    params = {"cwds": [str(cwd)], "forceReload": True}
    try:
        if server is None:
            standalone = AppServer(cwd=str(cwd))
            try:
                standalone.start()
                return _native_rows(cwd, standalone)
            finally:
                standalone.close()
        data = server.request("skills/list", params).get("data") or []
        for entry in data:
            if entry.get("cwd") == str(cwd) and isinstance(entry.get("skills"), list):
                return entry["skills"]
    except (AppServerError, TypeError, AttributeError, KeyError, OSError) as exc:
        raise SkillError("Could not read the Codex skill catalog") from exc
    raise SkillError("Codex returned no skill catalog for this directory")


def _checkout_dirs(cwd: Path, home: Path) -> list[Path]:
    dirs = _project_dirs(cwd, home)
    return dirs if dirs and (dirs[-1] / ".git").exists() else dirs[:1]


def catalog(cwd: str | Path, *, server: AppServer | None = None,
            provider=None, home: Path | None = None) -> tuple[Path, list[Skill]]:
    if not cwd:
        raise SkillError("Select a working directory for Codex skills")
    try:
        cwd = Path(cwd).expanduser()
        if cwd.is_absolute():
            cwd = cwd.resolve()
    except (OSError, ValueError, RuntimeError) as exc:
        raise SkillError("The Codex working directory is unavailable") from exc
    if not cwd.is_absolute():
        raise SkillError("Select a working directory for Codex skills")
    if not cwd.is_dir():
        raise SkillError("The Codex working directory is unavailable")
    home = (home or Path.home()).resolve()
    if provider is None:
        from lib.providers.registry import build_provider
        provider = build_provider("codex")
    projects = _checkout_dirs(cwd, home)
    dirs = provider.skill_catalog_layout().skill_dirs
    roots = [(project.joinpath(*parts), "project", depth, order)
             for depth, project in enumerate(projects)
             for order, parts in enumerate(dirs)]
    roots += [(home.joinpath(*parts), "user", 0, order)
              for order, parts in enumerate(dirs)]
    roots.append((provider.global_skills_dir().resolve(), "user", 0, len(dirs)))

    disabled = set()
    candidates = []
    for row in _native_rows(cwd, server):
        if not isinstance(row, dict) or not isinstance(row.get("path"), str):
            continue
        path = Path(row["path"])
        if not path.is_absolute():
            continue
        try:
            resolved = path.resolve()
        except (OSError, RuntimeError, ValueError):
            continue
        if row.get("enabled") is False:
            disabled.add(resolved)
            continue
        name, description = row.get("name") or path.parent.name, row.get("description", "")
        if (row.get("enabled") is not True or not isinstance(name, str)
                or not re.fullmatch(_NAME, name) or not isinstance(description, str)):
            continue
        if not resolved.is_file():
            continue
        try:
            digest = hashlib.sha256(resolved.read_bytes()).hexdigest()
        except OSError:
            continue
        native_scope = row.get("scope")
        scope = "project" if native_scope == "repo" else "user" if native_scope == "user" else "other"
        depth, order = len(projects), len(dirs)
        for root, source, root_depth, root_order in roots:
            if path.is_relative_to(root):
                scope, depth, order = source, root_depth, root_order
                break
        else:
            if scope == "project":
                depth = next((i for i, project in enumerate(projects)
                              if path.is_relative_to(project)), depth)
            elif scope == "user":
                depth = 0
        skill = Skill(name, description, row["path"], scope, True, resolved, digest)
        candidates.append(((_SCOPE[scope], depth, 0, order, skill.path), skill))

    for root, source, depth, order in roots:
        for name, description, path, digest in _read_local(root):
            skill = Skill(name, description, str(path), source, False, path, digest)
            candidates.append(((_SCOPE[source], depth, 1, order, str(path)), skill))

    by_path = {}
    for _, skill in sorted(candidates, key=lambda item: item[0]):
        if skill.resolved not in disabled:
            by_path.setdefault(skill.resolved, skill)
    by_name = {}
    for skill in by_path.values():
        by_name.setdefault(skill.name, skill)
    return cwd, sorted(by_name.values(), key=lambda skill: skill.name)


def lookup(cwd: Path | str, name: str, selection_id: str = "", **kwargs) -> Skill:
    root, choices = catalog(cwd, **kwargs)
    for skill in choices:
        if skill.name == name and (not selection_id or skill.identity(root) == selection_id):
            return skill
    raise SkillError(f"Codex skill ${name} is unavailable or has changed. Choose it again.")


def for_launch(cwd: str, name: str, selection_id: str, armed_cwd: str,
               server: AppServer, provider) -> Skill:
    if not armed_cwd or cwd == armed_cwd:
        return lookup(cwd, name, selection_id, server=server, provider=provider)

    from lib.agent_sdk.worktree import repo_root

    original = lookup(armed_cwd, name, selection_id, provider=provider)
    target = lookup(cwd, name, server=server, provider=provider)
    same_skill = (original.source == target.source and original.native == target.native
                  and original.digest == target.digest and original.description == target.description)
    if same_skill and original.resolved == target.resolved:
        return target
    if same_skill and original.source == "project" and repo_root(armed_cwd) == repo_root(cwd):
        home = Path.home().resolve()
        source_root = _checkout_dirs(Path(armed_cwd), home)[-1]
        target_root = _checkout_dirs(Path(cwd), home)[-1]
        if (original.resolved.is_relative_to(source_root)
                and target.resolved == target_root / original.resolved.relative_to(source_root)):
            return target
    raise SkillError(f"Codex skill ${name} has changed in the launch worktree. Choose it again.")


def bind(cwd: Path | str, text: str, selection, **kwargs) -> SkillBinding:
    if not isinstance(selection, dict):
        raise SkillError("Choose a Codex skill from the menu")
    name, selection_id, start = (selection.get(key) for key in ("name", "id", "start"))
    if (not isinstance(name, str) or not re.fullmatch(_NAME, name)
            or not isinstance(selection_id, str) or not selection_id
            or type(start) is not int):
        raise SkillError("Choose a Codex skill from the menu")
    if not _token_at(text, name, start):
        raise SkillError(f"The selected Codex skill ${name} is missing from the draft")
    return SkillBinding(lookup(cwd, name, selection_id, **kwargs), selection_id, start)
