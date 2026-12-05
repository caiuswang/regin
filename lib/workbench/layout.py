"""Workbench layouts: store, validate and resolve `workbench-layout/v1`.

A layout names contribution ids only, never components, so an id nothing
contributes today (an extension disabled or removed) is skipped when the slot
renders and kept in the stored row.

Resolution per slot S on project P: P's row if it carries S, else the global
row's S, else core defaults. A slot is replaced whole; nothing deep-merges.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from lib.activity_log import get_activity_logger
from lib.orm import SessionLocal
from lib.orm.models.sync import Repo
from lib.orm.models.workbench import WorkbenchLayout
from lib.workbench import extensions
from lib.workbench.core import SLOTS, contributions

log = get_activity_logger("workbench")

SCHEMA = "workbench-layout/v1"
_LISTS = ("order", "hidden", "open")
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*\.[A-Za-z0-9][A-Za-z0-9._-]*$")


class LayoutError(ValueError):
    status = 400

    def __init__(self, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.field = field


class LayoutNotFound(LayoutError):
    status = 404


class LayoutConflict(LayoutError):
    """A save against a version that is not the stored one."""

    status = 409

    def __init__(self, stored: Optional[dict]) -> None:
        super().__init__("the layout changed since it was read", "version")
        self.stored = stored


def require_project(project_id: Optional[int]) -> None:
    if project_id is None:
        return
    with SessionLocal() as session:
        if session.get(Repo, project_id) is None:
            raise LayoutNotFound(f"unknown project: {project_id}", "project")


def _id_list(value, field: str) -> list[str]:
    if not isinstance(value, list):
        raise LayoutError(f"{field} must be a list of contribution ids", field)
    for item in value:
        if not isinstance(item, str) or not _ID_RE.match(item):
            raise LayoutError(f"{field}: not a contribution id: {item!r}", field)
    return list(dict.fromkeys(value))


def _slot_layout(slot: str, value) -> dict:
    if not isinstance(value, dict):
        raise LayoutError(f"slots.{slot} must be a mapping", f"slots.{slot}")
    extra = set(value) - set(_LISTS)
    if extra:
        raise LayoutError(f"slots.{slot}: unknown key {sorted(extra)[0]!r}",
                          f"slots.{slot}")
    return {key: _id_list(value[key], f"slots.{slot}.{key}")
            for key in _LISTS if key in value}


def _slots(slots) -> dict:
    if not isinstance(slots, dict):
        raise LayoutError("slots must be a mapping", "slots")
    unknown = [s for s in slots if s not in SLOTS]
    if unknown:
        raise LayoutError(f"unknown slot {unknown[0]!r}", "slots")
    return {s: _slot_layout(s, v) for s, v in slots.items()}


def _theme(theme) -> str:
    if not isinstance(theme, str) or not theme:
        raise LayoutError("theme must be a theme id", "theme")
    return theme


def validate(layout) -> dict:
    """The layout as it will be stored, or `LayoutError` naming the field."""
    if not isinstance(layout, dict):
        raise LayoutError("layout must be a mapping", "layout")
    if layout.get("schema") != SCHEMA:
        raise LayoutError(f"schema must be {SCHEMA!r}", "schema")
    extra = sorted(set(layout) - {"schema", "slots", "theme"})
    if extra:
        raise LayoutError(f"unknown key {extra[0]!r}", extra[0])
    out: dict = {"schema": SCHEMA, "slots": _slots(layout.get("slots", {}))}
    if "theme" in layout:
        out["theme"] = _theme(layout["theme"])
    return out


def _scope(project_id: Optional[int]):
    return (WorkbenchLayout.project_id.is_(None) if project_id is None
            else WorkbenchLayout.project_id == project_id)


def _as_dict(row: Optional[WorkbenchLayout]) -> Optional[dict]:
    if row is None:
        return None
    return {"project_id": row.project_id, "layout": json.loads(row.layout),
            "version": row.version, "updated_at": row.updated_at}


def stored(project_id: Optional[int]) -> Optional[dict]:
    """The row saved for `project_id` (None = global), or None."""
    with SessionLocal() as session:
        return _as_dict(session.exec(
            select(WorkbenchLayout).where(_scope(project_id))).first())


def _check_version(row, version: Optional[int]) -> None:
    if row is None and version is None:
        return
    if row is None or version is None or row.version != version:
        raise LayoutConflict(_as_dict(row))


def save(project_id: Optional[int], layout, version: Optional[int]) -> dict:
    """Replace the row for `project_id` (R3a): `version` must equal the stored
    row's, or be absent when no row exists yet."""
    require_project(project_id)
    doc = validate(layout)
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    with SessionLocal() as session:
        row = session.exec(
            select(WorkbenchLayout).where(_scope(project_id))).first()
        _check_version(row, version)
        if row is None:
            row = WorkbenchLayout(project_id=project_id, version=0, layout="")
        row.layout = json.dumps(doc)
        row.version += 1
        row.updated_at = now
        session.add(row)
        try:
            session.commit()
        except IntegrityError as exc:
            raise LayoutConflict(stored(project_id)) from exc
        session.refresh(row)
        result = _as_dict(row)
    log.write("workbench_layout_saved", project_id=project_id,
              version=result["version"])
    return result


def reset(project_id: Optional[int]) -> bool:
    """Drop the row for `project_id`; it then resolves to the next layer."""
    require_project(project_id)
    with SessionLocal() as session:
        row = session.exec(
            select(WorkbenchLayout).where(_scope(project_id))).first()
        if row is None:
            return False
        session.delete(row)
        session.commit()
    log.write("workbench_layout_reset", project_id=project_id)
    return True


def _ordered(rendering: dict, base: dict) -> list[str]:
    hidden = set(base.get("hidden", []))
    pinned = [i for i in base.get("order", []) if i in rendering]
    rest = sorted((c for c in rendering.values() if c.id not in pinned),
                  key=lambda c: (c.default_order, c.id))
    return [i for i in pinned + [c.id for c in rest] if i not in hidden]


def _opened(rendering: dict, base: dict, order: list[str]) -> list[str]:
    opened = (set(base["open"]) if "open" in base
              else {c.id for c in rendering.values() if c.default_open})
    return [i for i in order if i in opened]


def _resolve_slot(slot: str, base: Optional[dict], *, admin: bool,
                  extra: list) -> dict:
    rendering = {c.id: c for c in contributions(slot) + extra
                 if c.slot == slot and (admin or not c.admin_only)}
    base = base or {}
    out = {"order": _ordered(rendering, base)}
    if slot == "feature.section":
        out["open"] = _opened(rendering, base, out["order"])
    return out


def effective(project_id: Optional[int], *, admin: bool = True) -> dict:
    """Every slot as it renders on `project_id` for a viewer (R3), with the
    surfaces of every extension that renders there (R1); the client drops
    those under `?safe=1`."""
    require_project(project_id)
    own = stored(project_id) if project_id is not None else None
    glob = stored(None)
    layers = [d["layout"] for d in (own, glob) if d]
    extra = extensions.rendering_surfaces(project_id)
    slots = {}
    for slot in SLOTS:
        base = next((layer["slots"][slot] for layer in layers
                     if slot in layer.get("slots", {})), None)
        slots[slot] = _resolve_slot(slot, base, admin=admin, extra=extra)
    theme = next((layer["theme"] for layer in layers if "theme" in layer), None)
    return {"slots": slots, "theme": theme}
