"""The package container: one zip (deflate) an operator can inspect by hand.

    manifest.json          format, schema revision, kind, subject, per-table
                           row counts and columns, blob count, session lists
    tables/<table>.ndjson  one JSON object per row, column → value; a bytes
                           value is written as {"$blob": "<sha256>"}
    blobs/<sha256>         the raw bytes, deduplicated by content

`zipfile` streams one member at a time, so blob bytes met while a table is
being written are spooled to a scratch directory and added after the tables:
memory stays bounded by one row, whatever the package size.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Iterable, Iterator

from lib.archive.core import FORMAT, PackageRefused

MANIFEST = "manifest.json"
_BLOB_KEY = "$blob"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


class PackageWriter:
    """Write a package to `path`. Use `table()` per table, then `close()`."""

    def __init__(self, path: Path, manifest: dict):
        self.path = path
        self.manifest = {**manifest, "format": FORMAT, "tables": {},
                         "blobs": 0}
        self._zip = zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED)
        self._spool = Path(tempfile.mkdtemp(prefix="regin-archive-"))
        self._blobs: set[str] = set()

    def _encode(self, value):
        if isinstance(value, memoryview):
            value = value.tobytes()
        if not isinstance(value, bytes):
            return value
        sha = hashlib.sha256(value).hexdigest()
        if sha not in self._blobs:
            (self._spool / sha).write_bytes(value)
            self._blobs.add(sha)
        return {_BLOB_KEY: sha}

    def table(self, name: str, columns: list[str],
              rows: Iterable[tuple]) -> int:
        count = 0
        # A table's size is unknown up front, and zipfile refuses to grow a
        # member past 2 GiB unless it reserved zip64 headers when opening it.
        with self._zip.open(f"tables/{name}.ndjson", "w",
                            force_zip64=True) as member:
            for row in rows:
                record = {c: self._encode(v) for c, v in zip(columns, row)}
                member.write(json.dumps(record).encode() + b"\n")
                count += 1
        self.manifest["tables"][name] = {"rows": count, "columns": columns}
        return count

    def close(self) -> None:
        try:
            for sha in sorted(self._blobs):
                self._zip.write(self._spool / sha, f"blobs/{sha}")
            self.manifest["blobs"] = len(self._blobs)
            self._zip.writestr(MANIFEST, json.dumps(self.manifest, indent=2))
            self._zip.close()
            with open(self.path, "rb") as fh:
                os.fsync(fh.fileno())
        finally:
            shutil.rmtree(self._spool, ignore_errors=True)

    def abort(self) -> None:
        self._zip.close()
        shutil.rmtree(self._spool, ignore_errors=True)


class PackageReader:
    """Read a package. Construction checks nothing; `check()` does."""

    def __init__(self, path: Path, package_id=None):
        self.path = path
        self.package_id = package_id
        try:
            self._zip = zipfile.ZipFile(path)
            self.manifest = json.loads(self._zip.read(MANIFEST))
        except (OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
            raise PackageRefused(package_id, f"unreadable package: {exc}") from exc

    def close(self) -> None:
        self._zip.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def rows(self, table: str) -> Iterator[dict]:
        with self._zip.open(f"tables/{table}.ndjson") as member:
            for line in member:
                if line.strip():
                    yield {k: self._decode(v)
                           for k, v in json.loads(line).items()}

    def _decode(self, value):
        if isinstance(value, dict) and _BLOB_KEY in value:
            return self._zip.read(f"blobs/{value[_BLOB_KEY]}")
        return value

    def check(self) -> None:
        """Every member decompresses, every table's row count matches the
        manifest, and every blob is named by its own digest."""
        if self.manifest.get("format") != FORMAT:
            raise PackageRefused(self.package_id,
                                 f"format {self.manifest.get('format')!r}"
                                 f" is not {FORMAT}")
        bad = self._zip.testzip()
        if bad:
            raise PackageRefused(self.package_id, f"member {bad} is corrupt")
        for table, meta in self.manifest.get("tables", {}).items():
            found = sum(1 for _ in self._raw_lines(table))
            if found != meta.get("rows"):
                raise PackageRefused(self.package_id,
                                     f"{table}: manifest says {meta.get('rows')}"
                                     f" rows, package holds {found}")
        for name in self._zip.namelist():
            if name.startswith("blobs/"):
                sha = name.removeprefix("blobs/")
                if hashlib.sha256(self._zip.read(name)).hexdigest() != sha:
                    raise PackageRefused(self.package_id,
                                         f"blob {sha} does not match its name")

    def _raw_lines(self, table: str) -> Iterator[bytes]:
        with self._zip.open(f"tables/{table}.ndjson") as member:
            for line in member:
                if line.strip():
                    yield line

