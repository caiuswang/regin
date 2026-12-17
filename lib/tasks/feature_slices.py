"""A feature's slice table, as the operations a browser can ask for.

Each function here is the one the CLI verb of the same name reaches, so a
slice transcribed from the ledger and one transcribed from a terminal land
the same rows (feature #119 I1). Nothing is decided here that the modules
below it do not already decide: the table is parsed by `slice_table`,
refused by `slicing` and `transcribe`, armed by `arm` +
`store.arm_task`.

Arm parameters for a slice are *derived at read time* from its table row and
never stored (#119 D7): the table is the plan, and a copy kept on the task
would drift the first time someone edited the spec.
"""

from __future__ import annotations

import os
from typing import Optional

from lib.activity_log import get_activity_logger
from lib.agent_sdk import worktree
from lib.features import store as feature_store
from lib.orm import SessionLocal
from lib.orm.models.features import Feature
from lib.orm.models.sync import Repo
from lib.orm.models.tasks import AgentTask, TASK_STATUS_IDEA
from lib.settings import settings
from lib.tasks import arm as arm_module
from lib.tasks import rows as task_rows
from lib.tasks import runs, store
from lib.tasks.capture import CaptureRejected
from lib.tasks.slice_table import SliceRow, SliceTableError, parse_slice_table
from lib.specs.reader import read_spec
from lib.tasks.slicing import SlicingRefusal, check_slicing, preview
from lib.tasks.transcribe import (
    Transcription, TranscribeRefused, arm_proposal, branch_for, check_graph,
    default_branch_prefix, existing_slices, resolve_project, slice_of, transcribe,
)

log = get_activity_logger("tasks")


class SlicesRefused(ValueError):
    """The feature's state refuses the verb — the request itself was sound.

    `problems` carries the spec's `read_spec` problems when that is why."""

    def __init__(self, message: str, problems=()) -> None:
        super().__init__(message)
        self.problems = [p.to_dict() for p in problems]


class SlicesRejected(ValueError):
    """The request cannot be served as asked: a table that does not parse, a
    project with no command table, a malformed item list."""


class NoProposal(LookupError):
    """The task has no slice row to derive arm parameters from."""


def _rows_or_empty(body: str) -> list[SliceRow]:
    try:
        return parse_slice_table(body)
    except SliceTableError:
        return []


def _refusal(body: str, rows: list[SliceRow]) -> Optional[dict]:
    _, refused = preview(body)
    if refused is not None:
        return {"message": str(refused), "missing": list(refused.missing)}
    try:
        check_graph(rows)
    except TranscribeRefused as exc:
        return {"message": str(exc), "missing": [str(exc)]}
    return None


def report(feature_id: int) -> dict:
    """The feature's `SlicesReport`: whether its spec slices, its problems,
    and each row beside the task transcription made of it.

    The rows are read even when slicing is refused, so a table the author has
    already written stays visible while the reason it cannot be transcribed
    is fixed. `problems` is `read_spec`'s list — the one slice-check, preview
    and transcribe refuse on.
    """
    feature = feature_store.require(feature_id)
    body = feature.body or ""
    doc = read_spec(body)
    rows = _rows_or_empty(body)
    refusal = _refusal(body, rows)
    tasks = existing_slices(feature_id, rows) if rows else {}
    covered, total = doc.coverage()
    fixes = _fixes(tasks.values())
    return {
        "sliceable": refusal is None,
        "refusal": refusal,
        "problems": [problem.to_dict() for problem in doc.problems],
        "scenarios": {"covered": covered, "total": total},
        "rows": [_row_view(row, tasks.get(row.n), fixes) for row in rows],
    }


def _fixes(tasks) -> dict:
    """`{task_id: task row}` carrying `fixes_defects` / `fixes_open_defects`,
    derived from `defects.fix_task_id` the way `/api/tasks` rows are."""
    marked = task_rows.fix_defects([{"id": task.id} for task in tasks])
    return {row["id"]: row for row in marked}


