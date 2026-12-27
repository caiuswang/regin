"""F206 S1 — skills deploy per target, with one shared `.agents/skills` copy."""

from __future__ import annotations

import sqlite3

import pytest
from alembic import command

from cli.commands import db as db_cmd
from lib import db_migrate
from lib.orm import SessionLocal, engine
from lib.orm.models import Repo
from lib.patterns import pattern_deployments
from lib.settings import ProviderConfig, settings
from lib.skills import skill_targets

SLUG = "demo"


@pytest.fixture
def env(flask_client, tmp_path, monkeypatch):
    patterns = tmp_path / "patterns"
    src = patterns / SLUG
    src.mkdir(parents=True)
    (src / "SKILL.md").write_text(
        f'---\ntitle: "Demo"\nprocedure: {SLUG}\n---\n## Steps\n- go\n')
    claude_global = tmp_path / "claude_global"
    kimi_global = tmp_path / "kimi_global"
    agy_global = tmp_path / "agy_global"
    repo_dir = tmp_path / "repo"
    for d in (claude_global, kimi_global, agy_global, repo_dir):
        d.mkdir()
    monkeypatch.setattr(settings, "patterns_dir", str(patterns))
    monkeypatch.setattr(settings, "skills_dir", str(claude_global))
    monkeypatch.setattr(settings, "active_provider", "claude")
    with SessionLocal() as s:
        repo = Repo(name="myrepo", path=str(repo_dir), is_active=1)
        s.add(repo)
        s.commit()
        repo_id = repo.id

    def enable(*pids):
        monkeypatch.setattr(settings, "providers", {
            pid: ProviderConfig(
                enabled=True,
                skills_dir={"kimi": str(kimi_global), "agy": str(agy_global)}.get(pid))
            for pid in pids})

    return {"client": flask_client, "claude": claude_global, "kimi": kimi_global,
            "agy": agy_global, "agents": skill_targets.global_dir("agents"), "repo": repo_dir,
            "repo_id": repo_id, "enable": enable}


def _rows() -> set[tuple]:
    return {(d["pattern_slug"], d["scope"], d["target"])
            for d in pattern_deployments.list_deployments(pattern_slug=SLUG)}


def _seed_copy(base, recorded: bool, body="deployed\n", target="kimi"):
    d = base / SLUG
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(body)
    if recorded:
        pattern_deployments.record_deployment(
            SLUG, "global", None, str(d), target=target)
    return d


def test_provider_reach_is_derived_from_catalog_layouts():
    assert skill_targets.is_target_id("agy")
    by_id = {pid: skill_targets.reach_by_id(pid)
             for pid in ("claude", "kimi", "codex", "codebuddy", "workbuddy", "agy")}
    assert {pid: (r.reads, r.write_target) for pid, r in by_id.items()} == {
        "claude": (("claude",), "claude"),
        "kimi": (("kimi", "agents"), "agents"),
        "codex": (("agents",), "agents"),
        "codebuddy": (("codebuddy",), "codebuddy"),
        "workbuddy": (("workbuddy",), "workbuddy"),
        "agy": (("agents",), "agents"),
    }
    assert by_id["codex"].own_target is None
    assert by_id["agy"].own_target == "agy"


def test_push_agy_writes_shared_global_target(env):
    env["enable"]("agy")

    body = env["client"].post(f"/api/skills/{SLUG}/push").get_json()

    assert body["ok"], body
    assert (env["agents"] / SLUG / "SKILL.md").is_file()
    assert not (env["agy"] / SLUG).exists()
    assert {r["target"]: r["providers"] for r in body["per_target"]} == {
        "claude": ["claude"], "agents": ["agy"]}
    assert _rows() == {
        (SLUG, "global", "claude"), (SLUG, "global", "agents")}


def test_push_kimi_codex_writes_agents_once(env):
    env["enable"]("claude", "kimi", "codex")

    body = env["client"].post(f"/api/skills/{SLUG}/push").get_json()

    assert body["ok"], body
    assert (env["claude"] / SLUG / "SKILL.md").is_file()
    assert (env["agents"] / SLUG / "SKILL.md").is_file()
    assert not (env["kimi"] / SLUG).exists()
    assert {r["target"]: sorted(r["providers"]) for r in body["per_target"]} == {
        "claude": ["claude"], "agents": ["codex", "kimi"]}
    assert _rows() == {(SLUG, "global", "claude"), (SLUG, "global", "agents")}
    assert len(pattern_deployments.list_deployments(pattern_slug=SLUG)) == 2


def test_push_agents_retires_recorded_agy_copy(env):
    from lib.providers import build_provider

    env["enable"]("agy")
    _seed_copy(env["agy"], recorded=True, target="agy")

    body = env["client"].post(f"/api/skills/{SLUG}/push").get_json()

    assert skill_targets.redundant_targets(
        [build_provider("agy")], ["agents"]) == {"agy": ["agy"]}
    assert body["ok"], body
    assert not (env["agy"] / SLUG).exists()
    assert (SLUG, "global", "agy") not in _rows()
    assert body["retired"] == [{"target": "agy", "providers": ["agy"]}]


