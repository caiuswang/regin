"""`regin extension list / install / trust / untrust / enable / disable /
apply-preset / apply-stage`."""

from __future__ import annotations

import json as _json
from typing import Optional

import typer

from cli.deps import require_db


extension_app = typer.Typer(
    name="extension",
    help="Workbench extensions: list, install, trust, enable per project",
    no_args_is_help=True,
)

_REPO_HELP = "Repo name, when more than one location could hold the id"


def _fail(exc: Exception) -> None:
    print(f"  error: {exc}")
    raise typer.Exit(1)


def _enabled_text(rows: list[dict]) -> str:
    if not rows:
        return "off"
    return ", ".join(
        f"{'all' if r['project_id'] is None else 'project ' + str(r['project_id'])}"
        f"={'on' if r['enabled'] else 'off'}" for r in rows)


def _print_row(row: dict) -> None:
    where = "user" if row["location"] == "user" else f"repo {row['repo']}"
    print(f"  {row['id']:<24} {row['state']:<11} {where:<20} "
          f"{row['version'] or '-':<8} {row['fingerprint'] or '-':<13} "
          f"{_enabled_text(row['enabled'])}")
    if row["code_changed"]:
        print("      code changed since it was trusted")
    if row["error"]:
        print(f"      invalid: {row['error']}")


@extension_app.command("list", help="Every extension in the user and repo locations")
@require_db
def cmd_list(
    json: bool = typer.Option(False, "--json", help="Emit machine-readable JSON."),
) -> None:
    from lib.workbench import extensions as ext

    rows = [ext.describe(e) for e in ext.discover()]
    if json:
        print(_json.dumps(rows))
        return
    if not rows:
        print(f"  no extensions (user location: {ext.user_dir()})")
        return
    for row in rows:
        _print_row(row)


@extension_app.command("install", help="Copy a folder, or clone a git URL, into the user location")
@require_db
def cmd_install(source: str = typer.Argument(..., help="Folder path or git URL")) -> None:
    from lib.workbench import extensions as ext

    try:
        installed = ext.install(source)
    except ext.ExtensionError as exc:
        _fail(exc)
    print(f"  installed {installed.id} → {installed.root} ({installed.state})")
    print(f"  enable it: regin extension enable {installed.id} --all")


@extension_app.command("trust", help="Let a repo extension's current code run (it runs with your privileges)")
@require_db
def cmd_trust(
    ext_id: str = typer.Argument(..., metavar="ID"),
    repo: Optional[str] = typer.Option(None, "--repo", help=_REPO_HELP),
) -> None:
    from lib.workbench import extensions as ext

    try:
        trusted = ext.trust(ext_id, repo)
    except ext.ExtensionError as exc:
        _fail(exc)
    print(f"  trusted {trusted.id} at {trusted.fingerprint[:12]} — its code "
          "runs in the page with the viewer's privileges")


@extension_app.command("untrust", help="Stop serving a repo extension's code")
@require_db
def cmd_untrust(
    ext_id: str = typer.Argument(..., metavar="ID"),
    repo: Optional[str] = typer.Option(None, "--repo", help=_REPO_HELP),
) -> None:
    from lib.workbench import extensions as ext

    try:
        ext.untrust(ext_id, repo)
    except ext.ExtensionError as exc:
        _fail(exc)
    print(f"  {ext_id} is discovered again")


def _scope(project: Optional[int], all_: bool) -> Optional[int]:
    if (project is None) == (not all_):
        _fail(ValueError("pass exactly one of --project ID or --all"))
    return project


def _set(ext_id: str, project: Optional[int], all_: bool, enabled: bool) -> None:
    from lib.workbench import extensions as ext

    scope = _scope(project, all_)
    try:
        ext.set_enabled(ext_id, scope, enabled)
    except ext.ExtensionError as exc:
        _fail(exc)
    where = "all projects" if scope is None else f"project {scope}"
    print(f"  {ext_id} {'enabled' if enabled else 'disabled'} for {where}")


@extension_app.command("enable", help="Switch an extension on for one project or all")
@require_db
def cmd_enable(
    ext_id: str = typer.Argument(..., metavar="ID"),
    project: Optional[int] = typer.Option(None, "--project", help="Repo id"),
    all_: bool = typer.Option(False, "--all", help="Every project without a row of its own"),
) -> None:
    _set(ext_id, project, all_, True)


@extension_app.command("disable", help="Switch an extension off for one project or all")
@require_db
def cmd_disable(
    ext_id: str = typer.Argument(..., metavar="ID"),
    project: Optional[int] = typer.Option(None, "--project", help="Repo id"),
    all_: bool = typer.Option(False, "--all", help="Every project without a row of its own"),
) -> None:
    _set(ext_id, project, all_, False)


def _apply(fn, ext_id: str, key: str, project: Optional[int]) -> dict:
    from lib.features import stages
    from lib.workbench import extensions as ext
    from lib.workbench import layout

    try:
        return fn(ext_id, key, project)
    except (ext.ExtensionError, layout.LayoutError, stages.StageError) as exc:
        _fail(exc)


@extension_app.command("apply-preset", help="Copy an extension's layout preset into a project's layout (replacing it)")
@require_db
def cmd_apply_preset(
    ext_id: str = typer.Argument(..., metavar="ID"),
    key: str = typer.Argument(..., metavar="KEY"),
    project: Optional[int] = typer.Option(None, "--project", help="Repo id; omit for the global layout"),
) -> None:
    from lib.workbench import data_contributions as data

    saved = _apply(data.apply_preset, ext_id, key, project)
    where = "the global layout" if project is None else f"project {project}"
    print(f"  {ext_id}.{key} copied into {where} (version {saved['version']})")


@extension_app.command("apply-stage", help="Copy an extension's stage template into a project's stages")
@require_db
def cmd_apply_stage(
    ext_id: str = typer.Argument(..., metavar="ID"),
    key: str = typer.Argument(..., metavar="KEY"),
    project: Optional[int] = typer.Option(None, "--project", help="Repo id; omit for the default stages"),
) -> None:
    from lib.workbench import data_contributions as data

    stage = _apply(data.apply_stage_template, ext_id, key, project)
    where = "the default stages" if project is None else f"project {project}"
    print(f"  stage {stage['key']} ({stage['role']}) added to {where}")