def _row_view(row: SliceRow, task: Optional[AgentTask], fixes: dict) -> dict:
    fix = fixes.get(task.id, {}) if task is not None else {}
    return {
        "n": row.n, "title": row.title,
        "depends_on": [str(dep) for dep in row.depends_on],
        "tests": list(row.tests),
        "base": row.base, "skill": row.skill,
        "task_id": task.id if task is not None else None,
        "task_status": task.status if task is not None else None,
        "fixes_defects": fix.get("fixes_defects", []),
        "fixes_open_defects": fix.get("fixes_open_defects", []),
    }


def _repo_root(feature: Feature) -> str:
    """Where the feature's command table lives: its project's repo, else
    this install's own checkout."""
    if feature.project_id is not None:
        with SessionLocal() as session:
            repo = session.get(Repo, feature.project_id)
        if repo is not None and repo.path:
            return repo.path
    return os.fspath(settings.project_root)


def default_tail_base(feature_id: int) -> str:
    return f"f{feature_id}/integration"


def integration_branch(feature: Feature) -> str:
    return feature.branch or default_tail_base(feature.id)


def _start_point(feature: Feature, root) -> str:
    if feature.project_id is not None:
        with SessionLocal() as session:
            repo = session.get(Repo, feature.project_id)
        if repo is not None and repo.default_branch:
            return repo.default_branch
    return worktree.default_base(root)


def _slice_feature(task_id) -> Optional[Feature]:
    task = _get_task(task_id) if isinstance(task_id, int) else None
    ident = slice_of(task) if task is not None else None
    return feature_store.get(ident[0]) if ident is not None else None


def ensure_integration_base(task_id, fields: dict) -> None:
    """Create the feature's integration branch when a slice is armed on it.

    The slice table names `f<id>/integration` as every slice's base, but no
    step before the first launch ever made that branch, so arming the table
    as written was refused until the operator ran `git branch` by hand. Only
    the feature's own integration branch is created — any other unknown base
    is still a typo, and `check_target` still refuses it.
    """
    feature = _slice_feature(task_id)
    if feature is None:
        return
    params = fields["params"]
    base = ((params.get("worktree") or {}).get("base") or "").strip()
    if base != integration_branch(feature):
        return
    try:
        root = worktree.repo_root(params.get("cwd")
                                  or str(settings.project_root))
        if worktree.create_branch(root, base, _start_point(feature, root)):
            log.write("integration_branch_created", feature_id=feature.id,
                      branch=base)
    except worktree.WorktreeRefused:
        return


def transcribe_feature(feature_id: int, *,
                       branch_prefix: Optional[str] = None) -> Transcription:
    """`regin task transcribe`, for any caller — CLI, MCP, API and the UI
    button all land here, so the slicing gate runs on every path before a
    single task is written."""
    feature = feature_store.require(feature_id)
    if not (feature.body or "").strip():
        raise SlicesRefused(
            f"feature #{feature_id} has no spec — the slice table is the plan "
            "and there is nowhere else to read it from")
    try:
        check_slicing(feature.body)
    except SlicingRefusal as exc:
        raise SlicesRefused(str(exc), exc.problems) from exc
    return transcribe(
        feature_id, feature.body,
        branch_prefix=branch_prefix or default_branch_prefix(feature_id))


def transcription_summary(result: Transcription) -> dict:
    by_action: dict[str, list] = {"created": [], "updated": []}
    refused = []
    for outcome in result.outcomes:
        if outcome.action in by_action:
            by_action[outcome.action].append(outcome.task_id)
        elif outcome.action == "refused":
            refused.append({"n": outcome.n, "reason": outcome.detail})
    return {**by_action, "refused": refused,
            "slices": result.to_json_obj()["slices"]}


def _get_task(task_id: int) -> Optional[AgentTask]:
    with SessionLocal() as session:
        return session.get(AgentTask, task_id)


