"""`regin archive` — move an archived feature's bulk into a package and back."""

from __future__ import annotations

import json

import typer

archive_app = typer.Typer(
    name="archive",
    help="Cold archive packages: pack, restore, list, verify, remove",
    no_args_is_help=True,
)


def _fail(exc: Exception) -> None:
    typer.echo(f"error: {exc}", err=True)
    raise typer.Exit(1)


def _guarded(fn, *args, **kwargs):
    from lib.archive.core import ArchiveRefused, UnknownPackage  # noqa: PLC0415
    try:
        return fn(*args, **kwargs)
    except (ArchiveRefused, UnknownPackage, LookupError) as exc:
        _fail(exc)


def _echo(result, as_json: bool, lines) -> None:
    if as_json:
        typer.echo(json.dumps(result))
        return
    for line in lines(result):
        typer.echo(line)


def _pack_lines(result: dict):
    head = ("dry run" if result.get("dry_run")
            else f"package {result['package_id']}  {result['path']}")
    yield f"{result['subject']}  {head}"
    for table, rows in result["tables"].items():
        if rows:
            yield f"  {table}: {rows}"
    if result.get("dry_run"):
        yield f"  estimated bytes: {result.get('estimated_bytes')}"
    if result.get("vacuumed"):
        yield "  vacuumed"
    yield (f"  sessions: {len(result['sessions'])} cold, "
           f"{len(result['shared_sessions'])} shared, "
           f"{len(result['held_sessions'])} held (not eligible)")


@archive_app.command("pack")
def pack_cmd(
    kind: str = typer.Argument(..., help="What to pack: `feature`"),
    subject: int = typer.Argument(..., help="The feature id"),
    dry_run: bool = typer.Option(False, "--dry-run",
                                 help="Count rows and estimate bytes; write nothing"),
    vacuum: bool = typer.Option(False, "--vacuum",
                                help="VACUUM afterwards so the file shrinks"),
    as_json: bool = typer.Option(False, "--json", help="Print JSON"),
) -> None:
    """Write an archived feature's attachments and exclusive-session detail
    to a verified package, then delete them from the database."""
    if kind != "feature":
        _fail(ValueError(f"unknown kind {kind!r} (expected feature)"))
    from lib.archive.pack import pack_feature  # noqa: PLC0415
    result = _guarded(pack_feature, subject, dry_run=dry_run, vacuum=vacuum)
    _echo(result, as_json, _pack_lines)


@archive_app.command("sweep")
def sweep_cmd(
    before: str = typer.Option(None, "--before",
                               help="Sessions last seen before this date/time"),
    trace: list[str] = typer.Option(None, "--trace",
                                    help="A trace id (repeatable)"),
    feature: list[int] = typer.Option(None, "--feature",
                                      help="An archived feature's exclusive"
                                           " sessions (repeatable)"),
    dry_run: bool = typer.Option(False, "--dry-run",
                                 help="Count rows and estimate bytes; write nothing"),
    yes: bool = typer.Option(False, "--yes", "-y",
                             help="Confirm the real pack; without it the run is a dry run"),
    vacuum: bool = typer.Option(False, "--vacuum",
                                help="VACUUM afterwards so the file shrinks"),
    as_json: bool = typer.Option(False, "--json", help="Print JSON"),
) -> None:
    """Pack ended sessions no live feature owns, within an explicit scope —
    `--before`, `--trace` and/or `--feature`; kinds narrow one another. With
    no scope the sweep is refused."""
    from lib.archive.sweep import (  # noqa: PLC0415
        SelectionRequired, SweepSelection, sweep,
    )
    selection = SweepSelection(before=before, trace_ids=tuple(trace or ()),
                               feature_ids=tuple(feature or ()))
    if not dry_run and not yes:
        typer.echo("Not packing without --yes; showing the dry run.", err=True)
        dry_run = True
    try:
        result = _guarded(sweep, selection, dry_run=dry_run, vacuum=vacuum)
    except SelectionRequired as exc:
        _fail(exc)
    _echo(result, as_json, _pack_lines)


def _restore_lines(result: dict):
    yield (f"package {result['package_id']}  {result['subject']}  restored: "
           f"{result['inserted']} inserted, {result['already_present']}"
           " already present")
    for table, counts in result["tables"].items():
        yield (f"  {table}: {counts['inserted']} inserted, "
               f"{counts['already_present']} already present")


@archive_app.command("restore")
def restore_cmd(
    package_id: int = typer.Argument(..., help="Package id (`regin archive ls`)"),
    as_json: bool = typer.Option(False, "--json", help="Print JSON"),
) -> None:
    """Verify a package and insert its rows back into the database."""
    from lib.archive.restore import restore  # noqa: PLC0415
    _echo(_guarded(restore, package_id), as_json, _restore_lines)


def _ls_lines(rows: list[dict]):
    if not rows:
        yield "no archive packages"
    for row in rows:
        state = (f"restored {row['restored_at']}" if row["restored_at"]
                 else "cold")
        status = f"  [{row['status']}]" if "status" in row else ""
        yield (f"{row['id']:>4}  {row['subject']:<16} {state:<30} "
               f"{row['byte_size']:>10}  {row['path']}{status}")


@archive_app.command("ls")
def ls_cmd(
    verify: bool = typer.Option(False, "--verify",
                                help="Re-hash every package and list unregistered files"),
    as_json: bool = typer.Option(False, "--json", help="Print JSON"),
) -> None:
    """List registered packages."""
    from lib.archive import registry  # noqa: PLC0415
    rows = registry.list_packages()
    if not verify:
        _echo(rows, as_json, _ls_lines)
        return
    result = registry.verify()
    checked = {p["id"]: p for p in result["packages"]}
    for row in rows:
        row["status"] = checked[row["id"]]["status"]
    _echo({"packages": rows, "unregistered": result["unregistered"]}
          if as_json else rows, as_json, _ls_lines)
    if not as_json:
        for path in result["unregistered"]:
            typer.echo(f"   -  unregistered {path}")
    _exit_on_problems(result)


def _exit_on_problems(result: dict) -> None:
    if result["unregistered"] or any(p["status"] != "ok"
                                     for p in result["packages"]):
        raise typer.Exit(1)


def _verify_lines(result: dict):
    for pkg in result["packages"]:
        reason = f"  {pkg['reason']}" if pkg["reason"] else ""
        yield f"{pkg['id']:>4}  {pkg['status']:<8} {pkg['path']}{reason}"
    for path in result["unregistered"]:
        yield f"   -  unregistered {path}"


@archive_app.command("verify")
def verify_cmd(
    as_json: bool = typer.Option(False, "--json", help="Print JSON"),
) -> None:
    """Re-hash every registered package and name unregistered package files
    in the archive directory; exit 1 when anything is not ok."""
    from lib.archive import registry  # noqa: PLC0415
    result = registry.verify()
    _echo(result, as_json, _verify_lines)
    _exit_on_problems(result)


@archive_app.command("rm")
def rm_cmd(
    package_id: int = typer.Argument(..., help="Package id"),
    as_json: bool = typer.Option(False, "--json", help="Print JSON"),
) -> None:
    """Delete a restored package's file and registry row."""
    from lib.archive import registry  # noqa: PLC0415
    result = _guarded(registry.remove, package_id)
    _echo(result, as_json, lambda r: [f"removed {r['removed']}"])
