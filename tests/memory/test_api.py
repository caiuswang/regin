"""/api/memory/* endpoints through the authenticated Flask client."""

from __future__ import annotations

import lib.memory as memory


def test_taxonomy_without_project_graph(flask_client, tmp_path, monkeypatch):
    from lib.settings import settings
    from lib.topics.graph_io import load_graph_from_snapshot
    from lib.topics.snapshots import resolve_or_create_repo

    root = tmp_path / "banner"
    root.mkdir()
    repo = resolve_or_create_repo(str(root))
    monkeypatch.setattr(settings, "repo_paths", [root])
    mid = memory.remember("Banner placement", kind="fact", scope="repo:banner",
                          is_test=True)
    memory.remember("Voucher rules", kind="fact", scope="repo:voucher", is_test=True)

    def get_node(path=""):
        return flask_client.get("/api/memory/taxonomy" + path,
                                query_string={"scope": "repo:banner"})

    response = get_node()
    assert response.status_code == 200
    tree = response.get_json()
    orphan = memory.ORPHAN_NODE_ID
    assert orphan in tree["roots"]
    assert "skills" in tree["roots"]
    assert all(node["meta"] for key, node in tree["nodes"].items() if key != orphan)
    detail = get_node("/" + orphan).get_json()
    assert tree["nodes"][orphan]["mem_count"] == detail["memory_total"] == 1
    assert [row["id"] for row in detail["memories"]] == [mid]
    assert get_node("/skills").status_code == 200
    assert get_node("/unknown").status_code == 404
    assert not (root / ".regin").exists()
    assert load_graph_from_snapshot(repo.id) is None


def test_mem_headline_falls_back_to_body_snippet_when_untitled():
    """The taxonomy headline must carry a body-derived `snippet` so an
    untitled memory renders readable text in the tree, not the bare kind."""
    from web.blueprints.memory import _mem_headline
    h = _mem_headline({"id": "x", "kind": "fact",
                       "body": "## A bare fact\nwith detail"})
    assert h["title"] is None
    assert h["snippet"] == "A bare fact"
    titled = _mem_headline({"id": "y", "kind": "lesson",
                            "title": "Real title", "body": "Real title body"})
    assert titled["title"] == "Real title"


def _seed():
    return memory.remember("Restart backend before Playwright runs.",
                           kind="gotcha", title="Stale backend",
                           is_test=True)


def test_list_and_stats(flask_client):
    _seed()
    data = flask_client.get(
        "/api/memory?include_tests=true").get_json()
    assert len(data["items"]) == 1
    assert data["pagination"]["total"] == 1
    assert data["stats"]["total"] == 1


def test_stats_endpoint(flask_client):
    """/api/memory/stats serves the same census the list envelope carries,
    without paying for a page of rows — the Doctor page's data source."""
    _seed()
    data = flask_client.get("/api/memory/stats").get_json()
    assert data["total"] == 1
    assert data["by_tier"] == {"working": 1}
    assert "by_status" in data and "consolidation_debt" in data


def test_get_patch_and_forget(flask_client):
    mid = _seed()
    assert flask_client.get(f"/api/memory/{mid}").get_json()[
        "memory"]["title"] == "Stale backend"

    r = flask_client.patch(f"/api/memory/{mid}",
                           json={"title": "Renamed", "recall_count": 7})
    assert r.status_code == 200  # non-editable keys are dropped, not fatal
    assert memory.get_store().get_dict(mid)["title"] == "Renamed"

    assert flask_client.delete(f"/api/memory/{mid}").status_code == 200
    assert flask_client.get(f"/api/memory/{mid}").status_code == 404


def test_approve_and_retire(flask_client):
    mid = memory.remember("proposed entry", title="proposed entry",
                          status="proposed", is_test=True)
    assert flask_client.post(
        f"/api/memory/{mid}/approve").status_code == 200
    assert memory.get_store().get_dict(mid)["status"] == "active"

    assert flask_client.post(f"/api/memory/{mid}/retire",
                             json={"wrong": True}).status_code == 200
    row = memory.get_store().get_dict(mid)
    assert row["status"] == "retired" and row["veracity"] == "false"


def test_restore_endpoint_reactivates(flask_client):
    mid = _seed()
    assert flask_client.post(f"/api/memory/{mid}/retire",
                             json={}).status_code == 200
    assert memory.get_store().get_dict(mid)["status"] == "retired"

    assert flask_client.post(
        f"/api/memory/{mid}/restore").status_code == 200
    assert memory.get_store().get_dict(mid)["status"] == "active"
    # missing id → 404
    assert flask_client.post("/api/memory/nope/restore").status_code == 404


def test_bulk_restore_reactivates_many(flask_client):
    ids = [memory.remember(f"bulk retired {i}", title=f"bulk retired {i}",
                            status="retired", is_test=True) for i in range(3)]
    r = flask_client.post("/api/memory/bulk",
                          json={"action": "restore", "ids": ids})
    assert r.status_code == 200 and r.get_json()["applied"] == 3
    assert all(memory.get_store().get_dict(i)["status"] == "active"
               for i in ids)