def proposal_for_task(task_id: int) -> dict:
    """The arm parameters the task's slice row proposes, read now.

    `NoProposal` when the task is not a transcribed slice, or its row has
    left the table since — a proposal for a row the plan no longer carries
    would be a plan nobody wrote.
    """
    task = _get_task(task_id)
    ident = slice_of(task) if task is not None else None
    if ident is None:
        raise NoProposal(f"task #{task_id} is not a transcribed slice")
    feature_id, n = ident
    feature = feature_store.get(feature_id)
    rows = _rows_or_empty(feature.body or "") if feature is not None else []
    row = next((r for r in rows if r.n == n), None)
    if row is None:
        raise NoProposal(
            f"feature #{feature_id}'s slice table no longer has a row {n}")
    with SessionLocal() as session:
        repo = resolve_project(session, row, task, feature.project_id)
        proposed = arm_proposal(
            row, branch=branch_for(row, default_branch_prefix(feature_id)), repo=repo)
    return {"project_id": proposed["project_id"], "cwd": proposed["cwd"],
            "branch": proposed["worktree"]["branch"],
            "base": proposed["worktree"]["base"],
            "skill": proposed["skill"]["name"]}


def arm_slices(feature_id: int, items) -> dict:
    """Arm each listed idea slice with its own parameters. Never runs one.

    Per item, not all-or-nothing: a refused row is named with its reason and
    the rest are armed, so the operator fixes one row rather than re-sending
    every other. Arming does call `fire_if_ready`, exactly as a single arm
    does — a slice whose dependencies already landed is released by its edge,
    which is the grant — but a slice with no dependencies is never started.
    """
    feature_store.require(feature_id)
    if not isinstance(items, list) or not items:
        raise SlicesRejected("items must be a non-empty list")
    armed: list[int] = []
    refused: list[dict] = []
    dropped: list[dict] = []
    for item in items:
        task_id = item.get("task_id") if isinstance(item, dict) else None
        refusal = _arm_one(feature_id, task_id, item, dropped)
        if refusal is None:
            armed.append(task_id)
        else:
            reason, field = refusal
            refused.append({"task_id": task_id, "field": field,
                            "reason": reason})
    log.write("slices_armed", feature_id=feature_id, armed=len(armed),
              refused=len(refused))
    out = {"armed": armed, "refused": refused}
    if dropped:
        out["dropped"] = dropped
    return out


def _arm_refusal(feature_id: int, task_id) -> Optional[str]:
    if not isinstance(task_id, int) or isinstance(task_id, bool):
        return "task_id must be an integer"
    task = _get_task(task_id)
    if task is None:
        return f"no task #{task_id}"
    ident = slice_of(task)
    if ident is None or ident[0] != feature_id:
        return f"task #{task_id} is not a slice of feature #{feature_id}"
    if task.status != TASK_STATUS_IDEA:
        return (f"{ident[1]} is {task.status} — only an idea slice is armed "
                "here; re-arm it from its task page")
    return None


def _arm_one(feature_id: int, task_id, item,
             dropped: list[dict]) -> Optional[tuple[str, Optional[str]]]:
    """`(reason, field)` for a refused row, None once it is armed. Fields the
    provider does not declare are appended to `dropped`."""
    refusal = _arm_refusal(feature_id, task_id)
    if refusal is not None:
        return refusal, "task_id"
    try:
        fields = arm_module.parse_arm(
            {k: v for k, v in item.items() if k != "task_id"})
        lost = arm_module.take_dropped(fields)
        ensure_integration_base(task_id, fields)
        arm_module.check_target(fields)
    except CaptureRejected as exc:
        return str(exc), exc.field
    try:
        store.arm_task(task_id, **fields)
    except store.TransitionRejected as exc:
        return str(exc), "status"
    if lost:
        dropped.append({"task_id": task_id, "fields": lost})
    try:
        runs.fire_if_ready(task_id)
    except Exception:  # noqa: BLE001 — a launch fault is not a failed arm
        log.error("task_fire_failed", task_id=task_id, exc_info=True)
    return None
