import json

import pytest
from typer.testing import CliRunner

import lib.memory as memory
from cli.app import app
from hook_manager.core import HookPayload
from hook_manager.handlers.memory_recall import _recall
from lib.features.store import create
from lib.memory.project_init import ProjectSeedPlan, init_project
from lib.memory.tree_io import DEFAULT_TREE_DIR
from lib.orm import SessionLocal
from lib.orm.models import Repo
from lib.settings import settings


runner = CliRunner()


def _cli(*args, code=0):
    result = runner.invoke(app, list(args))
    assert result.exit_code == code, (result.output, result.exception)
    return result.output


@pytest.fixture
def projects(tmp_path):
    repo_ids = []
    for name in ("alpha", "beta", "gamma"):
        root = tmp_path / name
        root.mkdir()
        with SessionLocal() as session:
            repo = Repo(name=name, path=str(root))
            session.add(repo)
            session.commit()
            repo_id = repo.id
        plan = ProjectSeedPlan.model_validate({
            "repoId": repo_id,
            "topics": [
                {"id": "operations", "label": f"{name} operations", "parentId": None},
                {"id": f"{name}-notes", "label": "Local notes", "parentId": "operations"},
            ],
            "memories": [{
                "key": "setup", "topicId": "operations", "title": f"{name} setup",
                "body": f"Private operating notes for {name}.", "sourceRef": "handbook.md",
            }],
        })
        reports = []
        assert init_project(plan, apply=True, report=reports.append), reports
        repo_ids.append(str(repo_id))
    return repo_ids


def _set_projects(feature, ids, *, code=0):
    return _cli("feature", "projects", feature, "--set", ids, "--json", code=code)


def _shared_memory(feature):
    result = _cli("memory", "remember", "Agreed settlement protocol for the rollout.",
                  "--title", "Use the settlement protocol", "--feature", feature)
    return result.split()[1]


def test_shared_feature_memory_is_discoverable_from_both_projects(projects, tmp_path,
                                                                  monkeypatch):
    alpha, beta, gamma = projects
    feature = str(create("Joint rollout", project_id=int(alpha)).id)
    _set_projects(feature, beta)
    memory_id = _shared_memory(feature)
    node = f"feature:{feature}"
    feature_link = f"[Feature #{feature}](/features/{feature})"

    global_id = memory.remember("Agreed settlement protocol for the rollout.",
                                title="Use the settlement protocol")
    memory.get_store().link_authoritative_topic(global_id, "operations", source="manual")
    memory.reflect()
    for project, own, other in ((alpha, "alpha", "beta"), (beta, "beta", "alpha")):
        root = _cli("memory", "index-root", "--project", project)
        assert "关联需求" in root and f"{own} operations" in root
        related = _cli("memory", "index-expand", "feature:related", "--project", project)
        assert node in related and feature_link in related
        shared = _cli("memory", "index-fetch", node, "--project", project)
        assert feature_link in shared and memory_id in shared
        local = _cli("memory", "index-fetch", "operations", "--project", project)
        assert f"{own} setup" in local and f"{other} setup" not in local
        assert global_id not in local and memory_id not in local
        _cli("memory", "index-fetch", f"{other}-notes", "--project", project, code=1)
        root_path = tmp_path / own
        _cli("memory", "export-tree", "--repo", str(root_path))
        [exported] = (root_path / DEFAULT_TREE_DIR).rglob("*.md")
        assert memory_id not in exported.read_text()

    assert "关联需求" not in _cli("memory", "index-root", "--project", gamma)
    _cli("memory", "index-fetch", node, "--project", gamma, code=1)
    _cli("memory", "index-fetch", node, "--scope", "all", code=1)
    assert memory_id not in _cli("memory", "index-fetch", memory.ORPHAN_NODE_ID,
                                 "--scope", "all")
    query = "settlement protocol"
    for args in ((), (query, "--fts-only")):
        hits = json.loads(_cli("memory", "recall", *args, "--feature", feature, "--json"))
        assert [hit["id"] for hit in hits] == [memory_id]
    assert "Agreed settlement protocol for the rollout." in _cli("memory", "read", memory_id)
    monkeypatch.setattr(settings.agent_memory, "auto_inject", True)
    monkeypatch.setattr(settings.agent_memory, "inject_dense_via_server", False)
    monkeypatch.setattr(settings.agent_memory, "inject_min_overlap", 0)
    monkeypatch.setattr(settings.agent_memory, "scope_policy", "global")
    injected, _, _ = _recall(HookPayload(event="UserPromptSubmit", prompt=query))
    assert [hit.memory["id"] for hit in injected] == [global_id]


def test_shared_feature_memory_tracks_explicit_membership(projects):
    alpha, beta, gamma = projects
    feature = str(create("Joint rollout", project_id=int(alpha)).id)
    node = f"feature:{feature}"
    expected = {"feature_id": int(feature), "project_id": int(alpha),
                "participant_ids": [int(alpha), int(beta)]}
    assert json.loads(_set_projects(feature, f"{alpha},{beta},{beta}")) == expected
    memory_id = _shared_memory(feature)
    unknown = "99999"
    assert f"unknown project(s): {unknown}" in _set_projects(feature, f"{gamma},{unknown}", code=2)
    assert json.loads(_cli("feature", "projects", feature, "--json")) == expected
    for project in (alpha, beta):
        assert memory_id in _cli("memory", "index-fetch", node, "--project", project)
    _cli("memory", "index-fetch", node, "--project", gamma, code=1)

    assert json.loads(_set_projects(feature, "")) == {
        **expected, "participant_ids": [int(alpha)]}
    assert "关联需求" not in _cli("memory", "index-root", "--project", beta)
    assert "no topic node" in _cli("memory", "index-fetch", node, "--project", beta, code=1)
    assert memory_id in _cli("memory", "index-fetch", node, "--project", alpha)
    assert memory_id in _cli("memory", "recall", "--feature", feature)
    assert "no feature" in _cli("memory", "remember", "orphan body", "--title", "Orphan",
                                "--feature", unknown, code=2)
