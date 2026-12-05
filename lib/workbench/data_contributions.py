"""An extension's data contributions (R2): layout presets and stage templates.

No extension code runs for these, so they are offered on a project whenever
the extension is effectively enabled there and its manifest is valid — trust
is not required. Applying one copies it: the preset becomes the project's own
`workbench_layouts` row and the template its own `project_stages` row (with
its prompt), so nothing stored afterwards points back at the extension (I6).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import yaml

from lib.activity_log import get_activity_logger
from lib.features import stages
from lib.workbench import extensions as ext
from lib.workbench import layout

log = get_activity_logger("workbench")

PRESETS, STAGE_TEMPLATES = "layout_presets", "stage_templates"


def offered(e: ext.Extension, project_id: Optional[int]) -> bool:
    return e.manifest is not None and ext.effective_enabled(e.id, project_id)


def _declared(ext_id: str, kind: str, key: str,
              project_id: Optional[int]) -> tuple[ext.Extension, dict]:
    e = ext.find(ext_id)
    item = next((c for c in e.manifest.contributes.get(kind, [])
                 if c["key"] == key), None)
    if item is None:
        raise ext.ExtensionNotFound(f"{ext_id!r} declares no {kind} {key!r}")
    if not offered(e, project_id):
        where = "all projects" if project_id is None else f"project {project_id}"
        raise ext.ExtensionForbidden(f"{ext_id!r} is not enabled for {where}")
    return e, item


def _read(e: ext.Extension, rel: str) -> str:
    root = e.root.resolve()
    path = (root / rel).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ext.ExtensionNotFound(f"no file {rel!r} in extension {e.id!r}")
    return Path(path).read_text()


def _preset_doc(e: ext.Extension, rel: str) -> dict:
    text = _read(e, rel)
    try:
        doc = json.loads(text) if rel.endswith(".json") else yaml.safe_load(text)
    except (ValueError, yaml.YAMLError) as exc:
        raise ext.ExtensionError(f"preset {rel!r} is not valid: {exc}") from exc
    try:
        return layout.validate(doc)
    except layout.LayoutError as exc:
        raise ext.ExtensionError(f"preset {rel!r}: {exc}") from exc


def apply_preset(ext_id: str, key: str, project_id: Optional[int]) -> dict:
    """Replace the scope's layout row with a copy of the preset."""
    layout.require_project(project_id)
    e, item = _declared(ext_id, PRESETS, key, project_id)
    doc = _preset_doc(e, item["file"])
    current = layout.stored(project_id)
    saved = layout.save(project_id, doc,
                        current["version"] if current else None)
    log.write("workbench_preset_applied", extension_id=ext_id, key=key,
              project_id=project_id, version=saved["version"])
    return saved


def apply_stage_template(ext_id: str, key: str,
                         project_id: Optional[int]) -> dict:
    """Add the template to the scope's stages as a stage of its own."""
    stages.require_project(project_id)
    e, item = _declared(ext_id, STAGE_TEMPLATES, key, project_id)
    payload = {"key": item["key"], "label": item["label"], "role": item["role"]}
    if item.get("prompt_file"):
        payload["prompt"] = _read(e, item["prompt_file"])
    view = stages.add_stage(project_id, payload)
    log.write("workbench_stage_template_applied", extension_id=ext_id,
              key=key, project_id=project_id)
    return view


__all__ = ["PRESETS", "STAGE_TEMPLATES", "apply_preset",
           "apply_stage_template", "offered"]
