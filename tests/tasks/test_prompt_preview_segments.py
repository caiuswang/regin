"""F193 S3 — the preview's `segments`, and the draft preview a composer calls."""

from __future__ import annotations

import pytest
from sqlmodel import func, select

from lib.auth import create_token
from lib.defects import store as defect_store
from lib.features import store as feature_store
from lib.orm import SessionLocal
from lib.orm.models.prompts import PromptTemplate
from lib.orm.models.sync import Repo
from lib.orm.models.tasks import AgentTask
from lib.prompts.registry import get_surface
from lib.prompts.surfaces.tasks import LAUNCH_SURFACE_ID
from lib.tasks import run_prompt, store

EDITOR = {"Authorization": f"Bearer {create_token(2, 'ed', 'editor')}"}


@pytest.fixture
def project(tmp_db) -> int:
    with SessionLocal() as session:
        row = Repo(name="regin", path="/tmp/regin")
        session.add(row)
        session.commit()
        session.refresh(row)
        return row.id


def _set_language(project_id: int, value: str) -> None:
    with SessionLocal() as session:
        repo = session.get(Repo, project_id)
        repo.output_language = value
        session.add(repo)
        session.commit()


def _feature(project_id: int) -> int:
    feature = feature_store.create("f")
    feature_store.set_project(feature.id, project_id)
    return feature.id


def _task(**fields) -> dict:
    with SessionLocal() as session:
        row = AgentTask(title="t", body="do the thing", status="idea",
                        source="test", **fields)
        session.add(row)
        session.commit()
        session.refresh(row)
        task_id = row.id
    return store.get_task(task_id)


def _task_count() -> int:
    with SessionLocal() as session:
        return session.exec(select(func.count()).select_from(AgentTask)).one()


def _assert_attributed(body: dict) -> None:
    segments = body["segments"]
    assert "".join(s["text"] for s in segments) == body["prompt"]
    assert all(s["text"] for s in segments)
    assert all(get_surface(s["surface"]) is not None for s in segments)


def _finish_cmd_segments(body: dict) -> list[dict]:
    return [s for s in body["segments"]
            if "task finish" in s["text"] and "--run" in s["text"]]


def _surfaces(body: dict) -> set[str]:
    return {s["surface"] for s in body["segments"]}


def _by_variable(body: dict, variable: str) -> list[tuple[str, str]]:
    return [(s["surface"], s["text"]) for s in body["segments"]
            if s["variable"] == variable]


@pytest.mark.parametrize("language", ["", "简体中文"])
def test_preview_segments_rejoin_and_attribute(flask_client, project,
                                               language):
    _set_language(project, language or None)
    feature_id = _feature(project)
    task = _task(project_id=project, feature_id=feature_id)
    defect = defect_store.record("broken", feature_id=feature_id)
    defect_store.set_fix_item(defect.id, task["id"])

    body = flask_client.get(
        f"/api/tasks/{task['id']}/prompt-preview").get_json()

    _assert_attributed(body)
    assert body["locale"] == ("zh-CN" if language else "en")
    finish = _finish_cmd_segments(body)
    assert [(s["surface"], s["variable"]) for s in finish] == [
        ("task-run-finish", "finish_cmd")]
    assert finish[0]["text"] == run_prompt._finish_command(task["id"], None)
    expected = {"task-run-feature", "task-run-finish-order-defects",
                "task-run-references", LAUNCH_SURFACE_ID}
    if language:
        expected.add("task-run-language")
    assert expected <= _surfaces(body)
    assert _by_variable(body, "body") == [(LAUNCH_SURFACE_ID, "do the thing")]


def test_preview_prompt_is_the_untraced_launch_prompt(flask_client, project):
    task = _task(project_id=project, feature_id=_feature(project))

    body = flask_client.get(
        f"/api/tasks/{task['id']}/prompt-preview").get_json()

    plain = run_prompt._prompt(task, None)
    assert type(plain) is str
    assert body["prompt"] == plain


def test_reappended_finish_still_rejoins(flask_client, project):
    with SessionLocal() as session:
        row = session.exec(select(PromptTemplate).where(
            PromptTemplate.slug == LAUNCH_SURFACE_ID)).one()
        row.body = "{{body}}"
        session.add(row)
        session.commit()
    task = _task(project_id=project)

    body = flask_client.get(
        f"/api/tasks/{task['id']}/prompt-preview").get_json()

    _assert_attributed(body)
    assert body["prompt"].startswith("do the thing\n\n")
    assert [s["variable"] for s in _finish_cmd_segments(body)] == [
        "finish_cmd"]


def test_draft_preview_creates_no_task(flask_client, project):
    feature_id = _feature(project)
    before = _task_count()

    resp = flask_client.post("/api/tasks/prompt-preview", headers=EDITOR,
                             json={"project_id": project,
                                   "feature_id": feature_id,
                                   "body": "draft idea", "kind": "build"})

    assert resp.status_code == 200
    body = resp.get_json()
    assert _task_count() == before
    _assert_attributed(body)
    assert {"prompt", "segments", "locale", "locale_source", "language",
            "language_source"} <= set(body)
    assert body["prompt"].startswith("draft idea")
    assert f"#{feature_id}" in body["prompt"]
    assert "task finish '<task id>'" not in body["prompt"]
    assert "task finish <task id> --run <run id>" in body["prompt"]
    assert "task-run-feature" in _surfaces(body)


def test_draft_preview_takes_the_feature_project(flask_client, project):
    _set_language(project, "简体中文")
    feature_id = _feature(project)

    body = flask_client.post("/api/tasks/prompt-preview", headers=EDITOR,
                             json={"feature_id": feature_id}).get_json()

    assert (body["locale"], body["locale_source"]) == ("zh-CN", "inferred")


@pytest.mark.parametrize("payload, field", [
    ({"feature_id": 999999}, "feature_id"),
    ({"project_id": 999999}, "project_id"),
    ({"kind": "fix"}, "kind"),
    ({"title": "x"}, "title"),
])
def test_draft_preview_rejects_bad_fields(flask_client, project, payload,
                                          field):
    before = _task_count()
    resp = flask_client.post("/api/tasks/prompt-preview", headers=EDITOR,
                             json=payload)
    assert resp.status_code == 400
    assert resp.get_json()["field"] == field
    assert _task_count() == before
