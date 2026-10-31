"""F193 §1 — prompts come in locales: which one a run uses, and how each
surface falls back when a locale has no (or a broken) version."""

from __future__ import annotations

import re

import pytest

from lib.auth import create_token
from lib.features import store as feature_store
from lib.orm import SessionLocal
from lib.orm.models.sync import Repo
from lib.orm.models.tasks import AgentTask
from lib.prompt_templates import (PromptTemplateError, get_template_by_slug,
                                  save_locale_body, seed_builtin_skeletons)
from lib.prompts import resolve
from lib.prompts.engine import variables_in
from lib.prompts.locale import ZH_CN, locale_for_language
from lib.prompts.registry import list_surfaces
from lib.prompts.surfaces.tasks import FINISH_SURFACE_ID, LAUNCH_SURFACE_ID
from lib.tasks import prompt_locale, run_prompt, runs, store

from tests.prompts.test_task_run_parity import _reference_finish

EDITOR = {"Authorization": f"Bearer {create_token(2, 'ed', 'editor')}"}

_EN_SENTENCES = (
    "This work was launched from a regin task.",
    "This run is a session of feature",
    "Before you run it",
    "Write everything meant for a person",
    "Comments left on this task that nobody has resolved.",
    "earlier comment",
)


@pytest.fixture
def project(tmp_db) -> int:
    with SessionLocal() as session:
        row = Repo(name="regin", path="/tmp/regin")
        session.add(row)
        session.commit()
        session.refresh(row)
        return row.id


def _set_project(project_id, **values):
    with SessionLocal() as session:
        repo = session.get(Repo, project_id)
        for key, value in values.items():
            setattr(repo, key, value)
        session.add(repo)
        session.commit()


def _task(*, project_id=None, feature_id=None, body="do the thing") -> dict:
    with SessionLocal() as session:
        row = AgentTask(title="t", body=body, status="idea", source="test",
                        feature_id=feature_id, project_id=project_id)
        session.add(row)
        session.commit()
        session.refresh(row)
        task_id = row.id
    return store.get_task(task_id)


def _task_run_surfaces():
    return [s for s in list_surfaces() if s.area == "task-run"]


def test_zh_project_prompt_all_chinese(project, monkeypatch):
    seed_builtin_skeletons()
    _set_project(project, output_language="简体中文")
    feature = feature_store.create("f")
    feature_store.set_project(feature.id, project)
    task = _task(project_id=project, feature_id=feature.id)
    monkeypatch.setattr(run_prompt, "_followup_rows",
                        lambda task_id: [(1, {})])
    monkeypatch.setattr(run_prompt, "_followup_lines",
                        lambda rows, fetchable: (["  [user] 先看这个\n"], 2))

    assert prompt_locale.resolve(project) == (ZH_CN, "inferred")
    prompt = runs._prompt(
        task, 7, {"worktree": {"branch": "f193", "base": "master"}})

    for sentence in _EN_SENTENCES:
        assert sentence not in prompt
    for zh in ("<feature>\n本次运行属于 feature",
               "<followup>\n这个任务上留下的",
               "（为放下内容省略了 2 条较早的评论；",
               "<finish>\n这项工作由一个 regin 任务启动。",
               "运行之前：把本次运行的工作合并回 `master`",
               "运行之后你的会话仍保持打开",
               "<language>\n所有写给人看的内容都用简体中文书写"):
        assert zh in prompt
    assert prompt.startswith("do the thing")


def test_en_prompt_byte_identical(project):
    """With no output language and no pinned locale, a run renders the frozen
    pre-locale reference — stored base rows and all."""
    seed_builtin_skeletons()
    task = _task(project_id=project)
    assert prompt_locale.resolve(project) == ("en", "base")
    assert runs._prompt(task, 7, None) == (
        "do the thing" + _reference_finish(task["id"], 7))


def test_explicit_prompt_locale_wins(project):
    _set_project(project, output_language="简体中文", prompt_locale="en")
    task = _task(project_id=project)

    preview = run_prompt.preview(task)

    assert (preview["locale"], preview["locale_source"]) == ("en", "project")
    prompt = preview["prompt"]
    assert "This work was launched from a regin task." in prompt
    assert prompt.endswith(
        "<language>\nWrite everything meant for a person in 简体中文: your "
        "replies, send_to_user messages, any spec or report you write, task "
        "comments, and the `--reason` of the finish command. Leave code, "
        "identifiers, commands, file paths and quoted output exactly as they "
        "are.\n</language>")


def test_missing_locale_falls_back_to_en(tmp_db):
    from lib.prompts.surfaces.memory import EXPAND_SURFACE_ID

    seed_builtin_skeletons()
    expand = next(s for s in list_surfaces() if s.id == EXPAND_SURFACE_ID)
    assert expand.default_body_for(ZH_CN) is None
    assert (resolve.render_surface(EXPAND_SURFACE_ID, {"query": "q"},
                                   locale=ZH_CN)
            == resolve.render_surface(EXPAND_SURFACE_ID, {"query": "q"}))


