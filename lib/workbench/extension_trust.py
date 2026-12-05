"""Trust gate for repo-shipped workbench extensions.

The same boundary `lib/rule_engines/bundle_trust.py` draws for rule bundles: a
folder under `<repo>/.regin/extensions/` is discovered (listed, its data
contributions offered) but none of its JS or CSS is served until an admin
approves that exact code. The fingerprint covers the manifest, the `entry`
file and every `.js` / `.mjs` / `.css` file in the folder; layout presets,
stage prompts and docs are data and stay out, so editing them never
re-prompts. A `git pull` that changes code moves the fingerprint and drops the
extension back to discovered.

Storage: `<data_dir>/trusted_extensions.json`, shaped
`{"<repo-realpath>": {"<extension-id>": "<fingerprint>"}}`.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Iterator, Optional

from lib.activity_log import get_activity_logger
from lib.settings import settings
from lib.workbench.manifest import MANIFEST_FILE

log = get_activity_logger("workbench")

_TRUST_FILENAME = "trusted_extensions.json"
CODE_SUFFIXES = frozenset({".js", ".mjs", ".css"})


def _path() -> Path:
    return Path(settings.data_dir) / _TRUST_FILENAME


def repo_key(repo_path: str | Path) -> str:
    return os.path.realpath(os.path.expanduser(str(repo_path))).rstrip(os.sep)


def is_hidden(rel: Path) -> bool:
    return any(part.startswith(".") for part in rel.parts)


def _iter_code_files(root: Path, entry: Optional[str]) -> Iterator[Path]:
    """The manifest, the entry, and every code file outside dot-directories.

    Dot-directories (`.git`) are skipped here and refused by the file
    endpoint, so nothing the fingerprint ignores can ever be served.
    """
    yield root / MANIFEST_FILE
    if entry:
        yield root / entry
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        # Lower-cased because the file endpoint serves `X.JS` as JavaScript.
        if (path.suffix.lower() in CODE_SUFFIXES and path.is_file()
                and not is_hidden(rel)):
            yield path


def fingerprint(root: str | Path, entry: Optional[str]) -> str:
    """Stable sha256 over the extension's code; a rename counts as a change."""
    root = Path(root).resolve()
    parts: dict[str, str] = {}
    for path in _iter_code_files(root, entry):
        try:
            body = path.read_bytes()
        except OSError:
            continue
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        parts[rel] = hashlib.sha256(body).hexdigest()
    digest = hashlib.sha256()
    for rel, file_hash in sorted(parts.items()):
        digest.update(f"{rel}\0{file_hash}\n".encode("utf-8"))
    return digest.hexdigest()


def load() -> dict[str, dict[str, str]]:
    """The trust store, or `{}` when absent or corrupt (never raises)."""
    try:
        data = json.loads(_path().read_text() or "{}")
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(repo): {str(k): str(v) for k, v in entries.items()}
            for repo, entries in data.items() if isinstance(entries, dict)}


def _save(data: dict[str, dict[str, str]]) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({r: e for r, e in data.items() if e},
                               indent=2, sort_keys=True))


def trusted_fingerprint(repo_path: str | Path, ext_id: str) -> Optional[str]:
    return load().get(repo_key(repo_path), {}).get(ext_id)


def trust(repo_path: str | Path, ext_id: str, current: str) -> None:
    data = load()
    key = repo_key(repo_path)
    data.setdefault(key, {})[ext_id] = current
    _save(data)
    log.write("extension_trusted", repo_path=key, extension_id=ext_id,
              fingerprint=current[:12])


def untrust(repo_path: str | Path, ext_id: str) -> bool:
    data = load()
    key = repo_key(repo_path)
    removed = data.get(key, {}).pop(ext_id, None) is not None
    if removed:
        _save(data)
        log.write("extension_untrusted", repo_path=key, extension_id=ext_id)
    return removed


__all__ = ["CODE_SUFFIXES", "fingerprint", "is_hidden", "load", "repo_key",
           "trust", "trusted_fingerprint", "untrust"]