def test_recall_probe(flask_client):
    _seed()
    data = flask_client.post("/api/memory/recall", json={
        "query": "playwright stale backend", "mode": "fts",
        "include_tests": True}).get_json()
    assert data["hits"] and data["hits"][0]["title"] == "Stale backend"
    assert flask_client.post("/api/memory/recall",
                             json={}).status_code == 400


def test_recall_probe_applies_per_repo_policy_without_project(flask_client, monkeypatch):
    from lib.settings import settings

    monkeypatch.setattr(settings.agent_memory, "scope_policy", "per-repo")
    global_id = _seed()
    repo_id = memory.remember("Restart stale backend before Playwright runs.",
                              kind="gotcha", scope="repo:myrepo")
    request = {"query": "playwright backend", "mode": "fts", "include_tests": True}
    default = flask_client.post("/api/memory/recall", json=request).get_json()
    explicit = flask_client.post("/api/memory/recall", json={**request, "scope": "all"}).get_json()
    assert {row["id"] for row in default["hits"]} == {global_id}
    assert {row["id"] for row in explicit["hits"]} == {global_id, repo_id}


def test_reflect_endpoint(flask_client):
    _seed()
    data = flask_client.post("/api/memory/reflect",
                             json={"dry_run": True}).get_json()
    assert data["dry_run"] is True and data["examined"] == 1


def test_memory_routes_require_auth(anon_client):
    assert anon_client.get("/api/memory").status_code == 401


# ── topic-route exemplar curation (build-a-case) endpoints ─────────────

def test_exemplar_add_validates(flask_client):
    # blank query / bad polarity are rejected.
    assert flask_client.post("/api/memory/exemplars", json={
        "topic_id": "t1", "polarity": "positive"}).status_code == 400
    assert flask_client.post("/api/memory/exemplars", json={
        "topic_id": "t1", "query": "x", "polarity": "sideways"}
    ).status_code == 400
    # no topic_id → 400.
    assert flask_client.post("/api/memory/exemplars", json={
        "query": "x", "polarity": "positive"}).status_code == 400


def test_exemplar_add_remove_roundtrip(flask_client, monkeypatch):
    """A manual positive topic case is written via POST, listed via the cases
    endpoint, and dropped via DELETE. Uses a stub embedder so the write doesn't
    need the real model."""
    from tests.memory.test_store import _StubEmbedder
    monkeypatch.setattr(memory.get_store(), "_embedder", _StubEmbedder({}))

    r = flask_client.post("/api/memory/exemplars", json={
        "topic_id": "topic-x", "query": "how to restart the backend",
        "polarity": "positive"})
    assert r.status_code == 200 and r.get_json()["written"] == 1

    cases = flask_client.get(
        "/api/memory/exemplars/topic/topic-x").get_json()["exemplars"]
    assert len(cases) == 1 and cases[0]["polarity"] == 1

    r = flask_client.delete("/api/memory/exemplars", json={
        "topic_id": "topic-x", "polarity": "positive"})
    assert r.status_code == 200 and r.get_json()["removed"] == 1
    assert flask_client.get(
        "/api/memory/exemplars/topic/topic-x").get_json()["exemplars"] == []


# ── Loopback exemption for the auto-inject hook's dense recall ──────────

def test_recall_loopback_exempt_when_server_path_enabled(anon_client, monkeypatch):
    """A fresh hook process can't carry a JWT. With the server-dense inject
    path on, POST /api/memory/recall from loopback is allowed without auth —
    that's the warm-model borrow the inject hook depends on."""
    from lib.settings import settings
    monkeypatch.setattr(settings.agent_memory, "inject_dense_via_server", True)
    _seed()
    r = anon_client.post("/api/memory/recall", json={
        "query": "playwright stale backend", "mode": "fts",
        "include_tests": True})
    assert r.status_code == 200
    assert r.get_json()["hits"][0]["title"] == "Stale backend"


def test_recall_requires_auth_when_server_path_disabled(anon_client, monkeypatch):
    """Flag off → no exemption → the endpoint is gated like any other."""
    from lib.settings import settings
    monkeypatch.setattr(settings.agent_memory, "inject_dense_via_server", False)
    assert anon_client.post("/api/memory/recall", json={
        "query": "x", "include_tests": True}).status_code == 401


def test_loopback_exemption_is_scoped_to_recall(anon_client, monkeypatch):
    """The exemption covers ONLY /api/memory/recall — other memory routes
    stay gated even from loopback, so memory content isn't broadly exposed."""
    from lib.settings import settings
    monkeypatch.setattr(settings.agent_memory, "inject_dense_via_server", True)
    assert anon_client.get("/api/memory").status_code == 401
