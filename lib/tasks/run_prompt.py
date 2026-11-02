"""What a task run is launched with: the prompt text assembled from the task,
its feature, spec, tracker and follow-ups, plus the launch kwargs and images.
"""

from __future__ import annotations

import shlex
import sys
from typing import Optional

from lib.activity_log import get_activity_logger
from lib.agent_sdk import worktree
from lib.comments import attachments as comment_attachments
from lib.comments import store as comments
from lib.orm.models.comments import RESOLUTION_OPEN, SUBJECT_TASK
from lib.orm.models.tasks import TASK_KIND_SPEC
from lib.refs.grammar import RefError, format_label, parse_refs
from lib.settings import settings
from lib.tasks import attachments
from lib.tasks.integrations import registry


log = get_activity_logger("tasks")


PROMPT_MAX = 8000


# A comment is already capped at `COMMENT_BODY_MAX`, but the number of threads
# is not, so an unresolved conversation could otherwise crowd out the task.
FOLLOWUP_MAX = 8000


REFERENCES_MAX = 20


# `one_shot` is absent on purpose: a task run is always launched steerable, and
# an armed `one_shot` ends it on the agent's report instead (`run_ending`).
_LAUNCH_DEFAULTS: dict = {"cwd": None, "model": "", "effort": "",
                          "permission_mode": "", "env": {}}


RUN_ID_PLACEHOLDER = "<run id>"
TASK_ID_PLACEHOLDER = "<task id>"


def _finish_command(task_id: Optional[int], run_id: Optional[int]) -> str:
    """The exact shell command the agent runs to report its work finished.

    The task id leads because it is the one the agent and operator see on the
    session; the attempt id rides as `--run` so a resumed or retried session
    still settles exactly its own attempt, and the pair is checked server-side.

    Built from the server's own interpreter and CLI path rather than a bare
    `regin`, so it works in a worktree, under any cwd, and whether or not the
    agent's PATH has regin on it — the same reason
    `topics.proposal_external._finish_command` builds its own.
    """
    cli = settings.project_root / "cli" / "regin.py"
    parts = [sys.executable, str(cli), "task", "finish"]
    command = " ".join(shlex.quote(part) for part in parts)
    task = TASK_ID_PLACEHOLDER if task_id is None else shlex.quote(str(task_id))
    command = f"{command} {task} --run"
    # A preview of an attempt not yet armed has no run row to name; the
    # placeholder goes in unquoted so it reads as a slot, not as an argument.
    run = RUN_ID_PLACEHOLDER if run_id is None else shlex.quote(str(run_id))
    return f"{command} {run}"


# Not `--file -`: printed as a ready command, it gets run with nothing piped in.
SPEC_FILE_PLACEHOLDER = "<file holding the revised spec>"


def _cli_command(*parts: str) -> str:
    """A `regin <…>` command as the prompt must write it — the server's own
    interpreter and CLI path, for the same reason `_finish_command` does it:
    the agent's cwd is a worktree and its PATH may not carry regin at all."""
    cli = settings.project_root / "cli" / "regin.py"
    argv = [sys.executable, str(cli), *parts]
    return " ".join(shlex.quote(part) for part in argv)


def _open_fix_defects(task_id: int) -> list[int]:
    """Open defects that name this task as the work that closes them."""
    from lib.defects import store as defect_store  # noqa: PLC0415
    from lib.orm.models.defects import STATUS_OPEN  # noqa: PLC0415

    return sorted(row.id for row in defect_store.by_fix_item(task_id)
                  if row.status == STATUS_OPEN)


def _close_defect_command(defect_id: int) -> str:
    return (_cli_command("defects", "close", str(defect_id), "--check")
            + " '<the check that would have caught it>'")


def _defects_named(ids: list[int]) -> str:
    refs = ", ".join(f"#{i}" for i in ids)
    return f"defect {refs}" if len(ids) == 1 else f"defects {refs}"