def test_broken_zh_edit_falls_back_to_builtin_zh(tmp_db, monkeypatch):
    seed_builtin_skeletons()
    from lib.orm.models.prompts import PromptTemplateBody

    # Stored directly: the save path refuses an unknown variable (I5), but a
    # row can still rot under a later surface change.
    with SessionLocal() as session:
        session.add(PromptTemplateBody(
            slug=FINISH_SURFACE_ID, locale=ZH_CN,
            body="{{nope}} {{session_end}}{{order}}{{finish_cmd}}",
            updated_at="2026-10-31T00:00:00+00:00"))
        session.commit()
    events = []

    class _Log:
        def write(self, event, **kw):
            events.append((event, kw))

    monkeypatch.setattr(resolve, "log", _Log())
    ctx = {"session_end": "S", "order": "O", "finish_cmd": "F"}

    out = resolve.render_surface(FINISH_SURFACE_ID, ctx, locale=ZH_CN)

    surface = next(s for s in list_surfaces() if s.id == FINISH_SURFACE_ID)
    assert out == resolve.render(surface.default_body_for(ZH_CN), ctx)
    assert out.startswith("<finish>\n这项工作由一个 regin 任务启动")
    assert [(e, kw["locale"]) for e, kw in events
            if e == "prompt_fell_back_to_default"] == [
        ("prompt_fell_back_to_default", ZH_CN)]


def test_zh_defaults_match_en_variables():
    surfaces = _task_run_surfaces()
    assert len(surfaces) >= 16
    for surface in surfaces:
        zh = surface.default_body_for(ZH_CN)
        assert zh is not None, surface.id
        assert set(variables_in(zh)) == set(variables_in(
            surface.default_body())), surface.id
        for var in surface.variables:
            assert var.description_for(ZH_CN) != var.description, (
                surface.id, var.name)
            assert re.search(r"[一-鿿]", var.description_for(ZH_CN))


@pytest.mark.parametrize("language,locale", [
    ("简体中文", ZH_CN), (" Chinese ", ZH_CN), ("ZH-cn", ZH_CN),
    ("zh-Hans", ZH_CN), ("中文", ZH_CN), ("English", None), ("", None)])
def test_language_aliases(language, locale):
    assert locale_for_language(language) == locale


def test_locale_save_rejects_missing_required_and_unknown(tmp_db):
    seed_builtin_skeletons()
    with pytest.raises(PromptTemplateError, match=r"\{\{finish\}\}"):
        save_locale_body(LAUNCH_SURFACE_ID, ZH_CN, "{{body}}")
    with pytest.raises(PromptTemplateError, match=r"\{\{nope\}\}"):
        save_locale_body(LAUNCH_SURFACE_ID, ZH_CN,
                         "{{body}}{{finish}}{{nope}}")


def test_locale_body_api_round_trip(flask_client, tmp_db):
    seed_builtin_skeletons()
    en_before = get_template_by_slug(FINISH_SURFACE_ID)["body"]
    url = f"/api/prompt-templates/{FINISH_SURFACE_ID}"

    got = flask_client.get(f"{url}?locale=zh-CN").get_json()["template"]
    assert got["body_source"] == "default"
    assert got["body"].startswith("<finish>\n这项工作")
    assert any("报告" in v["description"] for v in got["variables"])

    body = "完成：{{session_end}}{{order}}{{finish_cmd}}"
    saved = flask_client.patch(f"{url}?locale=zh-CN", json={"body": body},
                               headers=EDITOR).get_json()["template"]
    assert (saved["body"], saved["body_source"]) == (body, "stored")
    assert saved["locales"] == [ZH_CN]

    bad = flask_client.patch(url, json={"locale": "zh-CN", "body": "{{order}}"},
                             headers=EDITOR)
    assert bad.status_code == 400 and "{{finish_cmd}}" in bad.get_json()["error"]

    reset = flask_client.post(f"{url}/reset?locale=zh-CN", headers=EDITOR)
    assert reset.get_json()["template"]["body_source"] == "default"
    assert get_template_by_slug(FINISH_SURFACE_ID)["body"] == en_before
    assert flask_client.get(f"{url}?locale=xx").status_code == 400


def test_project_prompt_locale_api(flask_client, project):
    _set_project(project, output_language="简体中文")
    url = f"/api/projects/{project}/prompt-locale"
    view = flask_client.get(url).get_json()
    assert (view["prompt_locale"], view["inferred"], view["source"]) == (
        None, ZH_CN, "inferred")

    pinned = flask_client.patch(url, json={"prompt_locale": "en"},
                                headers=EDITOR).get_json()
    assert (pinned["prompt_locale"], pinned["effective"]) == ("en", "en")
    assert flask_client.patch(url, json={"prompt_locale": "fr"},
                              headers=EDITOR).status_code == 400
    cleared = flask_client.patch(url, json={"prompt_locale": None},
                                 headers=EDITOR).get_json()
    assert cleared["effective"] == ZH_CN


def test_project_task_prompts_flags_the_edited_locale(flask_client, project):
    seed_builtin_skeletons()
    _set_project(project, output_language="简体中文")
    url = f"/api/projects/{project}/task-prompts"
    view = flask_client.get(url).get_json()
    assert (view["locale"], view["source"]) == (ZH_CN, "inferred")
    slugs = [s["slug"] for s in view["surfaces"]]
    assert {s.id for s in _task_run_surfaces()} == set(slugs)
    assert not any(s["customized"] for s in view["surfaces"])

    save_locale_body(FINISH_SURFACE_ID, ZH_CN,
                     "完成：{{session_end}}{{order}}{{finish_cmd}}")
    edited = {s["slug"] for s in flask_client.get(url).get_json()["surfaces"]
              if s["customized"]}
    assert edited == {FINISH_SURFACE_ID}

    _set_project(project, prompt_locale="en")
    en = flask_client.get(url).get_json()
    assert en["locale"] == "en"
    assert not any(s["customized"] for s in en["surfaces"])
    assert flask_client.get("/api/projects/9999/task-prompts").status_code == 404
