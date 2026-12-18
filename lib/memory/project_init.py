"""Validate and apply an operator-reviewed project memory seed plan."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from typing import Callable
from uuid import NAMESPACE_URL, uuid5

import portalocker
from pydantic import BaseModel, ConfigDict
from sqlalchemy import inspect
from sqlmodel import Session, create_engine, select

from lib.memory import get_store
from lib.memory.engine import memory_db_path
from lib.memory.models import SOURCE_REF_TAG_PREFIX, Memory, MemoryInput
from lib.memory.tree_io import (
    DEFAULT_TREE_DIR, ProjectTreeConflict, check_project_tree, export_memory_tree,
)
from lib.orm import SessionLocal
from lib.orm.models import Repo
from lib.topics import core
from lib.topics.graph_io import import_from_disk, load_graph_from_snapshot


class SeedTopic(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    parentId: str | None

    def node(self) -> dict:
        return {
            "label": self.label, "parent_id": self.parentId,
            "kind": "bucket" if self.parentId is None else "leaf",
            "intent": self.label, "status": "active", "refs": [],
        }


class SeedMemory(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    topicId: str
    title: str
    body: str
    sourceRef: str

    def memory_id(self, repo_id: int) -> str:
        return uuid5(NAMESPACE_URL, f"regin:project-memory:{repo_id}:{self.key}").hex


class ProjectSeedPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    repoId: int
    topics: list[SeedTopic]
    memories: list[SeedMemory]


def _get_project(repo_id: int) -> tuple[str, Path]:
    with SessionLocal() as session:
        repo = session.get(Repo, repo_id)
        if repo is None:
            raise ValueError(f"unregistered project {repo_id}")
        name, path = repo.name, Path(repo.path).resolve()
    if not path.is_dir() or not os.access(path, os.R_OK | os.X_OK):
        raise ValueError(f"project {repo_id} directory is unreadable: {path}")
    for directory in (path / ".regin", core.topic_dir(path),
                      core.topic_split_dir(path), (path / DEFAULT_TREE_DIR).parent):
        if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
            raise ValueError(f"project {repo_id} directory conflict: {directory}")
    return name, path


def _read_graph(repo_id: int, root: Path) -> tuple[dict, set[str], bool]:
    on_disk = core.graph_exists(root)
    if on_disk or core.topic_path(root).exists():
        base = core.load_graph(root)
    else:
        base = load_graph_from_snapshot(repo_id) or core.empty_graph(root)
    overlay = core.load_local_graph(root)
    graph = core.merge_graphs(base, overlay)
    return graph, set(overlay["deleted_topics"]), on_disk


def _read_memories(scope: str, ids: set[str]) -> tuple[dict[str, Memory], set[str]]:
    path = Path(memory_db_path()).resolve()
    if not path.exists():
        return {}, set()
    engine = create_engine(f"sqlite:///{path.as_uri()}?mode=ro&uri=true")
    try:
        with Session(engine) as session:
            if not inspect(session.connection()).has_table(Memory.__tablename__):
                return {}, set()
            saved = session.exec(select(Memory).where(Memory.id.in_(ids))).all()
            visible = session.exec(select(Memory.id).where(
                Memory.scope == scope, Memory.status == "active",
                Memory.is_test == 0, Memory.kind != "digest")).all()
    finally:
        engine.dispose()
    return {row.id: row for row in saved}, set(visible)


def _invalid_parent(topic_id: str, topics: dict) -> str | None:
    seen = {topic_id}
    parent = topics[topic_id].get("parent_id")
    while parent is not None:
        if parent in seen:
            return f"parent cycle at {parent!r}"
        if parent not in topics:
            return f"unknown parent {parent!r}"
        seen.add(parent)
        parent = topics[parent].get("parent_id")
    return None


def _review_topics(plan: ProjectSeedPlan, existing: dict,
                   deleted: set[str]) -> tuple[dict[str, dict], dict[str, str]]:
    proposed = dict(existing)
    errors = {}
    counts = Counter(topic.id for topic in plan.topics)
    for topic in plan.topics:
        tid = topic.id
        if counts[tid] > 1:
            errors[tid] = "duplicate topic ID"
        elif not core._valid_id(tid):
            errors[tid] = "invalid topic ID"
        elif not topic.label.strip():
            errors[tid] = "empty label"
        elif tid in deleted:
            errors[tid] = "topic was removed in the local graph"
        elif tid in existing and existing[tid].get("parent_id") != topic.parentId:
            errors[tid] = f"parent conflicts with approved topic ({existing[tid].get('parent_id')!r})"
        else:
            proposed.setdefault(tid, topic.node())
    for topic in plan.topics:
        if topic.id not in errors and (reason := _invalid_parent(topic.id, proposed)):
            errors[topic.id] = reason
    return proposed, errors


def _review_seeds(plan: ProjectSeedPlan, topics: dict,
                  saved: dict[str, Memory], scope: str) -> dict[str, str]:
    errors = {}
    counts = Counter(seed.key for seed in plan.memories)
    for seed in plan.memories:
        row = saved.get(seed.memory_id(plan.repoId))
        if counts[seed.key] > 1:
            errors[seed.key] = "duplicate seed key"
        elif not all(text.strip() for text in (seed.key, seed.title, seed.body, seed.sourceRef)):
            errors[seed.key] = "key, title, body and sourceRef must be non-empty"
        elif seed.topicId not in topics:
            errors[seed.key] = f"unknown topic {seed.topicId!r}"
        elif row is not None and row.scope != scope:
            errors[seed.key] = f"memory ID already belongs to {row.scope}"
    return errors


def _seed_sources(seed: SeedMemory, row: Memory | None) -> list[str]:
    if row is None:
        return [seed.sourceRef]
    return [
        tag.removeprefix(SOURCE_REF_TAG_PREFIX)
        for tag in json.loads(row.tags or "[]") if tag.startswith(SOURCE_REF_TAG_PREFIX)
    ]


def _report_plan(plan, existing, saved, topic_errors, seed_errors, scope, report) -> None:
    for topic in plan.topics:
        status = "existing" if topic.id in existing else "create"
        if topic.id in topic_errors:
            status = f"conflict ({topic_errors[topic.id]})"
        report(f"topic {topic.id!r}: {status}")
    for seed in plan.memories:
        mid = seed.memory_id(plan.repoId)
        row = saved.get(mid)
        status = f"existing ({row.status})" if row is not None else "create"
        if seed.key in seed_errors:
            status = f"conflict ({seed_errors[seed.key]})"
        source_row = row if row is not None and row.scope == scope else None
        report(f"seed {seed.key!r}: {status} [{mid}] source={_seed_sources(seed, source_row)}")


def _apply_topics(root, graph, on_disk, missing, report) -> None:
    if not on_disk:
        try:
            core.write_graph_to_disk(root, {**graph, "topics": {
                tid: node for tid, node in graph["topics"].items() if tid not in missing
            }})
        except OSError as exc:
            raise ValueError(f"approved graph creation failed: {exc}") from exc
    for tid in missing:
        try:
            core.write_split_topic(root, tid, graph["topics"][tid])
        except OSError as exc:
            raise ValueError(f"topic {tid!r} failed: {exc}") from exc
        report(f"created topic {tid!r}")


def _apply_seeds(plan, scope, saved, report) -> None:
    store = get_store()
    for seed in plan.memories:
        mid = seed.memory_id(plan.repoId)
        if mid in saved:
            continue
        try:
            store.remember(MemoryInput(
                title=seed.title, body=seed.body, scope=scope,
                tags=[SOURCE_REF_TAG_PREFIX + seed.sourceRef],
            ), memory_id=mid, topic_id=seed.topicId)
        except Exception as exc:
            raise ValueError(f"seed {seed.key!r} failed: {exc}") from exc
        report(f"created seed {seed.key!r} [{mid}]")


def _snapshot_and_export(plan, root, scope, saved, report) -> None:
    sync = import_from_disk(root, reason="project_memory_init")
    if sync["state"] not in {"seeded", "imported", "in_sync"}:
        raise ValueError(f"approved graph snapshot failed: {sync['state']}")
    _apply_seeds(plan, scope, saved, report)
    try:
        counts = export_memory_tree(str(root), scope=scope, preserve_unmatched=True)
    except OSError as exc:
        raise ValueError(f"Markdown tree export failed at {root / DEFAULT_TREE_DIR}: {exc}") from exc
    report(f"project memories={counts['canonical']} stubs={counts['stub']}")


def init_project(plan: ProjectSeedPlan, *, apply: bool,
                 report: Callable[[str], None]) -> bool:
    name, root = _get_project(plan.repoId)
    scope = f"repo:{name}"
    tree = root / DEFAULT_TREE_DIR
    report(f"project {plan.repoId} ({name}) {root}")
    report(f"Markdown tree: {tree}")
    lock_id = hashlib.sha256(os.fsencode(root)).hexdigest()
    lock_path = Path(tempfile.gettempdir()) / f"regin-memory-init-{lock_id}.lock"
    with (lock_path.open("a") if apply else nullcontext()) as lock:
        if lock is not None:
            portalocker.lock(lock, portalocker.LOCK_EX)
        graph, deleted, on_disk = _read_graph(plan.repoId, root)
        existing = graph["topics"]
        topics, topic_errors = _review_topics(plan, existing, deleted)
        saved, visible = _read_memories(scope, {m.memory_id(plan.repoId) for m in plan.memories})
        seed_errors = _review_seeds(plan, topics, saved, scope)
        _report_plan(plan, existing, saved, topic_errors, seed_errors, scope, report)
        try:
            check_project_tree(tree, scope, visible)
        except ProjectTreeConflict as exc:
            report(str(exc))
            return False
        if topic_errors or seed_errors:
            return False
        missing = sorted(topics.keys() - existing.keys())
        if apply:
            _apply_topics(root, {**graph, "topics": topics}, on_disk, missing, report)
            _snapshot_and_export(plan, root, scope, saved, report)
        action = "created" if apply else "to create"
        report(f"topics: {len(missing)} {action}, {len(plan.topics) - len(missing)} reused")
        report(f"seeds={len(plan.memories)}: {len(plan.memories) - len(saved)} {action}, "
               f"{len(saved)} reused")
        return True
