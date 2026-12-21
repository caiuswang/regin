from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import yaml
from sqlmodel import select
from typer.testing import CliRunner

import lib.memory as memory
from cli.commands.memory import memory_app
from lib.memory.tree_io import DEFAULT_TREE_DIR, export_memory_tree
from lib.orm import SessionLocal
from lib.orm.models import GraphSnapshot, Repo
from lib.topics import core
from lib.topics.graph_io import load_authoritative_graph
from lib.topics.tree import build_tree
from lib.topics.validation import validate_topic


@pytest.fixture
def project(tmp_path):
    def register(name):
        root = tmp_path / name
        root.mkdir()
        with SessionLocal() as session:
            repo = Repo(name=name, path=str(root))
            session.add(repo)
            session.commit()
            return repo.id, root
    return register


def _run(root, plan, *, apply=False):
    path = root.parent / "seed-plan.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    args = ["init-project", "--plan", str(path)]
    if apply:
        args.append("--apply")
    result = CliRunner().invoke(memory_app, args)
    return result


def _seed(key="onboarding", topic="operations"):
    return {
        "key": key, "topicId": topic, "title": f"Reviewed {key}",
        "body": f"Reviewed lesson for {key}.", "sourceRef": f"handbook.md#{key}",
    }


def _plan(repo_id, seeds):
    return {
        "repoId": repo_id,
        "topics": [
            {"id": "operations", "label": "Operations", "parentId": "engineering"},
            {"id": "engineering", "label": "Engineering", "parentId": None},
        ],
        "memories": seeds,
    }


