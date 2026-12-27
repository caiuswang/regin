"""Skill targets: the directory families regin writes skill copies into.

A target is not a provider. A provider is the agent that *reads* skills; a
target is a dir family regin *writes*. Kimi and Codex both read the shared
`.agents/skills` family, so one copy there serves both. Which targets a
provider reads is derived from `AgentProvider.skill_catalog_layout()` — the
one place that is declared — and never stored on a ledger row.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Literal

from lib.providers import build_provider, list_provider_ids

TargetId = Literal["claude", "kimi", "codebuddy", "workbuddy", "agy", "agents"]
SHARED: TargetId = "agents"
_SHARED_SUBPATH = (".agents", "skills")

#: The provider whose dir settings locate each provider-own target.
_LOCATOR: dict[str, str] = {
    "claude": "claude",
    "kimi": "kimi",
    "codebuddy": "codebuddy",
    "workbuddy": "workbuddy",
    "agy": "agy",
}
TARGET_IDS: tuple[str, ...] = (*_LOCATOR, SHARED)
#: None resolves under home at call time; tests point it at a tmp dir.
SHARED_GLOBAL_DIR: Path | None = None


def is_target_id(value: str) -> bool:
    return value in TARGET_IDS


def global_dir(target: str) -> Path:
    # The shared dir is a cross-agent convention every reader resolves under
    # home, so no single provider's `skills_dir` override may relocate it.
    if target == SHARED:
        return SHARED_GLOBAL_DIR or Path.home().joinpath(*_SHARED_SUBPATH)
    return build_provider(_LOCATOR[target]).global_skills_dir()


def project_subpath(target: str) -> tuple[str, ...]:
    if target == SHARED:
        return _SHARED_SUBPATH
    return build_provider(_LOCATOR[target]).project_skills_subpath()


@dataclass(frozen=True)
class ProviderSkillReach:
    provider: str
    reads: tuple[str, ...]
    own_target: str | None

    @property
    def write_target(self) -> str | None:
        """R1: the shared dir when this provider reads it, else its own."""
        return SHARED if SHARED in self.reads else self.own_target


def reach(provider) -> ProviderSkillReach:
    """Targets `provider` reads, from its catalog layout.

    A non-shared layout dir equal to the provider's own project subpath is
    its own target (codebuddy and workbuddy share `.codebuddy/skills` in a
    project but not at home). The shared `.agents/skills` convention remains
    the write target even when a provider uses it as its project subpath.
    """
    pid = provider.provider_id
    own = pid if pid in _LOCATOR else None
    own_sub = tuple(provider.project_skills_subpath())
    reads: list[str] = []
    for sub in provider.skill_catalog_layout().skill_dirs:
        target_sub = tuple(sub)
        own_match = own if own_sub == target_sub and target_sub != _SHARED_SUBPATH else None
        t = _target_for_subpath(target_sub, own_match)
        if t and t not in reads:
            reads.append(t)
    return ProviderSkillReach(pid, tuple(reads), own)


def _target_for_subpath(sub: tuple[str, ...], own: str | None) -> str | None:
    if own:
        return own
    if sub == _SHARED_SUBPATH:
        return SHARED
    for t in TARGET_IDS:
        if t != SHARED and project_subpath(t) == sub:
            return t
    return None


def reach_by_id(provider_id: str) -> ProviderSkillReach:
    return reach(build_provider(provider_id))


def write_targets(providers: Iterable) -> dict[str, list[str]]:
    """R1 fan-out: target → the given providers it is written for, each once."""
    out: dict[str, list[str]] = {}
    for p in providers:
        t = reach(p).write_target
        if t:
            out.setdefault(t, []).append(p.provider_id)
    return out


def readers(target: str, providers: Iterable) -> list[str]:
    return [p.provider_id for p in providers if target in reach(p).reads]


def all_skill_readers(target: str) -> list[str]:
    """Every registered skill-capable provider that reads `target`."""
    providers = [build_provider(pid) for pid in list_provider_ids()]
    return readers(target, [p for p in providers if p.capabilities.skills])


def redundant_targets(providers: Iterable, written: Iterable[str]) -> dict[str, list[str]]:
    """R2: own targets a shared write makes redundant → the providers affected.

    A provider whose copy now lands in the shared dir would see a second copy
    in its own dir. Claude never appears: it does not read the shared dir, so
    its write target is its own.
    """
    written = set(written)
    out: dict[str, list[str]] = {}
    for p in providers:
        r = reach(p)
        if r.write_target == SHARED and r.own_target and r.own_target not in written:
            out.setdefault(r.own_target, []).append(p.provider_id)
    return out
