"""Which agents can see each skill, read off disk (F206 R4).

Coverage is what each agent's CLI would actually resolve: a `<id>/SKILL.md`
in one of the target dirs its `skill_catalog_layout()` reads, at home or in a
registered repo. The `pattern_deployments` ledger only decides `tracked`, so a
copy installed outside regin still counts, and a ledger row whose files are
gone does not.

Read-only by design (I4): a provider whose config root and skills dir are both
absent is not shown, and nothing here creates a directory.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable

from sqlmodel import select

from lib.orm import SessionLocal
from lib.orm.models import Repo
from lib.patterns import pattern_deployments
from lib.providers import build_provider, enabled_provider_ids, list_provider_ids
from lib.skills import skill_registry, skill_targets

GLOBAL, PROJECT = "global", "project"
MANAGED, EXTERNAL = "managed", "external"


@dataclass(frozen=True)
class ShownProvider:
    id: str
    name: str
    enabled: bool
    detected: bool
    reads: tuple[str, ...]


@dataclass(frozen=True)
class SkillCoverage:
    provider: str
    scope: str | None
    via: str | None
    tracked: bool


@dataclass
class SkillRow:
    id: str
    origin: str
    coverage: list[SkillCoverage] = field(default_factory=list)


def _detected(provider) -> bool:
    try:
        return provider.config_root().is_dir() or provider.global_skills_dir().is_dir()
    except (NotImplementedError, OSError):
        return False


def shown_providers() -> list[ShownProvider]:
    """Registered skill-capable providers that are enabled or installed here."""
    enabled = set(enabled_provider_ids())
    out = []
    for pid in list_provider_ids():
        if pid == "generic":
            continue
        p = build_provider(pid)
        if not p.capabilities.skills:
            continue
        detected = _detected(p)
        if pid in enabled or detected:
            out.append(ShownProvider(pid, p.display_name, pid in enabled, detected,
                                     skill_targets.reach(p).reads))
    return out


def _skill_names(base: Path) -> set[str]:
    try:
        if not base.is_dir():
            return set()
        return {d.name for d in base.iterdir() if (d / "SKILL.md").is_file()}
    except OSError:
        return set()


def _active_repos() -> list[tuple[int, str]]:
    with SessionLocal() as s:
        return [(r.id, r.path) for r in s.exec(select(Repo).where(Repo.is_active == 1))]


@dataclass
class _TargetCopies:
    """Skill ids present in one target dir: at home, and per registered repo."""
    global_ids: set[str]
    project_ids: dict[int, set[str]]

    def project_of(self, skill_id: str) -> int | None:
        return next((rid for rid, ids in sorted(self.project_ids.items())
                     if skill_id in ids), None)

    def all_ids(self) -> set[str]:
        return self.global_ids.union(*self.project_ids.values())


def _scan(targets: Iterable[str], repos) -> dict[str, _TargetCopies]:
    out = {}
    for t in targets:
        sub = skill_targets.project_subpath(t)
        out[t] = _TargetCopies(
            _skill_names(skill_targets.global_dir(t)),
            {rid: _skill_names(Path(path).joinpath(*sub)) for rid, path in repos})
    return out


def _dir_aliases() -> dict[tuple[str, str], set[str]]:
    """(scope, target) → every target naming the same dir at that scope.

    codebuddy and workbuddy share `.codebuddy/skills` in a project, so a copy
    recorded under one is the same files the other reads.
    """
    dirs = {t: {GLOBAL: skill_targets.global_dir(t),
                PROJECT: skill_targets.project_subpath(t)}
            for t in skill_targets.TARGET_IDS}
    return {(scope, t): {u for u in dirs if dirs[u][scope] == dirs[t][scope]}
            for t in dirs for scope in (GLOBAL, PROJECT)}


class CoverageIndex:
    """One disk scan of every target the shown providers read."""

    def __init__(self, providers: list[ShownProvider] | None = None):
        self.providers = shown_providers() if providers is None else providers
        targets = dict.fromkeys(t for p in self.providers for t in p.reads)
        self._copies = _scan(targets, _active_repos())
        self._ledger = {(d["pattern_slug"], d["scope"], d["project_id"], d["target"])
                        for d in pattern_deployments.list_deployments()}
        self._aliases = _dir_aliases()

    def _tracked(self, skill_id, scope, project_id, target) -> bool:
        return any((skill_id, scope, project_id, t) in self._ledger
                   for t in self._aliases[(scope, target)])

    def _cover(self, skill_id: str, p: ShownProvider) -> SkillCoverage:
        # A project copy shadows a global one, as the CLI resolves it.
        for t in p.reads:
            rid = self._copies[t].project_of(skill_id)
            if rid is not None:
                return SkillCoverage(p.id, PROJECT, t, self._tracked(skill_id, PROJECT, rid, t))
        for t in p.reads:
            if skill_id in self._copies[t].global_ids:
                return SkillCoverage(p.id, GLOBAL, t, self._tracked(skill_id, GLOBAL, None, t))
        return SkillCoverage(p.id, None, None, False)

    def coverage(self, skill_id: str) -> list[SkillCoverage]:
        return [self._cover(skill_id, p) for p in self.providers]

    def has_global(self, skill_id: str, p: ShownProvider) -> bool:
        return any(skill_id in self._copies[t].global_ids for t in p.reads)

    def on_disk_ids(self) -> set[str]:
        return set().union(*(c.all_ids() for c in self._copies.values()))


def skill_rows(index: CoverageIndex | None = None) -> list[SkillRow]:
    """Managed skills in registry order, then external ones by name."""
    index = index or CoverageIndex()
    managed = list(skill_registry.all_ids())
    external = sorted(index.on_disk_ids() - set(managed))
    return ([SkillRow(sid, MANAGED, index.coverage(sid)) for sid in managed]
            + [SkillRow(sid, EXTERNAL, index.coverage(sid)) for sid in external])


def global_counts(index: CoverageIndex, managed: Iterable[str]) -> dict[str, int]:
    """Per provider: managed skills it can see from its home dirs."""
    managed = list(managed)
    return {p.id: sum(index.has_global(sid, p) for sid in managed)
            for p in index.providers}


def coverage_payload() -> dict:
    index = CoverageIndex()
    rows = skill_rows(index)
    managed = [r.id for r in rows if r.origin == MANAGED]
    return {
        "skills": [asdict(r) for r in rows],
        "coverage_providers": [asdict(p) for p in index.providers],
        "global_counts": global_counts(index, managed),
        "external_count": len(rows) - len(managed),
    }