def _defects_order(task_id: Optional[int]) -> str:
    """The close step a fix task's run must take before it finishes.

    Closing is the agent's act, not a side effect of the finish: `close`
    demands the check that would have caught the bug, which no status
    transition can supply. So the run is handed the exact command, and
    `finish_run` refuses a done report while the defect is still open.
    """
    from lib.prompts import render_surface  # noqa: PLC0415
    from lib.prompts.surfaces.tasks import (  # noqa: PLC0415
        FINISH_ORDER_DEFECTS_SURFACE_ID)

    ids = _open_fix_defects(task_id) if task_id is not None else []
    if not ids:
        return ""
    return "\n" + render_surface(FINISH_ORDER_DEFECTS_SURFACE_ID, {
        "defects": _defects_named(ids),
        "close_cmds": "\n".join(f"   {_close_defect_command(i)}"
                                for i in ids)})


def _finish_block(run_id: Optional[int], task_id: int, linked: bool = False,
                  base: str = "", one_shot: bool = False) -> str:
    """The `<finish>` instruction appended to a run's launch prompt.

    The command is written out literally, not left to an env var, so a session
    resumed later — with none of the launch's environment — can still report.

    A linked run is additionally told to update its issue *first*. The signal
    is what makes regin re-read the tracker, so an agent that reports before
    it records leaves regin holding the state from before its own work. An
    unlinked run is told nothing about a tracker: there is no issue to update,
    and the instruction would be noise it has to resolve.

    A native run is told to merge its slice back first instead. Its work only
    reaches the rest of the feature through that merge, so a run reporting
    finished on an unmerged branch releases its dependents onto a base that
    does not carry it. The base branch is named when the run was armed with
    one; without it the instruction still stands, unnamed.

    `one_shot` (Auto close) decides what the agent is told about its session
    after the report: it closes after that turn, or it stays open.
    """
    from lib.prompts import render_surface  # noqa: PLC0415
    from lib.prompts.surfaces.tasks import (  # noqa: PLC0415
        FINISH_BASE_UNNAMED_SURFACE_ID, FINISH_ORDER_LINKED_SURFACE_ID,
        FINISH_ORDER_NATIVE_SURFACE_ID, FINISH_SESSION_CLOSES_SURFACE_ID,
        FINISH_SESSION_STAYS_SURFACE_ID, FINISH_SURFACE_ID)

    if linked:
        order = render_surface(FINISH_ORDER_LINKED_SURFACE_ID, {})
    else:
        target = (f"`{base}`" if base
                  else render_surface(FINISH_BASE_UNNAMED_SURFACE_ID, {}))
        order = render_surface(FINISH_ORDER_NATIVE_SURFACE_ID,
                               {"target": target})
    order += _defects_order(task_id)
    session_end = render_surface(
        FINISH_SESSION_CLOSES_SURFACE_ID if one_shot
        else FINISH_SESSION_STAYS_SURFACE_ID, {})
    return "\n\n" + render_surface(
        FINISH_SURFACE_ID,
        {"session_end": session_end, "order": order,
         "finish_cmd": _finish_command(task_id, run_id)})


def _tracker_block(feature) -> str:
    """The `<tracker>` instruction for a run of a remotely-tracked feature.

    Identity, not content: the issue's description is deliberately not
    repeated, because the feature already carries it as its spec and a second
    copy is either duplication or a stale contradiction of one. The agent that
    needs the body reads it where it is current.

    It hangs off the FEATURE rather than off the task, which is what the
    redesign moved: a link used to live on a task, so which issue a run
    belonged to depended on which of a feature's tasks launched it.

    Empty — not an empty block — for a native feature, so its run's prompt is
    exactly what it was.
    """
    if feature is None or not feature.external_ref:
        return ""
    from lib.prompts import render_surface  # noqa: PLC0415
    from lib.prompts.surfaces.tasks import TRACKER_SURFACE_ID  # noqa: PLC0415

    return "\n\n" + render_surface(TRACKER_SURFACE_ID, {
        "tracker_name": registry.display_name(feature.origin),
        "external_ref": feature.external_ref,
        "external_url": feature.external_url or ""})