def test_push_agents_retires_recorded_kimi_copy(env):
    env["enable"]("claude", "kimi")
    _seed_copy(env["kimi"], recorded=True)

    body = env["client"].post(f"/api/skills/{SLUG}/push").get_json()

    assert body["ok"], body
    assert not (env["kimi"] / SLUG).exists()
    assert (SLUG, "global", "kimi") not in _rows()
    assert (env["agents"] / SLUG / "SKILL.md").is_file()
    assert body["retired"] == [{"target": "kimi", "providers": ["kimi"]}]


def test_push_agents_keeps_unrecorded_kimi_dir(env):
    env["enable"]("claude", "kimi")
    user_dir = _seed_copy(env["kimi"], recorded=False, body="user-authored\n")

    body = env["client"].post(f"/api/skills/{SLUG}/push").get_json()

    assert body["ok"], body
    assert (user_dir / "SKILL.md").read_text() == "user-authored\n"
    assert sorted(p.name for p in user_dir.iterdir()) == ["SKILL.md"]
    assert body["retired"] == []
    assert (env["agents"] / SLUG / "SKILL.md").is_file()


def test_retire_follows_the_recorded_path_not_the_configured_dir(env, tmp_path):
    env["enable"]("claude", "kimi")
    old = tmp_path / "old_kimi_home" / SLUG
    old.mkdir(parents=True)
    (old / "SKILL.md").write_text("old\n")
    pattern_deployments.record_deployment(SLUG, "global", None, str(old), target="kimi")

    body = env["client"].post(f"/api/skills/{SLUG}/push").get_json()

    assert body["ok"], body
    assert not old.exists()
    assert _rows() == {(SLUG, "global", "claude"), (SLUG, "global", "agents")}


def test_deploy_outside_the_push_route_retires_too(env, monkeypatch):
    from lib.skills import skill_deployer
    env["enable"]("kimi")
    monkeypatch.setattr(settings, "active_provider", "kimi")
    monkeypatch.setattr(settings, "skills_dir", skill_deployer._DEFAULT_SKILLS_DIR)
    _seed_copy(env["kimi"], recorded=True)

    path = skill_deployer.deploy_pattern_as_skill(
        str(settings.patterns_dir) + f"/{SLUG}", SLUG, "Demo")

    assert path == str(env["agents"] / SLUG / "SKILL.md")
    assert not (env["kimi"] / SLUG).exists()
    assert _rows() == {(SLUG, "global", "agents")}


def test_project_push_retires_recorded_kimi_project_copy(env):
    env["enable"]("claude", "kimi")
    kimi_dir = env["repo"] / ".kimi-code" / "skills" / SLUG
    kimi_dir.mkdir(parents=True)
    (kimi_dir / "SKILL.md").write_text("old\n")
    pattern_deployments.record_deployment(
        SLUG, "project", env["repo_id"], str(kimi_dir), target="kimi")

    body = env["client"].post(f"/api/skills/{SLUG}/push-to-project",
                              json={"project_id": env["repo_id"]}).get_json()

    assert body["ok"], body
    assert not kimi_dir.exists()
    assert (env["repo"] / ".agents" / "skills" / SLUG / "SKILL.md").is_file()
    assert _rows() == {(SLUG, "project", "claude"), (SLUG, "project", "agents")}


def test_agy_project_push_writes_shared_target(env):
    env["enable"]("agy")

    body = env["client"].post(
        f"/api/skills/{SLUG}/push-to-project",
        json={"project_id": env["repo_id"]},
    ).get_json()

    assert body["ok"], body
    assert (env["repo"] / ".agents" / "skills" / SLUG / "SKILL.md").is_file()
    assert _rows() == {
        (SLUG, "project", "claude"), (SLUG, "project", "agents")}


def test_project_push_reclassifies_same_path_agy_row(env):
    env["enable"]("agy")
    shared_dir = env["repo"] / ".agents" / "skills" / SLUG
    shared_dir.mkdir(parents=True)
    (shared_dir / "SKILL.md").write_text("old\n")
    pattern_deployments.record_deployment(
        SLUG, "project", env["repo_id"], str(shared_dir), target="agy")

    body = env["client"].post(
        f"/api/skills/{SLUG}/push-to-project",
        json={"project_id": env["repo_id"]},
    ).get_json()

    assert body["ok"], body
    assert (shared_dir / "SKILL.md").is_file()
    assert body["retired"] == [{"target": "agy", "providers": ["agy"]}]
    assert _rows() == {
        (SLUG, "project", "claude"), (SLUG, "project", "agents")}


def _push_to_project(env):
    env["enable"]("claude", "kimi", "codex")
    assert env["client"].post(f"/api/skills/{SLUG}/push-to-project",
                              json={"project_id": env["repo_id"]}).get_json()["ok"]
    return env["repo"] / ".agents" / "skills" / SLUG


