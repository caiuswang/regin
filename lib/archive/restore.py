"""Bring a package's rows back into the hot database, exactly as they were.

Every check runs before the first write: the path stays inside its registered
directory, the file's sha256 equals the registered digest, the format is
`regin-archive/1`, the schema revision is one this checkout knows (so not
newer than head), every table is one a package may carry, and no package
column is missing from the live table. Then one transaction inserts with
`INSERT OR IGNORE` — a row that came back hot meanwhile (a late span on a cold
session) is counted as `already_present`, never overwritten — clears the stub
pointers and stamps `restored_at`. The file stays until `regin archive rm`.
"""

from __future__ import annotations

from sqlmodel import text

from lib.archive.core import ArchiveRefused, PackageRefused, contained, log, now
from lib.archive.fmt import FORMAT, PackageReader, sha256_file
from lib.archive.pack import PACKABLE_TABLES
from lib.archive.registry import get
from lib.orm import SessionLocal

_BATCH = 500


def _script():
    import logging  # noqa: PLC0415
    # Alembic logs plugin setup at INFO when first imported, which would land
    # in the middle of a `--json` command's stdout.
    alembic_log = logging.getLogger("alembic")
    level = alembic_log.level
    alembic_log.setLevel(logging.WARNING)
    try:
        from alembic.script import ScriptDirectory  # noqa: PLC0415
        from lib.db_migrate import _config  # noqa: PLC0415
        return ScriptDirectory.from_config(_config())
    finally:
        alembic_log.setLevel(level)


def schema_head() -> str:
    return _script().get_current_head()


def _known_revisions() -> set[str]:
    return {r.revision for r in _script().walk_revisions()}


def _check_manifest(session, reader: PackageReader, package_id: int) -> None:
    manifest = reader.manifest
    if manifest.get("format") != FORMAT:
        raise PackageRefused(package_id, f"format {manifest.get('format')!r}"
                                         f" is not {FORMAT}")
    revision = manifest.get("schema_revision")
    if revision not in _known_revisions():
        raise PackageRefused(package_id, f"schema revision {revision!r} is"
                                         f" newer than this database's head"
                                         f" {schema_head()}")
    for table, meta in manifest.get("tables", {}).items():
        if table not in PACKABLE_TABLES:
            raise PackageRefused(package_id, f"unknown table {table!r}")
        live = {r[1] for r in session.execute(text(
            f"PRAGMA table_info('{table}')")).all()}
        extra = [c for c in meta.get("columns", []) if c not in live]
        if extra:
            raise PackageRefused(package_id, f"{table} has no column(s)"
                                             f" {', '.join(extra)}")


def _insert_table(session, reader: PackageReader, table: str,
                  columns: list[str]) -> int:
    names = ", ".join(f'"{c}"' for c in columns)
    marks = ", ".join(f":c{i}" for i in range(len(columns)))
    stmt = text(f"INSERT OR IGNORE INTO {table} ({names}) VALUES ({marks})")
    inserted, batch = 0, []
    for row in reader.rows(table):
        batch.append({f"c{i}": row.get(c) for i, c in enumerate(columns)})
        if len(batch) >= _BATCH:
            inserted += session.execute(stmt, batch).rowcount
            batch = []
    if batch:
        inserted += session.execute(stmt, batch).rowcount
    return inserted


def _insert_all(session, reader: PackageReader) -> dict:
    tables = reader.manifest.get("tables", {})
    report = {}
    for table in PACKABLE_TABLES:
        meta = tables.get(table)
        if not meta or not meta.get("rows"):
            continue
        inserted = _insert_table(session, reader, table, meta["columns"])
        report[table] = {"inserted": inserted,
                         "already_present": meta["rows"] - inserted}
    return report


def _verified_path(row: dict):
    path = contained(row["dir"], row["path"], row["id"])
    if not path.is_file():
        raise PackageRefused(row["id"], f"package file {path} is missing")
    if sha256_file(path) != row["sha256"]:
        raise PackageRefused(row["id"], f"package file {path} does not match"
                                        " its registered sha256")
    return path


def _restore(row: dict) -> dict:
    path = _verified_path(row)
    with PackageReader(path, row["id"]) as reader, SessionLocal() as session:
        _check_manifest(session, reader, row["id"])
        report = _insert_all(session, reader)
        for table in ("features", "sessions"):
            session.execute(text(
                f"UPDATE {table} SET cold_package_id = NULL"
                " WHERE cold_package_id = :p").bindparams(p=row["id"]))
        session.execute(text(
            "UPDATE archive_packages SET restored_at = :n WHERE id = :p"
        ).bindparams(n=now(), p=row["id"]))
        session.commit()
    return report


def restore(package_id: int) -> dict:
    """Restore a registered package. Raises `UnknownPackage`, or
    `PackageRefused` / `ArchiveRefused` with nothing written."""
    row = get(package_id)
    if row["restored_at"]:
        raise ArchiveRefused(f"archive package {package_id} was already"
                             f" restored at {row['restored_at']}")
    try:
        report = _restore(row)
    except PackageRefused as exc:
        log.write("archive_restore_refused", package_id=package_id,
                  reason=exc.reason)
        raise
    inserted = sum(t["inserted"] for t in report.values())
    present = sum(t["already_present"] for t in report.values())
    log.write("archive_restored", package_id=package_id, inserted=inserted,
              already_present=present)
    return {"package_id": package_id, "subject": row["subject"],
            "tables": report, "inserted": inserted,
            "already_present": present}