def _followup_rows(task_id: int) -> list[tuple[int, dict]]:
    """Every comment on this task's unresolved threads, oldest first.

    Only this task's own threads. A parent's comments are addressed to the
    feature, and a child's run is one concrete piece of work — threading the
    feature's whole discussion through every round is how a prompt rots.

    Chronological across threads and within them, because an appended
    instruction corrects the ones before it and no other order preserves that.
    """
    threads = [row for row
               in comments.thread_with_comments(SUBJECT_TASK, str(task_id))
               if row["resolution_state"] == RESOLUTION_OPEN]
    threads.sort(key=lambda row: (row["created_at"] or "", row["id"]))
    return [(thread["id"], comment)
            for thread in threads
            for comment in sorted(thread["comments"],
                                  key=lambda row: (row["created_at"] or "",
                                                   row["id"]))]


def _followup_line(thread_id: int, comment: dict, previous,
                   fetchable: dict[int, list[tuple[int, str]]]) -> str:
    """One comment, labelled by who wrote it, with a blank line where one
    conversation ends and the next begins.

    The thread id is on every line, not just the first of a run: it is the
    handle the reply command takes, and a run whose oldest comments were
    dropped to fit could otherwise be shown a continuation line with no id
    anywhere above it.

    An attachment of this comment that does not ride the launch — a file,
    or a picture the launch had no room for — is named at the end of its line
    with the call that fetches it.
    """
    gap = "\n" if previous not in (None, thread_id) else ""
    fetch = "".join(
        f" (attachment:{idx}{' ' + name if name else ''} — "
        f"attachment_get(owner=\"comment\", owner_id={comment['id']}, "
        f"idx={idx}))"
        for idx, name in fetchable.get(comment["id"], []))
    return (f"{gap}  [thread {thread_id} · {comment['author_kind']}] "
            f"{comment['body'].strip()}{fetch}\n")


def _followup_lines(rows: list[tuple[int, dict]],
                    fetchable: dict[int, list[tuple[int, str]]]
                    ) -> tuple[list[str], int]:
    """The rendered comments that fit in `FOLLOWUP_MAX`, and how many were
    dropped to make them fit.

    The oldest go first — a later comment corrects an earlier one, so losing
    the correction is the one loss that changes the instruction. The newest is
    kept unconditionally even when it alone overruns: a bound that can deliver
    nothing is worse than one that overshoots by one comment.
    """
    lines: list[str] = []
    previous = None
    for thread_id, comment in rows:
        lines.append(_followup_line(thread_id, comment, previous, fetchable))
        previous = thread_id
    dropped = 0
    while len(lines) > 1 and sum(len(line) for line in lines) > FOLLOWUP_MAX:
        lines.pop(0)
        dropped += 1
    return lines, dropped


def _followup_block(task_id: Optional[int]) -> str:
    """The `<followup>` instruction: what was said on the task after it ran.

    This is the only thing `resolution_state` has ever done. A thread stays
    here on every run until somebody resolves it — delivery does not consume
    it, because an instruction the agent has not acted on yet is not an
    instruction it has dealt with, and regin cannot tell the two apart.

    Empty — not an empty block — when nothing is open, so a run of a task
    nobody commented on carries the prompt it always did.
    """
    if task_id is None:
        return ""
    rows = _followup_rows(task_id)
    _, fetchable = _comment_image_plan(task_id, rows)
    lines, dropped = _followup_lines(rows, fetchable)
    if not lines:
        return ""
    from lib.prompts import render_surface  # noqa: PLC0415
    from lib.prompts.locale import BASE_LOCALE, current_locale  # noqa: PLC0415
    from lib.prompts.surfaces.tasks import (  # noqa: PLC0415
        FOLLOWUP_OMITTED_SURFACE_ID, FOLLOWUP_SURFACE_ID)

    english_plural = dropped != 1 and current_locale() == BASE_LOCALE
    omitted = "\n" + render_surface(
        FOLLOWUP_OMITTED_SURFACE_ID,
        {"dropped": dropped, "plural": "s" if english_plural else ""}
    ) + "\n" if dropped else ""
    return "\n\n" + render_surface(FOLLOWUP_SURFACE_ID, {
        "comments": "".join(lines).lstrip("\n"),
        "omitted": omitted,
        "comment_cmd": _cli_command("task", "comment", "<thread id>",
                                    "--body", "<what you did about it>",
                                    "--resolve")})


