"""`regin workbench show / apply / reset` — a project's workbench layout."""

from __future__ import annotations

import json as _json
from pathlib import Path
from typing import Optional

import typer

from cli.deps import require_db


workbench_app = typer.Typer(
    name="workbench",
    help="Show, apply or reset a project's workbench layout (workbench-layout/v1)",
    no_args_is_help=True,
)

_PROJECT_HELP = "Repo id; omit for the global layout every project inherits"


def _scope(project: Optional[int]) -> str:
    return f"project {project}" if project is not None else "global"


@workbench_app.command("show", help="Print the stored layout and what each slot renders")
@require_db
def cmd_show(
    project: Optional[int] = typer.Option(None, "--project", help=_PROJECT_HELP),
    json: bool = typer.Option(False, "--json", help="Emit machine-readable JSON."),
) -> None:
    import yaml

    from lib.workbench import layout

    try:
        row = layout.stored(project)
        resolved = layout.effective(project)
    except layout.LayoutError as exc:
        print(f"  error: {exc}")
        raise typer.Exit(1)
    if json:
        print(_json.dumps({"layout": row and row["layout"],
                           "version": row and row["version"],
                           "effective": resolved}))
        return
    if row is None:
        print(f"  {_scope(project)}: no stored layout")
    else:
        print(f"  {_scope(project)} layout, version {row['version']}:")
        print(yaml.safe_dump(row["layout"], sort_keys=False).rstrip())
    print("  effective:")
    for slot, value in resolved["slots"].items():
        print(f"    {slot}: {', '.join(value['order']) or '(empty)'}")


@workbench_app.command("apply", help="Replace the layout with a YAML or JSON file")
@require_db
def cmd_apply(
    file: Path = typer.Option(..., "--file", exists=True, dir_okay=False,
                              help="A workbench-layout/v1 document"),
    project: Optional[int] = typer.Option(None, "--project", help=_PROJECT_HELP),
) -> None:
    import yaml

    from lib.workbench import layout

    try:
        doc = yaml.safe_load(file.read_text())
        current = layout.stored(project)
        saved = layout.save(project, doc,
                            current["version"] if current else None)
    except yaml.YAMLError as exc:
        print(f"  error: {file} is not YAML: {exc}")
        raise typer.Exit(1)
    except layout.LayoutError as exc:
        print(f"  error ({exc.field}): {exc}")
        raise typer.Exit(1)
    print(f"  applied {file} to {_scope(project)} (version {saved['version']})")


@workbench_app.command("reset", help="Drop the stored layout; it resolves to the next layer")
@require_db
def cmd_reset(
    project: Optional[int] = typer.Option(None, "--project", help=_PROJECT_HELP),
) -> None:
    from lib.workbench import layout

    try:
        dropped = layout.reset(project)
    except layout.LayoutError as exc:
        print(f"  error: {exc}")
        raise typer.Exit(1)
    nxt = "the global layout" if project is not None else "core defaults"
    print(f"  {_scope(project)}: {'reset' if dropped else 'no stored layout'}"
          f" — resolves to {nxt}")
