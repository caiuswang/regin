"""Codex hook trust, written through `codex app-server`.

Codex silently skips a hook whose `trusted_hash` (in `config.toml`'s
`[hooks.state."<sourcePath>:<event>:<group>:<idx>"]`) does not match. The hash
algorithm is Codex's own, so regin never computes it: `hooks/list` reports
each hook's `key` and `currentHash`, and `config/batchWrite` stores that hash
back. Only regin's own entries are touched; every other hook's state is left
exactly as found.
"""

from __future__ import annotations

import os

from lib.activity_log import get_activity_logger
from lib.providers.codex.app_server import AppServer, AppServerError

log = get_activity_logger("hooks")

TRUSTED = "trusted"
UNKNOWN = "unknown"
APPROVE_HINT = "approve them in the Codex TUI with /hooks"


def _server(hooks_path: str) -> AppServer:
    # Point Codex at the directory holding the hooks.json regin wrote, so the
    # app-server lists that file and records trust in its sibling config.toml
    # even when the caller's environment carries a different CODEX_HOME.
    home = os.path.dirname(os.path.abspath(hooks_path))
    return AppServer(env={**os.environ, "CODEX_HOME": home})


def _same_file(a: str, b: str) -> bool:
    return os.path.realpath(a) == os.path.realpath(b)


def _event_name(hook: dict) -> str:
    name = hook.get("eventName") or ""
    return name[:1].upper() + name[1:]


def _regin_hooks(srv: AppServer, hooks_path: str, is_ours) -> list[dict]:
    listed = srv.request("hooks/list", {"cwds": [os.path.expanduser("~")]})
    out = []
    for entry in listed.get("data") or []:
        for hook in entry.get("hooks") or []:
            if (_same_file(hook.get("sourcePath", ""), hooks_path)
                    and hook.get("handlerType") == "command"
                    and is_ours(hook.get("command", ""))):
                out.append(hook)
    return out


def _report(hooks: list[dict], expected, hooks_path: str) -> dict:
    """An expected event Codex does not list at all is not trusted either:
    Codex is reading some other hooks.json, or none, and will run nothing."""
    events: dict[str, str] = {}
    for h in hooks:
        if events.get(_event_name(h), TRUSTED) == TRUSTED:
            events[_event_name(h)] = h.get("trustStatus")
    unlisted = sorted(set(expected) - set(events))
    untrusted = sorted({e for e, s in events.items() if s != TRUSTED} | set(unlisted))
    if unlisted:
        return {"status": UNKNOWN, "events": events, "untrusted_events": untrusted,
                "error": f"codex app-server does not list {', '.join(unlisted)} from {hooks_path}"}
    worst = next((events[e] for e in untrusted), TRUSTED)
    return {"status": worst, "events": events, "untrusted_events": untrusted, "error": None}


def _unknown(exc: Exception) -> dict:
    log.write("codex_trust_unavailable", error=str(exc))
    return {"status": UNKNOWN, "events": {}, "untrusted_events": [], "error": str(exc)}


def trust_status(hooks_path: str, is_ours, expected) -> dict:
    """Read-only: each regin hook's `trustStatus` as Codex reports it.
    `expected` is the events regin routes in `hooks_path`."""
    try:
        with _server(hooks_path) as srv:
            return _report(_regin_hooks(srv, hooks_path, is_ours), expected, hooks_path)
    except AppServerError as exc:
        return _unknown(exc)


def _features_edit(srv: AppServer) -> list[dict]:
    """`[features].hooks = true` when the config only carries the deprecated
    `codex_hooks` switch — Codex warns on the old name and the new one wins."""
    features = (_user_layer(srv).get("config") or {}).get("features") or {}
    if "codex_hooks" in features and "hooks" not in features:
        return [{"keyPath": "features.hooks", "mergeStrategy": "upsert", "value": True}]
    return []


def trust(hooks_path: str, is_ours, expected) -> dict:
    """Trust every regin hook Codex lists as not trusted; report the result."""
    try:
        with _server(hooks_path) as srv:
            pending = [h for h in _regin_hooks(srv, hooks_path, is_ours)
                       if h.get("trustStatus") != TRUSTED]
            edits = _features_edit(srv)
            if pending:
                edits.append({"keyPath": "hooks.state", "mergeStrategy": "upsert",
                              "value": {h["key"]: {"trusted_hash": h["currentHash"]}
                                        for h in pending}})
            if edits:
                srv.request("config/batchWrite", {"edits": edits})
                log.write("codex_hooks_trusted", count=len(pending))
            return _report(_regin_hooks(srv, hooks_path, is_ours), expected, hooks_path)
    except AppServerError as exc:
        return _unknown(exc)


def _user_layer(srv: AppServer) -> dict:
    read = srv.request("config/read", {"includeLayers": True})
    for layer in read.get("layers") or []:
        if (layer.get("name") or {}).get("type") == "user":
            return layer
    return {}


def regin_entries(hooks_path: str, is_ours) -> tuple[list[dict], str | None]:
    """Regin's listed hooks, captured before removal — once the entries are
    gone `hooks/list` can no longer name their keys or hashes."""
    try:
        with _server(hooks_path) as srv:
            return _regin_hooks(srv, hooks_path, is_ours), None
    except AppServerError as exc:
        return [], str(exc)


def _is_regin_state(key: str, value, hooks: list[dict]) -> bool:
    """A state entry regin wrote: one of its current keys, or a key under the
    same hooks.json holding one of its hashes — what an earlier trust left
    behind after the user shifted regin's entry to a new index."""
    if any(key == h["key"] for h in hooks):
        return True
    trusted = value.get("trusted_hash") if isinstance(value, dict) else None
    return any(key.startswith(f"{h['sourcePath']}:") and trusted == h["currentHash"]
               for h in hooks)


def forget(hooks_path: str, hooks: list[dict]) -> str | None:
    """Drop regin's `hooks.state` entries; returns an error message, or None.

    `batchWrite` cannot delete a single key (a null value is rejected), so the
    user layer's `hooks.state` is rewritten without them, guarded by the
    layer's version so a concurrent edit fails rather than being clobbered.
    """
    if not hooks:
        return None
    try:
        with _server(hooks_path) as srv:
            layer = _user_layer(srv)
            state = ((layer.get("config") or {}).get("hooks") or {}).get("state") or {}
            kept = {k: v for k, v in state.items() if not _is_regin_state(k, v, hooks)}
            if len(kept) == len(state):
                return None
            srv.request("config/batchWrite", {
                "edits": [{"keyPath": "hooks.state", "mergeStrategy": "replace", "value": kept}],
                "expectedVersion": layer.get("version"),
            })
            log.write("codex_hook_trust_forgotten", count=len(state) - len(kept))
            return None
    except AppServerError as exc:
        return _unknown(exc)["error"]