def _feature_block(task: dict) -> str:
    """The `<feature>` instruction: which feature this run's session counts
    under.

    The attribution itself needs no act from the agent — the lane reads it off
    the run row through the task. What only the agent can do is blame a defect,
    so the block is mostly the command for that, with the id filled in.
    """
    feature_id = task.get("feature_id")
    if feature_id is None:
        return ""
    from lib.features import store as feature_store  # noqa: PLC0415
    from lib.prompts import render_surface  # noqa: PLC0415
    from lib.prompts.surfaces.tasks import FEATURE_SURFACE_ID  # noqa: PLC0415

    feature = feature_store.get(feature_id)
    named = f"#{feature_id}" + (f" ({feature.title})" if feature else "")
    return "\n\n" + render_surface(FEATURE_SURFACE_ID, {
        "feature_named": named, "feature_id": feature_id,
        "spec_cmd": _cli_command("feature", "spec", str(feature_id),
                                 "--file", SPEC_FILE_PLACEHOLDER),
        "images": _feature_images_line(feature_id)})


def _feature_images_line(feature_id: int) -> str:
    """The feature's attachments by name, and how to fetch one — the launch
    attaches none of them."""
    from lib.features import attachments as feature_attachments  # noqa: PLC0415
    from lib.prompts import render_surface  # noqa: PLC0415
    from lib.prompts.surfaces.tasks import (  # noqa: PLC0415
        FEATURE_IMAGES_SURFACE_ID)

    held = feature_attachments.list_for(feature_id)
    if not held:
        return ""
    return "\n" + render_surface(FEATURE_IMAGES_SURFACE_ID, {
        "attachments": "\n".join(f"  {row['idx']} {row['filename']}"
                                 for row in held),
        "attachment_cmd": _cli_command("feature", "attachment",
                                       str(feature_id), "<N>")})


def _stage_prompt(stage: Optional[dict], context: dict) -> str:
    """The stage's own prompt rendered, or "" when it has none or it fails."""
    from lib.prompts.engine import PromptRenderError  # noqa: PLC0415
    from lib.prompts.resolve import render_body  # noqa: PLC0415

    if not stage or not stage["prompt_body"]:
        return ""
    try:
        return render_body(stage["prompt_body"], context)
    except PromptRenderError as exc:
        log.write("stage_prompt_fell_back_to_default",
                  stage=stage["key"], error=str(exc))
        return ""


def _stage_block(task: dict, feature) -> str:
    """The step's stage prompt, for a feature step only.

    Keyed on the declared stage and `kind`, never on the title: "write the
    spec and do not build" used to be typed into titles by hand. The stage's
    own prompt row wins; a spec-role step without one is told the
    `task-run-spec` surface; anything else is told nothing. A stage prompt that
    fails to render degrades to that same default rather than breaking the run.
    """
    feature_id = task.get("feature_id")
    if feature_id is None:
        return ""
    from lib.features import stages  # noqa: PLC0415
    from lib.prompts import render_surface  # noqa: PLC0415
    from lib.prompts.surfaces.tasks import SPEC_SURFACE_ID  # noqa: PLC0415

    stage = stages.resolve(feature.project_id if feature else None,
                           task.get("stage_key"), include_archived=True)
    named = f"#{feature_id}" + (f" ({feature.title})" if feature else "")
    context = {
        "feature_named": named,
        "spec_cmd": _cli_command("feature", "spec", str(feature_id),
                                 "--file", SPEC_FILE_PLACEHOLDER),
        "stage_label": stage["label"] if stage else "",
    }
    text = _stage_prompt(stage, context)
    if not text and task.get("kind") == TASK_KIND_SPEC:
        text = render_surface(SPEC_SURFACE_ID, context)
    return "\n\n" + text if text else ""


