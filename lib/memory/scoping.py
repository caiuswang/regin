"""Scoping wrapper — a policy layer the engine never sees.

The store filters on opaque scope strings (`global`, `repo:<name>`); this
module decides what those strings are for a given capture or recall,
based on `settings.agent_memory.scope_policy`:

  * `global`          — everything written and recalled in one scope.
  * `per-repo`        — writes from inside a registered repo are stamped
                        `repo:<name>`; recall narrows to that repo + global.
                        无法识别项目时，召回只查 global，写入需要显式范围。
  * `per-repo-tagged` — repo-local writes, globally visible recall
                        (scope recorded for provenance, never filtered on).
"""

from __future__ import annotations

import os
from typing import Optional

from lib.settings import settings

# The escape hatch a caller passes to opt out of the scope policy entirely.
# Not a stored scope: no memory is ever written with it.
ALL_SCOPES = "all"
FEATURE_SCOPE_PREFIX = "feature:"


def feature_scope(feature_id: int) -> str:
    return f"{FEATURE_SCOPE_PREFIX}{feature_id}"


def is_feature_scope(scope: Optional[str]) -> bool:
    return bool(scope and scope.startswith(FEATURE_SCOPE_PREFIX))


def retrieval_scope_filter(scope: Optional[str], *, exact: bool = False):
    from lib.memory.models import Memory

    if exact or is_feature_scope(scope):
        return Memory.scope == scope
    if scope:
        return Memory.scope.in_(["global", scope])
    return ~Memory.scope.startswith(FEATURE_SCOPE_PREFIX)


class MemoryScopeError(ValueError):
    pass


class UnknownMemoryProject(MemoryScopeError):
    def __init__(self):
        super().__init__("无法识别记忆所属的项目。请在已注册的项目中重试，"
                         "或显式指定 global 或 repo:<name>。")


def current_directory() -> str | None:
    try:
        return os.getcwd()
    except FileNotFoundError:
        return None


def _repo_name_for(cwd: str) -> Optional[str]:
    """Name of the registered repo containing `cwd`, or None."""
    try:
        resolved = os.path.realpath(cwd)
    except OSError:
        return None
    for repo_path in settings.repo_paths:
        root = os.path.realpath(str(repo_path))
        if resolved == root or resolved.startswith(root + os.sep):
            return os.path.basename(root)
    return None


def session_repo_name(trace_id: str) -> Optional[str]:
    from sqlmodel import select

    from lib.orm import SessionLocal
    from lib.orm.models import Repo, SessionRepo

    with SessionLocal() as session:
        return session.exec(
            select(Repo.name)
            .join(SessionRepo, SessionRepo.repo_id == Repo.id)
            .where(SessionRepo.trace_id == trace_id)
            .order_by(SessionRepo.is_primary.desc(), SessionRepo.created_at)
            .limit(1)
        ).first()


def resolve_write_scope(cwd: Optional[str], *, trace_id: Optional[str] = None,
                        requested: Optional[str] = None) -> str:
    """Apply the write policy, preferring the source session's repo over `cwd`."""
    if requested:
        if requested == ALL_SCOPES:
            raise MemoryScopeError("all 只用于检索。写入时请指定 global 或 repo:<name>。")
        return requested
    policy = settings.agent_memory.scope_policy
    if policy == "global":
        return "global"
    name = session_repo_name(trace_id) if trace_id else None
    if not name and cwd:
        name = _repo_name_for(cwd)
    if name:
        return f"repo:{name}"
    if policy == "per-repo":
        raise UnknownMemoryProject()
    return "global"


def resolve_recall_scope(cwd: Optional[str]) -> Optional[str]:
    """Scope filter for recall from `cwd`; None means no narrowing."""
    if settings.agent_memory.scope_policy != "per-repo":
        return None
    name = _repo_name_for(cwd) if cwd else None
    return f"repo:{name}" if name else "global"


def resolve_tool_scope(requested: Optional[str],
                       cwd: Optional[str]) -> Optional[str]:
    """Scope filter for a *deliberate* retrieval — the `recall` / `index_*`
    front-ends the skills call, as opposed to the hook's auto-injection.

    Both front-ends take a caller-supplied scope string, so the policy has to
    yield to an explicit request while still applying to the common case where
    the caller passes nothing:

      * `"all"`   — every scope, the pre-policy behaviour, kept as the
                    explicit way to ask across repos.
      * anything else truthy — used verbatim (`"repo:regin"`, `"global"`).
      * empty/None — `resolve_recall_scope(cwd)`, so `per-repo` reaches the
                     retrieval a skill performs and not just the injected
                     `<recalled_experience>` block.
    """
    if requested == ALL_SCOPES:
        return None
    if requested:
        return requested
    return resolve_recall_scope(cwd)


__all__ = ["ALL_SCOPES", "MemoryScopeError", "UnknownMemoryProject", "current_directory",
           "resolve_write_scope", "resolve_recall_scope", "resolve_tool_scope",
           "session_repo_name"]
