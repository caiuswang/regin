"""Project memory initialization CLI."""

from pathlib import Path

import typer

from ._common import memory_app


@memory_app.command("init-project")
def cmd_init_project(
    plan: Path = typer.Option(..., "--plan", help="Reviewed JSON project seed plan."),
    apply: bool = typer.Option(False, "--apply", help="Apply the plan and export the tree."),
) -> None:
    """Preview an initialization plan, or apply it with --apply.

    The JSON plan contains repoId, topics, and memories. Each topic provides
    id, label, and parentId (null for a root). Each memory provides a stable
    key, topicId, title, body, and an approved sourceRef. Use an empty memories
    array when sources are pending. Reapply the same plan to repair an
    interruption and export the project's .regin/memory/tree/ again.
    """
    from lib.memory.project_init import ProjectSeedPlan, init_project

    try:
        seed_plan = ProjectSeedPlan.model_validate_json(plan.read_bytes(), strict=True)
        ok = init_project(seed_plan, apply=apply, report=typer.echo)
    except Exception as exc:
        typer.echo(f"project initialization failed: {exc}", err=True)
        raise typer.Exit(1) from None
    if not ok:
        raise typer.Exit(1)