def _cited_refs(task: dict, feature) -> list[str]:
    """Every reference the task's text cites — its body, or its title when it
    has none and the title is what the run is told — then every defect the
    task is the fix for, then each one its feature's spec adds, once, in order
    of first appearance.

    The whole body is read, not its `PROMPT_MAX` cut: a reference past the cut
    is the one whose text the run never sees, so its line is the only trace of
    it the run gets. The linked defects come from the pointer, not the text: a
    defect linked after the body was written, or to a task typed by hand, is
    cited nowhere, and closed ones stay listed so the run knows what is
    already done. They precede the spec's so `REFERENCES_MAX` never cuts them.
    """
    spec = feature.body if feature is not None else None
    own = (task.get("body") or "").strip() or task.get("title")
    cited = [ref.ref for ref in parse_refs(own)]
    cited += _linked_defects(task.get("id"))
    cited += [ref.ref for ref in parse_refs(spec)]
    return list(dict.fromkeys(cited))


def _linked_defects(task_id: Optional[int]) -> list[str]:
    from lib.defects import store as defect_store  # noqa: PLC0415

    if task_id is None:
        return []
    ids = sorted(row.id for row in defect_store.by_fix_item(task_id))
    return [f"defect:{defect_id}" for defect_id in ids]


def _project_of(task: dict, feature) -> Optional[int]:
    if task.get("project_id") is not None:
        return task["project_id"]
    return feature.project_id if feature is not None else None


def _resolved(refs: list[str], project_id: Optional[int]) -> dict:
    """`resolve_refs` for the run's own agent, which reads sessions as the
    operator does."""
    from lib.refs.resolve import resolve_refs  # noqa: PLC0415

    try:
        return resolve_refs(refs, project_id=project_id,
                            can_read_sessions=True)
    except RefError:
        # A project id carries no foreign key. A repo dropped since the task
        # was filed only unscopes its file lines; it must not stop the launch.
        return resolve_refs(refs, can_read_sessions=True)


def _read_command(kind: str, key: str) -> str:
    argv = {"feature": ("feature", "spec", key),
            "task": ("task", "show", key),
            "session": ("trace", "dump", key, "--index"),
            "memory": ("memory", "read", key)}.get(kind)
    return _cli_command(*argv) if argv else ""


def _defect_facts(key: str) -> list[str]:
    from lib.defects import fix_items  # noqa: PLC0415
    from lib.defects import attachments as defect_attachments  # noqa: PLC0415
    from lib.defects import store as defect_store  # noqa: PLC0415

    try:
        facts = fix_items.facts(defect_store.get(int(key)))
    except defect_store.DefectError:
        return []
    held = defect_attachments.list_for(int(key))
    if held:
        named = ", ".join(f"{row['idx']} {row['filename']}" for row in held)
        facts.append(f"attachments {named} — read one: "
                     + _cli_command("defects", "attachment", key, "<N>"))
    return facts


def _reference_line(ref: str, item: Optional[dict]) -> str:
    """One reference as the run reads it: what it is now, and how to read the
    rest. A defect has no read command, so its line carries the symptom whole
    and the facts a fix task's body cites rather than copies — its
    attachments as the command that fetches each.
    """
    if item is None:
        return f"- {ref} — not found"
    kind = item["kind"]
    if kind == "file":
        where = f" in project {item['project']}" if item["project"] else ""
        return " ".join(f"- file {item['title']}{where}".splitlines())
    title = " ".join(item["title"].split())
    head = format_label(kind, item["key"]) + (f" 「{title}」" if title else "")
    details = _defect_facts(item["key"]) if kind == "defect" else []
    read = _read_command(kind, item["key"])
    line = " — ".join([f"- {head}", _state(item), *details])
    return " ".join((line + (f" — read: {read}" if read else "")).splitlines())


def _state(item: dict) -> str:
    kind = item["kind"]
    facts = [kind]
    if item["status"]:
        facts.append(("stage " if kind == "feature" else "status ")
                     + item["status"])
    if kind == "defect" and item["feature_id"] is not None:
        facts.append(f"feature #{item['feature_id']}")
    return ", ".join(facts)


