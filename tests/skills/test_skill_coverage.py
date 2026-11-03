"""F206 S2 — cross-agent skill discovery: coverage read off disk (R4, I4)."""

from __future__ import annotations

import pytest

from lib.orm import SessionLocal
from lib.orm.models import Repo
from lib.patterns import pattern_deployments
from lib.settings import ProviderConfig, settings
from lib.skills import skill_targets


def _skill(base, name, body="x\n"):
    d = base / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(body)
    return d


@pytest.fixture
def env(flask_client, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(settings, "codebuddy_config_dir", None)
    monkeypatch.setattr(settings, "workbuddy_config_dir", None)
    patterns = tmp_path / "patterns"
    patterns.mkdir()
    claude = home / ".claude" / "skills"
    kimi = home / ".kimi-code" / "skills"
    claude.mkdir(parents=True)
    kimi.mkdir(parents=True)
    monkeypatch.setattr(settings, "patterns_dir", str(patterns))
    monkeypatch.setattr(settings, "skills_dir", str(claude))
    monkeypatch.setattr(settings, "active_provider", "claude")
    monkeypatch.setattr(settings, "providers", {
        "kimi": ProviderConfig(enabled=True, skills_dir=str(kimi))})

    def pattern(slug):
        _skill(patterns, slug, f'---\ntitle: "{slug}"\nprocedure: {slug}\n---\n')

    return {"client": flask_client, "home": home, "claude": claude, "kimi": kimi,
            "agents": skill_targets.global_dir("agents"), "pattern": pattern}


def _get(env):
    resp = env["client"].get("/api/skills?include_deployments=1")
    assert resp.status_code == 200
    return resp.get_json()


def _row(body, sid):
    return next(r for r in body["skills"] if r["id"] == sid)


def _cov(row):
    return {c["provider"]: (c["scope"], c["via"], c["tracked"]) for c in row["coverage"]}


def test_skills_coverage_includes_detected_codex(env):
    env["pattern"]("demo")
    (env["home"] / ".codex").mkdir()
    _skill(env["agents"], "demo")
    body = _get(env)
    cov = _cov(_row(body, "demo"))
    assert cov["codex"] == ("global", "agents", False)
    assert cov["kimi"] == ("global", "agents", False)
    assert cov["claude"] == (None, None, False)
    shown = {p["id"]: (p["enabled"], p["detected"]) for p in body["coverage_providers"]}
    assert shown["codex"] == (False, True)
    assert shown["kimi"][0] is True


def test_skills_lists_external_agents_skill(env):
    (env["home"] / ".codex").mkdir()
    _skill(env["agents"], "gitnexus-guide")
    row = _row(_get(env), "gitnexus-guide")
    assert row["origin"] == "external"
    cov = _cov(row)
    assert cov["codex"][0:2] == ("global", "agents")
    assert cov["kimi"][0:2] == ("global", "agents")


def test_skills_discovery_skips_absent_config_root(env):
    env["pattern"]("demo")
    body = _get(env)
    assert all(c["provider"] != "codebuddy"
               for r in body["skills"] for c in r["coverage"])
    assert "codebuddy" not in {p["id"] for p in body["coverage_providers"]}
    assert not (env["home"] / ".codebuddy").exists()
    assert not (env["home"] / ".codex").exists()


def test_skills_view_global_count_is_deployed_count(env):
    for i in range(10):
        env["pattern"](f"s{i}")
    for i in range(3):
        d = _skill(env["claude"], f"s{i}")
        pattern_deployments.record_deployment(f"s{i}", "global", None, str(d),
                                              target="claude")
    _skill(env["claude"], "hand-installed")
    body = _get(env)
    assert body["global_counts"]["claude"] == 3
    assert body["global_counts"]["kimi"] == 0
    assert _row(body, "hand-installed")["origin"] == "external"
    assert _cov(_row(body, "s0"))["claude"] == ("global", "claude", True)


def test_project_copy_shadows_global_and_untracked_is_reported(env, tmp_path):
    env["pattern"]("demo")
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    with SessionLocal() as s:
        repo = Repo(name="r", path=str(repo_dir), is_active=1)
        s.add(repo)
        s.commit()
        rid = repo.id
    _skill(env["claude"], "demo")
    d = _skill(repo_dir / ".claude" / "skills", "demo")
    pattern_deployments.record_deployment("demo", "project", rid, str(d), target="claude")
    _skill(repo_dir / ".agents" / "skills", "demo")
    cov = _cov(_row(_get(env), "demo"))
    assert cov["claude"] == ("project", "claude", True)
    assert cov["kimi"] == ("project", "agents", False)


def _repo(tmp_path, name="repo"):
    repo_dir = tmp_path / name
    repo_dir.mkdir()
    with SessionLocal() as s:
        repo = Repo(name=name, path=str(repo_dir), is_active=1)
        s.add(repo)
        s.commit()
        return repo_dir, repo.id


def test_unreadable_skills_dir_is_skipped_not_500(env, tmp_path):
    env["pattern"]("demo")
    repo_dir, _ = _repo(tmp_path)
    locked = repo_dir / ".claude" / "skills"
    _skill(locked, "demo")
    locked.chmod(0)
    try:
        cov = _cov(_row(_get(env), "demo"))
    finally:
        locked.chmod(0o755)
    assert cov["claude"] == (None, None, False)


def test_codebuddy_project_copy_is_tracked_for_workbuddy(env, tmp_path):
    (env["home"] / ".workbuddy").mkdir()
    env["pattern"]("demo")
    repo_dir, rid = _repo(tmp_path)
    d = _skill(repo_dir / ".codebuddy" / "skills", "demo")
    pattern_deployments.record_deployment("demo", "project", rid, str(d), target="codebuddy")
    cov = _cov(_row(_get(env), "demo"))
    assert cov["workbuddy"] == ("project", "workbuddy", True)