def _files(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _snapshot_count():
    with SessionLocal() as session:
        return len(session.exec(select(GraphSnapshot)).all())


def test_project_tree_guides_initialization_before_first_topic(project, tmp_memory_db):
    from lib.features.store import create

    repo_id, root = project("example")
    runner = CliRunner()
    args = ["index-root", "--project", str(repo_id)]
    empty = runner.invoke(memory_app, args)
    assert empty.exit_code == 1, empty.exception
    assert "init-project --plan" in empty.stdout and "--apply" in empty.stdout
    assert f"repoId 设为 {repo_id}" in empty.stdout
    assert not (root / ".regin").exists() and _snapshot_count() == 0

    feature = create("First rollout", project_id=repo_id)
    related = runner.invoke(memory_app, args)
    assert related.exit_code == 0, related.exception
    assert "关联需求" in related.stdout and "init-project" in related.stdout
    detail = runner.invoke(memory_app, ["index-fetch", f"feature:{feature.id}", *args[1:]])
    assert detail.exit_code == 0 and "First rollout" in detail.stdout

    assert _run(root, _plan(repo_id, [_seed()]), apply=True).exit_code == 0
    core.topic_split_dir(root).rename(root / "offline")
    snapshot = runner.invoke(memory_app, args)
    assert snapshot.exit_code == 0, snapshot.exception
    assert "Engineering" in snapshot.stdout and "init-project" not in snapshot.stdout


def test_memory_init_previews_and_bootstraps_project(project, tmp_memory_db):
    repo_id, root = project("example")
    plan = _plan(repo_id, [_seed()])

    preview = _run(root, plan)
    assert preview.exit_code == 0, preview.output
    assert "onboarding" in preview.stdout and "handbook.md#onboarding" in preview.stdout
    assert "topics: 2 to create" in preview.stdout
    assert not (root / ".regin").exists()
    assert not tmp_memory_db.exists()
    assert _snapshot_count() == 0

    applied = _run(root, plan, apply=True)
    assert applied.exit_code == 0, applied.output
    assert "project memories=1" in applied.stdout
    assert "seeds=1: 1 created, 0 reused" in applied.stdout
    assert _snapshot_count() == 1
    graph = load_authoritative_graph(root)
    assert build_tree(graph)["children"]["engineering"] == ["operations"]
    for topic_id, node in graph["topics"].items():
        assert not validate_topic(node, topic_id=topic_id, mode="approved")

    [path] = (root / DEFAULT_TREE_DIR).rglob("*.md")
    assert path.parent.relative_to(root / DEFAULT_TREE_DIR) == Path("engineering/operations")
    content = path.read_text(encoding="utf-8")
    frontmatter = yaml.safe_load(content.split("---")[1])
    assert frontmatter["scope"] == "repo:example"
    assert plan["memories"][0]["body"] in content
    result = CliRunner().invoke(memory_app, ["read", frontmatter["id"]])
    assert result.exit_code == 0, result.output
    assert "Source: handbook.md#onboarding" in result.stdout

    before = _files(root), tmp_memory_db.read_bytes(), _snapshot_count()
    preview = _run(root, plan)
    assert preview.exit_code == 0, preview.output
    assert "0 to create, 1 reused" in preview.stdout
    assert (_files(root), tmp_memory_db.read_bytes(), _snapshot_count()) == before


@pytest.mark.parametrize("problem, expected", [
    ("unknown_topic", "seed 'onboarding': conflict (unknown topic 'missing')"),
    ("unknown_parent", "topic 'operations': conflict (unknown parent 'missing')"),
    ("cycle", "parent cycle"),
    ("duplicate_key", "duplicate seed key"),
    ("duplicate_topic", "duplicate topic ID"),
    ("blank_source", "sourceRef must be non-empty"),
    ("missing_source", "sourceRef"),
    ("wrong_repo", "unregistered project"),
    ("missing_directory", "directory is unreadable"),
    ("conflicting_parent", "parent conflicts with approved topic"),
    ("unmatched_file", "tree conflict:"),
])
def test_memory_init_rejects_invalid_plan(project, tmp_memory_db, problem, expected):
    repo_id, root = project("example")
    plan = _plan(repo_id, [_seed(topic="missing" if problem == "unknown_topic" else "operations")])
    if problem == "unknown_parent":
        plan["topics"][0]["parentId"] = "missing"
    elif problem == "cycle":
        plan["topics"][1]["parentId"] = "operations"
    elif problem == "duplicate_key":
        plan["memories"].append(_seed())
    elif problem == "duplicate_topic":
        plan["topics"].append(plan["topics"][0])
    elif problem == "blank_source":
        plan["memories"][0]["sourceRef"] = " "
    elif problem == "missing_source":
        del plan["memories"][0]["sourceRef"]
    elif problem == "wrong_repo":
        plan["repoId"] += 100
    elif problem == "missing_directory":
        root.rmdir()
    elif problem == "conflicting_parent":
        graph = core.empty_graph(root)
        graph["topics"]["operations"] = {"label": "Keep my wording", "kind": "bucket"}
        core.save_graph(root, graph)
    elif problem == "unmatched_file":
        tree = root / DEFAULT_TREE_DIR
        tree.mkdir(parents=True)
        (tree / "notes.md").write_text("Human-authored notes", encoding="utf-8")

    before = _files(root), _snapshot_count()
    result = _run(root, plan, apply=True)
    assert result.exit_code == 1
    assert expected in result.output
    assert not tmp_memory_db.exists()
    assert (_files(root), _snapshot_count()) == before


def test_memory_init_repairs_partial_run(project, monkeypatch):
    repo_id, root = project("example")
    _, other = project("neighbor")
    graph = core.empty_graph(root)
    graph["topics"] = {"engineering": {"kind": "bucket", "label": "Human engineering"},
                       "operations": {"parent_id": "engineering", "label": "Human operations"}}
    core.save_graph(root, graph)
    topic_file = core.topic_split_dir(root) / "operations.json"
    topic_before = topic_file.read_bytes()
    wiki = core.topic_dir(root) / "wiki" / "operations.md"
    wiki.parent.mkdir()
    wiki.write_text("Hand-written wiki", encoding="utf-8")

    core.save_graph(other, {**graph, "repo": "neighbor"})
    other_id = memory.remember("Neighbor body", title="Neighbor", scope="repo:neighbor")
    memory.get_store().link_authoritative_topic(other_id, "operations")
    export_memory_tree(str(other), scope="repo:neighbor")
    other_before = _files(other), memory.get_store().get_dict(other_id)

    plan = _plan(repo_id, [_seed(), _seed("cleanup")])
    store = memory.get_store()
    remember = store.remember

    def fail_cleanup(payload, **kwargs):
        if payload.title == "Reviewed cleanup":
            raise OSError("simulated interruption")
        return remember(payload, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(store, "remember", fail_cleanup)
        failed = _run(root, plan, apply=True)
    assert failed.exit_code == 1
    assert "created seed 'onboarding'" in failed.stdout
    assert "seed 'cleanup' failed: simulated interruption" in failed.stderr
    [existing] = store.list_memories(scope="repo:example")
    store.update(existing["id"], title="Human onboarding", body="Human-edited memory")
    tags = existing["tags"]

    for reused in (1, 2):
        result = _run(root, plan, apply=True)
        assert result.exit_code == 0, result.output
        assert f"seeds=2: {2 - reused} created, {reused} reused" in result.stdout
        assert topic_file.read_bytes() == topic_before
        assert wiki.read_text(encoding="utf-8") == "Hand-written wiki"
        assert (_files(other), store.get_dict(other_id)) == other_before
        saved = {row["id"]: row for row in store.list_memories(scope="repo:example")}
        assert len(saved) == 2
        assert saved[existing["id"]]["body"] == "Human-edited memory"
        assert saved[existing["id"]]["tags"] == tags
        files = list((root / DEFAULT_TREE_DIR).rglob("*.md"))
        assert len(files) == 2
        assert any("Human-edited memory" in p.read_text() for p in files)
        assert {yaml.safe_load(p.read_text().split("---")[1])["id"] for p in files} == set(saved)


def test_memory_init_reports_empty_seed_plan(project):
    repo_id, root = project("example")
    plan = _plan(repo_id, [])

    result = _run(root, plan, apply=True)
    assert result.exit_code == 0, result.output
    assert "seeds=0" in result.stdout and "project memories=0" in result.stdout
    tree = root / DEFAULT_TREE_DIR
    assert tree.is_dir()
    assert not list(tree.rglob("*.md"))
    assert build_tree(load_authoritative_graph(root))["children"]["engineering"] == ["operations"]

    plan["memories"].append(_seed())
    result = _run(root, plan, apply=True)
    assert result.exit_code == 0, result.output
    assert "project memories=1" in result.stdout
    assert len(list(tree.rglob("*.md"))) == 1


def test_memory_init_concurrent_runs_reuse_seed(project):
    from lib.memory.project_init import ProjectSeedPlan, init_project

    repo_id, root = project("example")
    plan = ProjectSeedPlan.model_validate(_plan(repo_id, [_seed()]))

    def apply():
        lines = []
        assert init_project(plan, apply=True, report=lines.append)
        return lines

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(apply)
        second = pool.submit(apply)
        lines = first.result() + second.result()
    assert "seeds=1: 1 created, 0 reused" in lines
    assert "seeds=1: 0 created, 1 reused" in lines
    assert len(memory.get_store().list_memories(scope="repo:example")) == 1
    assert len(list((root / DEFAULT_TREE_DIR).rglob("*.md"))) == 1