def _references_block(task: dict, feature) -> str:
    """The `<references>` instruction: what the task and its feature's spec
    point at, resolved at launch rather than copied, so it cannot drift from
    what it names.

    Empty — not an empty block — when nothing is cited, so such a run carries
    the prompt it always did.
    """
    refs = _cited_refs(task, feature)
    if not refs:
        return ""
    from lib.prompts import render_surface  # noqa: PLC0415
    from lib.prompts.surfaces.tasks import (  # noqa: PLC0415
        REFERENCES_SURFACE_ID)

    shown = refs[:REFERENCES_MAX]
    items = _resolved(shown, _project_of(task, feature))
    lines = [_reference_line(ref, items.get(ref)) for ref in shown]
    more = len(refs) - len(shown)
    if more:
        lines.append(f"… and {more} more reference{'' if more == 1 else 's'}")
    return "\n\n" + render_surface(REFERENCES_SURFACE_ID,
                                   {"lines": "\n".join(lines)})


def _language_block(task: dict, feature) -> str:
    """The `<language>` instruction, or "" when no output language is set —
    so a run under neither a project nor a global language carries the prompt
    it always did."""
    from lib.tasks import output_language  # noqa: PLC0415

    language, _ = output_language.resolve(_project_of(task, feature))
    if not language:
        return ""
    from lib.prompts import render_surface  # noqa: PLC0415
    from lib.prompts.surfaces.tasks import LANGUAGE_SURFACE_ID  # noqa: PLC0415

    return "\n\n" + render_surface(LANGUAGE_SURFACE_ID, {"language": language})


def _prompt(task: dict, run_id: Optional[int],
            params: Optional[dict] = None) -> str:
    """The sentence a run is launched with, plus how to report it finished.

    A task's images are NOT named here. They travel beside this text as content
    blocks (`supervisor.launch_run(images=…)`), so the prompt stays the idea as
    it was captured — and an attempt re-reads whatever the task carries *now*,
    which is what makes editing an image after the first failed run mean
    something. Its other files cannot ride as content blocks, so they are
    listed after the body with the command that fetches one
    (`_task_files_block`).

    The title is a shelf label written for the board, not an instruction, so it
    is left out whenever a body exists; only a bodyless task falls back to it
    for want of anything else to say.

    An armed skill goes in front as the provider's invocation
    (`_invocation`), so the run opens by following that procedure with the
    idea as its subject.

    Every block after the body is appended *after* the `PROMPT_MAX` cut, never
    inside it: truncation is a property of the captured idea, and a body long
    enough to reach the limit would otherwise silently eat the instructions —
    including the one that lets the task ever complete.

    `<followup>` sits after `<tracker>` so a linked task reads the external
    issue as the source of truth first, and the local unresolved comments as
    what was additionally said here.

    None of the wording is here: every block is a prompt surface under the
    `task-run` area (`lib/prompts/surfaces/tasks.py`), so an operator changes
    what a run is told without changing this file. The order is the envelope's
    to decide, which is why even the assembly renders through a template.
    """
    from lib.features import store as feature_store  # noqa: PLC0415
    from lib.prompts.locale import using_locale  # noqa: PLC0415
    from lib.tasks import prompt_locale  # noqa: PLC0415

    feature = (feature_store.get(task["feature_id"])
               if task.get("feature_id") is not None else None)
    locale, _ = prompt_locale.resolve(_project_of(task, feature))
    with using_locale(locale):
        return _prompt_in_locale(task, feature, run_id, params)


def _prompt_in_locale(task: dict, feature, run_id: Optional[int],
                      params: Optional[dict]) -> str:
    body = (task.get("body") or "").strip()
    text = body or task["title"]
    remote = bool(feature is not None and feature.external_ref)
    from lib.prompts import render_surface  # noqa: PLC0415
    from lib.prompts.surfaces.tasks import LAUNCH_SURFACE_ID  # noqa: PLC0415

    finish = _finish_block(run_id, task["id"], linked=remote,
                           base=_armed_base(params),
                           one_shot=bool((params or {}).get("one_shot")))
    prompt = render_surface(LAUNCH_SURFACE_ID, {
        "invocation": _invocation(params or {}),
        "body": text[:PROMPT_MAX] + _task_files_block(task.get("id")),
        "tracker": _tracker_block(feature),
        "followup": _followup_block(task["id"]),
        "feature": _feature_block(task),
        "spec": _stage_block(task, feature),
        "references": _references_block(task, feature),
        "finish": finish,
        "language": _language_block(task, feature)})
    # An envelope edited to drop `{{finish}}` renders fine — a *missing*
    # placeholder is not a render error, so `render_surface` never falls back —
    # and produces a task that can never complete. Every other block is the
    # operator's to remove; this one is the control instruction regin needs
    # back, so it is re-appended rather than silently lost.
    return prompt if finish in prompt else prompt + finish


