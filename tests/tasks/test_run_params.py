"""A rerun with different parameters is a run, not a child task (regin:82).

`params_json` / `autorun` lived on the task, so the only way to
attempt the same work with different parameters was to create another row —
which is how "a sub-task is a run" became a shape the model had to carry.
"""

from __future__ import annotations

import json

from lib.orm import SessionLocal
from lib.orm.models.tasks import AgentTask, AgentTaskRun
from lib.tasks import runs
from sqlmodel import select


def test_reparametrised_rerun_creates_a_run_not_a_task(tmp_db, native_task):
    """Two runs, two parameter sets, one task."""
    task_id = native_task(title="a task")

    first = runs.open_attempt(task_id, params={"model": "opus"})
    second = runs.open_attempt(task_id, params={"model": "haiku"})

    with SessionLocal() as session:
        rows = list(session.exec(
            select(AgentTaskRun).where(AgentTaskRun.task_id == task_id)
            .order_by(AgentTaskRun.id)).all())
        tasks = list(session.exec(select(AgentTask)).all())
    assert [row.id for row in rows] == [first["id"], second["id"]]
    assert [json.loads(row.params_json)["model"] for row in rows] == [
        "opus", "haiku"]
    assert [row.id for row in tasks] == [task_id]


def _settle(run_id: int, status: str) -> None:
    with SessionLocal() as session:
        row = session.get(AgentTaskRun, run_id)
        row.status = status
        session.add(row)
        session.commit()


def test_params_source_spans_the_whole_lifecycle(flask_client, native_task):
    """D370: the parameters stay readable after the armed attempt launches —
    they are what a rerun or a repeat fire spends next (`open_attempt`)."""
    task_id = native_task(title="a task")

    def source():
        res = flask_client.get(f"/api/tasks/{task_id}")
        assert res.status_code == 200
        return res.get_json()["params_source"]

    assert source() is None

    runs.arm(task_id, params={"model": "opus"}, autorun=1)
    armed = source()
    assert (armed["status"], armed["params"]["model"]) == ("armed", "opus")

    started = runs.open_attempt(task_id)
    assert (source()["id"], source()["status"]) == (started["id"], "starting")

    _settle(started["id"], "done")
    settled = source()
    assert (settled["id"], settled["status"], settled["params"]["model"]) == (
        started["id"], "done", "opus")
    assert flask_client.get(f"/api/tasks/{task_id}").get_json()["armed"] is None

    rerun = runs.open_attempt(task_id)
    assert rerun["params"]["model"] == settled["params"]["model"]

    _settle(rerun["id"], "done")
    runs.arm(task_id, params={"model": "haiku"}, autorun=0)
    assert (source()["status"], source()["params"]["model"]) == ("armed", "haiku")
