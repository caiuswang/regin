"""regin's own surfaces, as contributions to the workbench's slots.

Mirrored by `frontend/src/workbench/core.js`, which binds each id to what it
renders, and pinned by `test_core_registry_matches_client`. The order of each
slot's list is today's order, so a project with no layout renders exactly what
it rendered before layouts existed.
"""

from __future__ import annotations

from dataclasses import dataclass

SLOTS: tuple[str, ...] = (
    "nav", "pipeline.tab", "overview.panel", "feature.section", "page")


@dataclass(frozen=True)
class Contribution:
    id: str
    slot: str
    default_order: int
    default_open: bool = False
    admin_only: bool = False


def _slot(slot: str, *entries) -> list[Contribution]:
    out = []
    for position, entry in enumerate(entries):
        key, *flags = entry if isinstance(entry, tuple) else (entry,)
        out.append(Contribution(
            id=f"core.{key}", slot=slot, default_order=(position + 1) * 10,
            default_open="open" in flags, admin_only="admin" in flags))
    return out


CORE: tuple[Contribution, ...] = tuple(
    _slot("nav", "pipeline", "inbox", ("trace", "admin"), "memory", "audit",
          "live", "patterns", "repos", "prompts", "rules", "plans",
          "schema-drift", "payload-log", "settings")
    + _slot("pipeline.tab", "overview", "features", "tasks")
    + _slot("overview.panel", "loop", "project-scope", "features-in-flight",
            "needs-decision", "run-next", "loose-tasks", "projects")
    + _slot("feature.section", "spec", "slices", "images", ("tasks", "open"),
            "branch", ("defects", "open"), "sessions", "related"))


def contributions(slot: str) -> list[Contribution]:
    return [c for c in CORE if c.slot == slot]