def test_undeploy_shared_target_for_one_provider_409(env):
    shared = _push_to_project(env)

    r = env["client"].delete(
        f"/api/skills/{SLUG}/project-deployment/{env['repo_id']}?provider=kimi")

    assert r.status_code == 409
    body = r.get_json()
    assert body["co_readers"] == ["codex"]
    assert "codex" in body["msg"]
    assert body["target"] == "agents"
    assert shared.is_dir()
    assert (SLUG, "project", "agents") in _rows()


def test_undeploy_target_lists_every_provider_losing_it(env):
    shared = _push_to_project(env)

    r = env["client"].delete(
        f"/api/skills/{SLUG}/project-deployment/{env['repo_id']}?target=agents")

    body = r.get_json()
    assert r.status_code == 200, body
    assert {"kimi", "codex"} <= set(body["providers_losing"])
    assert "claude" not in body["providers_losing"]
    assert not shared.exists()
    assert (env["repo"] / ".claude" / "skills" / SLUG).is_dir()


def test_global_undeploy_for_one_shared_reader_409(env):
    env["enable"]("claude", "kimi", "codex")
    client = env["client"]
    assert client.post(f"/api/skills/{SLUG}/push").get_json()["ok"]

    r = client.post(f"/api/skills/{SLUG}/undeploy", json={"provider": "codex"})

    assert r.status_code == 409
    assert r.get_json()["co_readers"] == ["kimi"]
    assert (env["agents"] / SLUG).is_dir()

    r = client.post(f"/api/skills/{SLUG}/undeploy", json={"provider": "claude"})
    assert r.status_code == 200 and r.get_json()["targets"] == ["claude"]
    assert not (env["claude"] / SLUG).exists()
    assert (env["agents"] / SLUG).is_dir()


def _pattern_deployments_shape(path) -> tuple:
    conn = sqlite3.connect(str(path))
    try:
        cols = [tuple(r[1:]) for r in
                conn.execute("PRAGMA table_info(pattern_deployments)").fetchall()]
        idx = set()
        for row in conn.execute("PRAGMA index_list(pattern_deployments)").fetchall():
            idx.add((bool(row[2]), tuple(r[2] for r in conn.execute(
                f"PRAGMA index_info({row[1]})").fetchall())))
        return cols, idx
    finally:
        conn.close()


_OLD_SHAPE = """
    DROP TABLE pattern_deployments;
    CREATE TABLE pattern_deployments (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        pattern_slug    TEXT NOT NULL,
        scope           TEXT NOT NULL,
        project_id      INTEGER,
        provider        TEXT,
        deployed_path   TEXT NOT NULL,
        deployed_at     TEXT NOT NULL DEFAULT (datetime('now')),
        deployed_by     INTEGER,
        UNIQUE(pattern_slug, scope, project_id, provider)
    );
    CREATE INDEX idx_pattern_deployments_pattern ON pattern_deployments(pattern_slug);
    CREATE INDEX idx_pattern_deployments_project ON pattern_deployments(project_id);
    CREATE INDEX idx_pattern_deployments_scope ON pattern_deployments(scope);
    INSERT INTO pattern_deployments (pattern_slug, scope, provider, deployed_path) VALUES
        ('a', 'global', 'codex', '/h/.agents/skills/a'),
        ('a', 'global', 'kimi', '/h/.kimi-code/skills/a'),
        ('a', 'global', 'claude', '/h/.claude/skills/a'),
        ('b', 'global', NULL, '/h/.kimi-code/skills/b'),
        ('c', 'global', NULL, '/h/.kimi-code/skills/c'),
        ('c', 'global', 'kimi', '/h/.kimi-code/skills/c'),
        ('d', 'project', NULL, '/r/.kimi-code/skills/d'),
        ('d', 'project', 'kimi', '/r/.kimi-code/skills/d');
    UPDATE pattern_deployments SET project_id = 1 WHERE pattern_slug = 'd';
"""


def test_migration_provider_to_target_codex_agents(tmp_db, tmp_path):
    fresh = tmp_path / "fresh.db"
    conn = sqlite3.connect(str(fresh))
    conn.executescript(engine.load_schema_sql())
    conn.close()
    conn = sqlite3.connect(engine.DB_PATH)
    conn.execute("DROP TABLE discussion_traces")
    conn.execute("DROP TABLE discussion_results")
    conn.execute("DROP TABLE extension_data")
    conn.execute("DROP TABLE workbench_extensions")
    conn.execute("DROP TABLE workbench_layouts")
    conn.execute("DROP TABLE session_retries")
    conn.execute("DROP TABLE session_quotas")
    conn.executescript(_OLD_SHAPE)
    conn.commit()
    conn.close()
    engine.dispose_engine()
    command.stamp(db_migrate._config(), "0053")

    db_cmd.cmd_migrate()

    conn = sqlite3.connect(engine.DB_PATH)
    try:
        rows = conn.execute(
            "SELECT pattern_slug, target FROM pattern_deployments").fetchall()
    finally:
        conn.close()
    assert sorted(rows) == [("a", "agents"), ("a", "claude"), ("a", "kimi"),
                            ("b", "kimi"), ("c", "kimi"), ("d", "kimi")]
    assert _pattern_deployments_shape(engine.DB_PATH) == _pattern_deployments_shape(fresh)
