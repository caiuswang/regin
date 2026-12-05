"""An extension's key-value store, `ctx.storage` (I9).

Rows are namespaced by `(extension_id, project_id)`: one extension never reads
another's keys through this API, and a project's keys are not another
project's. That is namespacing, not isolation — trusted extension code runs
with the viewer's privileges and can call any endpoint the viewer can.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Optional

from sqlmodel import select

from lib.activity_log import get_activity_logger
from lib.orm import SessionLocal
from lib.orm.models.workbench import ExtensionData
from lib.workbench import extensions as ext

log = get_activity_logger("workbench")

KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
MAX_VALUE_BYTES = 256 * 1024


def _check(ext_id: str, project_id: Optional[int],
           key: Optional[str] = None) -> None:
    ext.find(ext_id)
    ext.require_project(project_id)
    if key is not None and not KEY_RE.match(key):
        raise ext.ExtensionError(f"not a storage key: {key!r}")


def _scope(ext_id: str, project_id: Optional[int]):
    where = ExtensionData.extension_id == ext_id
    return where & (ExtensionData.project_id.is_(None) if project_id is None
                    else ExtensionData.project_id == project_id)


def get(ext_id: str, project_id: Optional[int], key: str) -> Any:
    """The stored value, or None when the key was never set."""
    _check(ext_id, project_id, key)
    if key.startswith("notebook-discussion."):
        raise ext.ExtensionForbidden("历史讨论存储不可读取")
    with SessionLocal() as session:
        row = session.exec(select(ExtensionData).where(
            _scope(ext_id, project_id), ExtensionData.key == key)).first()
    return json.loads(row.value) if row else None


def keys(ext_id: str, project_id: Optional[int]) -> list[str]:
    _check(ext_id, project_id)
    with SessionLocal() as session:
        rows = session.exec(select(ExtensionData.key).where(
            _scope(ext_id, project_id)).order_by(ExtensionData.key)).all()
    return list(rows)


def put(ext_id: str, project_id: Optional[int], key: str, value: Any) -> None:
    _check(ext_id, project_id, key)
    if key.startswith("notebook-discussion."):
        raise ext.ExtensionForbidden("历史讨论存储不可修改")
    doc = json.dumps(value)
    if len(doc.encode()) > MAX_VALUE_BYTES:
        raise ext.ExtensionError(
            f"value is larger than {MAX_VALUE_BYTES} bytes")
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    with SessionLocal() as session:
        row = session.exec(select(ExtensionData).where(
            _scope(ext_id, project_id), ExtensionData.key == key)).first()
        row = row or ExtensionData(extension_id=ext_id, project_id=project_id,
                                   key=key)
        row.value = doc
        row.updated_at = now
        session.add(row)
        session.commit()
    log.write("extension_data_set", extension_id=ext_id,
              project_id=project_id, key=key)