def preview(task: dict) -> dict:
    """What `_prompt` would launch this task with now, without launching.

    Read-only by construction: the armed row is read, never written, and no
    worktree is resolved — `_launch_kwargs` is what creates one, and it is not
    called here. A task with no armed attempt has no run id yet, so the finish
    command names a placeholder instead.
    """
    from lib.tasks import runs  # noqa: PLC0415

    armed = runs.armed_attempt(task["id"])
    return _preview(task, armed["id"] if armed else None,
                    armed["params"] if armed else None)


def draft_preview(draft: dict) -> dict:
    """`preview` for a task not yet filed: the same envelope, with the task and
    run ids as placeholders and nothing on the task's own threads or defects,
    since there is no row for any of them to hang off."""
    task = {"id": None, "title": "", "body": draft.get("body") or "",
            "kind": draft.get("kind"), "project_id": draft.get("project_id"),
            "feature_id": draft.get("feature_id"),
            "stage_key": draft.get("stage_key")}
    return _preview(task, None, None)


def _preview(task: dict, run_id: Optional[int],
             params: Optional[dict]) -> dict:
    """The prompt and its `segments` from one render, so the two can never
    disagree (F193 I8)."""
    from lib.features import store as feature_store  # noqa: PLC0415
    from lib.prompts.segments import segments_of, tracing_segments  # noqa: PLC0415
    from lib.prompts.surfaces.tasks import LAUNCH_SURFACE_ID  # noqa: PLC0415
    from lib.tasks import output_language, prompt_locale  # noqa: PLC0415

    feature = (feature_store.get(task["feature_id"])
               if task.get("feature_id") is not None else None)
    project_id = _project_of(task, feature)
    language, source = output_language.resolve(project_id)
    locale, locale_source = prompt_locale.resolve(project_id)
    with tracing_segments():
        prompt = _prompt(task, run_id, params)
    segments = [seg.as_dict() for seg in segments_of(prompt, LAUNCH_SURFACE_ID)]
    return {"prompt": str(prompt),
            "segments": segments,
            "catalog": _catalog(segments),
            "language": language, "language_source": source,
            "locale": locale, "locale_source": locale_source,
            "run_id_placeholder": run_id is None}


def _catalog(segments: list[dict]) -> dict[str, dict]:
    """Label and variable descriptions for every surface the segments name."""
    from lib.prompts.registry import get_surface  # noqa: PLC0415

    surfaces = (get_surface(sid) for sid in {s["surface"] for s in segments})
    return {s.id: s.catalog_entry() for s in surfaces if s is not None}


def _armed_base(params: Optional[dict]) -> str:
    """The branch this run's worktree was cut from, as the prompt should name.

    Read only when a branch was armed too: `_launch_kwargs` builds a worktree
    only for an armed branch, so a lone `base` belongs to no tree this run is
    in — naming it would tell the agent to merge into a branch it was never
    based on.
    """
    spec = (params or {}).get("worktree")
    if not isinstance(spec, dict) or not spec.get("branch"):
        return ""
    base = spec.get("base")
    return base if isinstance(base, str) else ""


def _invocation(params: dict) -> str:
    """The armed skill's lines in front of the idea, in the armed provider's
    own invocation syntax (`AgentProvider.skill_invocation`)."""
    skill = (params or {}).get("skill") or {}
    name = skill.get("name")
    if not name:
        return ""
    from lib.providers.registry import build_provider  # noqa: PLC0415
    provider = build_provider(params.get("provider") or "claude")
    return provider.skill_invocation(name, skill.get("args") or "",
                                     list(skill.get("also") or []))


