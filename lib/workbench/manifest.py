"""`workbench-extension/v1` manifests: `<folder>/regin-extension.yaml`.

Validation is strict and names the first offending field, because an invalid
manifest is listed with its message instead of contributing anything.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Optional

import yaml

from lib.features.stages import ROLES
from lib.workbench.core import SLOTS

MANIFEST_FILE = "regin-extension.yaml"
SCHEMA = "workbench-extension/v1"
API_VERSION = 1
EXTENSION_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
STAGE_KEY_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")

# kind → (required string fields beyond `key`, fields naming a file in the folder)
_KINDS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "surfaces": (("slot", "title", "export"), ()),
    "commands": (("title", "export"), ()),
    "themes": (("label", "css"), ("css",)),
    "stage_templates": (("label", "role"), ("prompt_file",)),
    "layout_presets": (("label", "file"), ("file",)),
}


class ManifestError(ValueError):
    def __init__(self, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.field = field


@dataclass(frozen=True)
class Manifest:
    id: str
    name: str
    version: str
    entry: Optional[str]
    contributes: dict = field(default_factory=dict)

    def surface_ids(self) -> list[tuple[str, str]]:
        """(slot, contribution id) for every declared surface."""
        return [(s["slot"], f"{self.id}.{s['key']}")
                for s in self.contributes.get("surfaces", [])]


def _text(raw: dict, key: str, where: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ManifestError(f"{where}{key} must be a non-empty string",
                            f"{where}{key}")
    return value


def relative_file(value: str, where: str) -> str:
    """A path inside the extension folder: relative, no `..`, no dot-segment."""
    path = PurePosixPath(value)
    if path.is_absolute() or any(p in ("..", "") or p.startswith(".")
                                 for p in path.parts):
        raise ManifestError(f"{where} must be a relative path inside the "
                            f"extension folder: {value!r}", where)
    return str(path)


def _item(kind: str, index: int, raw) -> dict:
    where = f"contributes.{kind}[{index}]."
    if not isinstance(raw, dict):
        raise ManifestError(f"{where[:-1]} must be a mapping", where[:-1])
    required, files = _KINDS[kind]
    item = {"key": _text(raw, "key", where)}
    if not _KEY_RE.match(item["key"]):
        raise ManifestError(f"{where}key is not a valid key: {item['key']!r}",
                            f"{where}key")
    for name in required:
        item[name] = _text(raw, name, where)
    for name in files:
        if name in raw:
            item[name] = relative_file(_text(raw, name, where), where + name)
    if kind == "surfaces":
        _surface_extras(item, raw, where)
    if kind == "stage_templates":
        _stage_template_checks(item, where)
    return item


def _stage_template_checks(item: dict, where: str) -> None:
    # Applied, it becomes a project stage, so it must be a valid one.
    if not STAGE_KEY_RE.match(item["key"]):
        raise ManifestError(f"{where}key must match {STAGE_KEY_RE.pattern}, "
                            "as a project stage key does", f"{where}key")
    if item["role"] not in ROLES:
        raise ManifestError(f"{where}role must be one of {', '.join(ROLES)}",
                            f"{where}role")


def _surface_extras(item: dict, raw: dict, where: str) -> None:
    if item["slot"] not in SLOTS:
        raise ManifestError(f"{where}slot must be one of {', '.join(SLOTS)}",
                            f"{where}slot")
    order = raw.get("default_order", 1000)
    if isinstance(order, bool) or not isinstance(order, int):
        raise ManifestError(f"{where}default_order must be an integer",
                            f"{where}default_order")
    item["default_order"] = order


def _contributes(raw) -> dict:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ManifestError("contributes must be a mapping", "contributes")
    unknown = sorted(set(raw) - set(_KINDS))
    if unknown:
        raise ManifestError(f"contributes: unknown kind {unknown[0]!r}",
                            "contributes")
    out = {}
    for kind, items in raw.items():
        if not isinstance(items, list):
            raise ManifestError(f"contributes.{kind} must be a list",
                                f"contributes.{kind}")
        out[kind] = [_item(kind, i, item) for i, item in enumerate(items)]
        keys = [item["key"] for item in out[kind]]
        if len(keys) != len(set(keys)):
            raise ManifestError(f"contributes.{kind}: duplicate key",
                                f"contributes.{kind}")
    return out


def _header(raw: dict) -> None:
    if raw.get("schema") != SCHEMA:
        raise ManifestError(f"schema must be {SCHEMA!r}", "schema")
    api = raw.get("api")
    if isinstance(api, bool) or api != API_VERSION:
        raise ManifestError(f"api {api!r} is incompatible; this regin "
                            f"provides api {API_VERSION}", "api")


def _extension_id(raw: dict) -> str:
    ext_id = _text(raw, "id", "")
    if not EXTENSION_ID_RE.match(ext_id) or ext_id == "core":
        raise ManifestError(f"id must match {EXTENSION_ID_RE.pattern} and "
                            f"not be 'core': {ext_id!r}", "id")
    return ext_id


def _version(raw: dict) -> str:
    # YAML reads `version: 1.0` as a float.
    version = raw.get("version")
    if isinstance(version, (int, float)) and not isinstance(version, bool):
        version = str(version)
    return _text({"version": version}, "version", "")


def validate(raw) -> Manifest:
    """The parsed manifest, or `ManifestError` naming the field."""
    if not isinstance(raw, dict):
        raise ManifestError("manifest must be a mapping")
    _header(raw)
    ext_id = _extension_id(raw)
    version = _version(raw)
    entry = (relative_file(_text(raw, "entry", ""), "entry")
             if raw.get("entry") is not None else None)
    contributes = _contributes(raw.get("contributes"))
    code_kinds = [k for k in ("surfaces", "commands") if contributes.get(k)]
    if code_kinds and entry is None:
        raise ManifestError(f"contributes.{code_kinds[0]} needs an entry",
                            "entry")
    return Manifest(id=ext_id, name=_text(raw, "name", ""), version=version,
                    entry=entry, contributes=contributes)


def load(text: str) -> Manifest:
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ManifestError(f"not valid YAML: {exc}") from exc
    return validate(raw)


__all__ = ["API_VERSION", "EXTENSION_ID_RE", "MANIFEST_FILE", "Manifest",
           "ManifestError", "SCHEMA", "load", "relative_file", "validate"]
