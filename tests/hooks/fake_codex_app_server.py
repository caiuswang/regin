"""A stand-in for `codex app-server`, installed on PATH as `codex` by tests.

Reads the hooks.json under $CODEX_HOME the way Codex 0.166 keys it
(`<path>:<event_snake>:<group>:<idx>`), keeps `hooks.state` in
`$CODEX_HOME/fake-config.json`, and appends every `config/batchWrite` to
`$CODEX_HOME/fake-calls.jsonl`. `$CODEX_HOME/fake-override.json` maps an event
name to a forced `trustStatus`.
"""

import hashlib
import json
import os
import re
import sys

HOME = os.environ["CODEX_HOME"]
HOOKS = os.path.join(HOME, "hooks.json")
CONFIG = os.path.join(HOME, "fake-config.json")
CALLS = os.path.join(HOME, "fake-calls.jsonl")
OVERRIDE = os.path.join(HOME, "fake-override.json")


def _load(path, default):
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _snake(name):
    return re.sub(r"(?<!^)([A-Z])", r"_\1", name).lower()


def _hooks():
    state = _load(CONFIG, {}).get("hooks", {}).get("state", {})
    override = _load(OVERRIDE, {})
    source = os.path.realpath(HOOKS)
    out = []
    for event, groups in _load(HOOKS, {}).get("hooks", {}).items():
        for g, group in enumerate(groups):
            for i, hook in enumerate(group.get("hooks", [])):
                key = f"{source}:{_snake(event)}:{g}:{i}"
                digest = "sha256:" + hashlib.sha256(hook["command"].encode()).hexdigest()
                stored = state.get(key, {}).get("trusted_hash")
                status = "trusted" if stored == digest else ("modified" if stored else "untrusted")
                out.append({"key": key, "sourcePath": source, "handlerType": "command",
                            "eventName": event[0].lower() + event[1:],
                            "command": hook["command"], "currentHash": digest,
                            "trustStatus": override.get(event, status)})
    return out


def _batch_write(params):
    with open(CALLS, "a") as fh:
        fh.write(json.dumps(params) + "\n")
    config = _load(CONFIG, {})
    for edit in params["edits"]:
        *parents, leaf = edit["keyPath"].split(".")
        node = config
        for part in parents:
            node = node.setdefault(part, {})
        if edit["mergeStrategy"] == "upsert" and isinstance(edit["value"], dict):
            node.setdefault(leaf, {}).update(edit["value"])
        else:
            node[leaf] = edit["value"]
    with open(CONFIG, "w") as fh:
        json.dump(config, fh)
    return {}


def _handle(method, params):
    if method == "initialize":
        return {"userAgent": "fake-codex"}
    if method == "hooks/list":
        return {"data": [{"cwd": params["cwds"][0], "hooks": _hooks(),
                          "warnings": [], "errors": []}]}
    if method == "config/read":
        config = _load(CONFIG, {})
        return {"config": config,
                "layers": [{"name": {"type": "user", "file": CONFIG},
                            "version": "v1", "config": config}]}
    if method == "config/batchWrite":
        return _batch_write(params)
    raise KeyError(method)


def main():
    if sys.argv[1:] != ["app-server"]:
        sys.exit(2)
    for line in sys.stdin:
        msg = json.loads(line)
        if "id" not in msg:
            continue
        try:
            reply = {"id": msg["id"], "result": _handle(msg["method"], msg.get("params") or {})}
        except KeyError as exc:
            reply = {"id": msg["id"], "error": {"code": -32601, "message": str(exc)}}
        sys.stdout.write(json.dumps(reply) + "\n")
        sys.stdout.flush()


main()