def _launch_kwargs(params: dict) -> dict:
    """The armed parameters, in `supervisor.launch_run`'s own vocabulary.

    A worktree is resolved here rather than at arm time because the tree has to
    exist for *this* attempt: the branch a task was armed with may have been
    removed between arming and running, and `ensure_worktree` is the launch
    route's own answer to that.
    """
    kwargs = {name: params.get(name) or default
              for name, default in _LAUNCH_DEFAULTS.items()}
    kwargs["env"] = dict(kwargs["env"])
    spec = params.get("worktree") or {}
    worktree.check_target(kwargs["cwd"], spec.get("branch") or "",
                          spec.get("base") or "")
    if spec.get("branch"):
        anchor = kwargs["cwd"] or str(settings.project_root)
        created = worktree.ensure_worktree(anchor, spec["branch"],
                                           spec.get("base") or "")
        kwargs["cwd"] = created["path"]
    return kwargs


def _comment_image_plan(task_id: int, rows: list[tuple[int, dict]]
                        ) -> tuple[list[tuple[int, int]],
                                   dict[int, list[tuple[int, str]]]]:
    """Which open-thread comment attachments ride the launch, and which are
    left for the run to fetch: `([(comment_id, idx), …],
    {comment_id: [(idx, filename), …]})`.

    Only images can ride. The task's own images take the
    `prompt_images_max_count` budget first; comment images fill what is left
    in (thread id, comment id, idx) order — a fixed order, so the prompt's
    fetch lines and the images actually sent are two readings of one plan. A
    file is always fetched, and named by its filename since nothing else in
    the prompt says what it is. `rows` are `_followup_rows`, so a resolved
    thread contributes nothing either way.
    """
    room = settings.prompt_images_max_count - sum(
        row["kind"] == "image" for row in attachments.list_for(task_id))
    sent: list[tuple[int, int]] = []
    fetchable: dict[int, list[tuple[int, str]]] = {}
    for _, comment_id, idx, kind, name in sorted(
            (thread_id, comment["id"], item["idx"], item.get("kind"),
             item.get("filename") or "")
            for thread_id, comment in rows
            for item in comment.get("attachments") or []):
        if kind == "image" and len(sent) < room:
            sent.append((comment_id, idx))
        else:
            fetchable.setdefault(comment_id, []).append(
                (idx, name if kind != "image" else ""))
    return sent, fetchable


def _task_files_block(task_id: Optional[int]) -> str:
    """The task's non-image attachments by name and size, with the command
    that fetches one. Empty when it has none."""
    if task_id is None:
        return ""
    files = [row for row in attachments.list_for(task_id)
             if row["kind"] != "image"]
    if not files:
        return ""
    from lib.prompts import render_surface  # noqa: PLC0415
    from lib.prompts.surfaces.tasks import (  # noqa: PLC0415
        TASK_ATTACHMENTS_SURFACE_ID)

    return "\n\n" + render_surface(TASK_ATTACHMENTS_SURFACE_ID, {
        "attachments": "\n".join(
            f"  {row['idx']} {row['filename']} ({_size(row['byte_size'])})"
            for row in files),
        "attachment_cmd": _cli_command("task", "attachment", str(task_id),
                                       "<N>")})


def _size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 ** 2:
        return f"{n / 1024:.1f} KB"
    return f"{n / 1024 ** 2:.1f} MB"


def _launch_images(task: dict) -> list[dict]:
    """The task's own images, then its open threads' comment images as far as
    the image ceiling allows — never its feature's.

    A feature's mockups are cited by its spec as `![](image:N)` and fetched on
    demand (`_feature_images_line`): attaching all of them made every run of a
    feature-attributed task — a defect fix, a chore — pay for pictures it never
    cited, and re-read them on every attempt (#257).
    """
    sent, _ = _comment_image_plan(task["id"], _followup_rows(task["id"]))
    return (attachments.payload_for(task["id"])
            + comment_attachments.payloads(sent))
