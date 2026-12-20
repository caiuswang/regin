from __future__ import annotations

import json
from pathlib import PureWindowsPath

COMMAND = "item/commandExecution/requestApproval"
FILE_CHANGE = "item/fileChange/requestApproval"
PERMISSIONS = "item/permissions/requestApproval"
MEMORY_TOOLS = {
    "recall": {"query"},
    "memory_read": {"memory_id"},
    "index_root": set(),
    "index_expand": {"node_id"},
    "index_fetch": {"node_id"},
}
OBSERVED_APPROVAL_TOOLS = {
    "mcp__regin__send_to_user": ("regin", "send_to_user"),
    "mcp__send_to_user__send_to_user": ("send-to-user", "send_to_user"),
    **{f"mcp__memory__{tool}": ("memory", tool) for tool in MEMORY_TOOLS},
}
APPROVAL_TOOL_PAIRS = frozenset(OBSERVED_APPROVAL_TOOLS.values())
OBSERVED_MESSAGE_TOOLS = tuple(
    name for name, (_, tool) in OBSERVED_APPROVAL_TOOLS.items() if tool == "send_to_user"
)
OBSERVED_TURN_CLOSED = "permission.turn_closed"

APPROVAL_TOOLS = {COMMAND: "Bash", FILE_CHANGE: "Edit", PERMISSIONS: "Permissions"}
ITEM_TYPES = {COMMAND: "commandExecution", FILE_CHANGE: "fileChange"}
DECISIONS = {"allow": "accept", "deny": "decline"}
_PROTOCOLS = ("http", "https", "socks5Tcp", "socks5Udp")


def approval_arguments(tool: str, details) -> dict | None:
    required = {"message"} if tool == "send_to_user" else MEMORY_TOOLS.get(tool)
    if required is None or not isinstance(details, dict):
        return None
    return details if all(isinstance(details.get(key), str) for key in required) else None


def same_arguments(left, right: dict) -> bool:
    return isinstance(left, dict) and json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def memory_approval(tool: str, arguments: dict) -> bool:
    return tool in MEMORY_TOOLS or (tool == "send_to_user" and arguments.get("type") == "lesson")


def memory_failure(server: str, tool: str, arguments: dict, error) -> str | None:
    if (server, tool) in APPROVAL_TOOL_PAIRS and memory_approval(tool, arguments):
        reason = error.get("message") if isinstance(error, dict) else None
        return _MEMORY_FAILURES.get(reason) if isinstance(reason, str) else None
    return None


_MEMORY_FAILURES = {
    "MCP tool call requires approval, but approval policy is never": "policy_blocked",
    "user cancelled MCP tool call": "cancelled",
}


def observed_arguments_attr(tool: str) -> str:
    if tool == "recall":
        return "recall_arguments"
    return "message_arguments" if tool == "send_to_user" else "memory_arguments"


def observed_details(server: str, tool: str, arguments: dict) -> dict:
    if tool in MEMORY_TOOLS:
        return {"title": f"{server}/{tool}",
                "message": json.dumps(arguments, ensure_ascii=False, indent=2) if arguments else "",
                "operation": "read", "scope": arguments.get("scope")}
    details = {key: arguments[key] for key in ("title", "message", "key", "links") if key in arguments}
    if not memory_approval(tool, arguments):
        return details
    target = arguments.get("supersedes")
    if isinstance(target, str) and target.strip():
        return {**details, "operation": "replace_lesson", "supersedes": target.strip()}
    return {**details, "operation": "write_lesson"}


def stamp_observed_approval_turn(attrs: dict, tool: str, raw: dict | None) -> None:
    turn_id = (raw or {}).get("turn_id")
    if tool in OBSERVED_APPROVAL_TOOLS and isinstance(turn_id, str) and turn_id:
        attrs["approval_turn_id"] = turn_id


def item_details(item: dict) -> dict:
    if item.get("type") == "commandExecution":
        return _text_fields(item, ("command", "cwd"))
    if item.get("type") == "fileChange":
        paths = _change_paths(item.get("changes"))
        return {"paths": paths} if paths else {}
    return {}


def _change_paths(changes) -> list[str]:
    if not isinstance(changes, list):
        return []
    paths = []
    for change in changes:
        targets = _patch_paths(change)
        if not targets:
            return []
        paths.extend(targets)
    return list(dict.fromkeys(paths))


def _patch_paths(change) -> list[str]:
    if not isinstance(change, dict) or not _text(change.get("path")):
        return []
    kind = change.get("kind", {})
    if not isinstance(kind, dict) or kind.get("type") not in (None, "add", "delete", "update"):
        return []
    source, destination = change["path"], kind.get("move_path")
    if destination is None:
        return [source]
    return [source, destination] if _text(destination) else []


def approval_view(method: str, params: dict, item: dict) -> tuple[dict, list[str], str]:
    if method == COMMAND:
        scope, blocked = _command_scope(params, item)
    elif method == FILE_CHANGE:
        scope, blocked = _file_scope(params, item)
    else:
        scope, blocked = _permissions_scope(params)

    available = params.get("availableDecisions")
    options = [behavior for behavior, decision in DECISIONS.items()
               if _available(available, decision) and (behavior == "deny" or not blocked)]
    if "allow" not in options and not blocked:
        blocked = "Codex 未提供单次批准选项。"
    return scope, options, blocked


def _available(available, decision: str) -> bool:
    return available is None or (isinstance(available, list) and decision in available)


def _command_scope(params: dict, item: dict) -> tuple[dict, str]:
    network = params.get("networkApprovalContext")
    if network is None:
        scope = {"kind": "command", **item, **_text_fields(params, ("command", "cwd"))}
        known = "command" in scope
    else:
        scope = {"kind": "network", **_text_fields(network, ("host", "protocol"))}
        known = "host" in scope and scope.get("protocol") in _PROTOCOLS
    if params.get("kind", "command") != "command":
        blocked = "此命令审批子类型暂不支持。"
    elif params.get("additionalPermissions"):
        blocked = "此命令还请求额外权限，暂不支持批准。"
    else:
        blocked = "" if known else "缺少可确认的审批范围。"
    return {**scope, **_text_fields(params, ("reason",))}, blocked


def _file_scope(params: dict, item: dict) -> tuple[dict, str]:
    scope = {"kind": "fileChange", **item, **_text_fields(params, ("grantRoot", "reason"))}
    if params.get("grantRoot") is not None:
        return scope, "暂不支持授予会话范围的目录权限。"
    return scope, "" if scope.get("paths") else "缺少可确认的文件路径。"


def _permissions_scope(params: dict) -> tuple[dict, str]:
    requested = params.get("permissions")
    scope = {"kind": "permissions", "requested": requested, **_text_fields(params, ("cwd", "reason"))}
    return scope, "" if _known_permissions(requested) else "缺少可确认的权限范围。"


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _text_fields(data, names: tuple[str, ...]) -> dict:
    if not isinstance(data, dict):
        return {}
    return {name: data[name] for name in names if _text(data.get(name))}


def _known_permissions(requested) -> bool:
    return (isinstance(requested, dict) and bool(requested)
            and requested.keys() <= {"network", "fileSystem"}
            and _known_network(requested.get("network"))
            and _known_filesystem(requested.get("fileSystem"))
            and any(value is not None for value in requested.values()))


def _known_network(network) -> bool:
    return network is None or (isinstance(network, dict) and network.keys() == {"enabled"}
                               and isinstance(network["enabled"], bool))


def _known_filesystem(filesystem) -> bool:
    if filesystem is None:
        return True
    if not isinstance(filesystem, dict) or not filesystem.keys() <= {
            "entries", "read", "write", "globScanMaxDepth"}:
        return False
    depth = filesystem.get("globScanMaxDepth")
    return (_known_list(filesystem.get("entries"), _known_entry)
            and _known_list(filesystem.get("read"), _absolute_path)
            and _known_list(filesystem.get("write"), _absolute_path)
            and _known_depth(depth)
            and any(filesystem.get(key) for key in ("entries", "read", "write")))


def _known_depth(depth) -> bool:
    return depth is None or (type(depth) is int and depth > 0)


def _known_list(values, validate) -> bool:
    return values is None or (isinstance(values, list) and all(map(validate, values)))


def _absolute_path(value) -> bool:
    return _text(value) and (value.startswith("/") or PureWindowsPath(value).is_absolute())


def _known_entry(entry) -> bool:
    if not isinstance(entry, dict) or entry.keys() != {"path", "access"}:
        return False
    path = entry["path"]
    if entry["access"] not in ("read", "write", "deny") or not isinstance(path, dict):
        return False
    return _known_entry_path(path)


def _known_special(value) -> bool:
    if not isinstance(value, dict):
        return False
    if value.get("kind") == "project_roots":
        subpath = value.get("subpath")
        return value.keys() <= {"kind", "subpath"} and (subpath is None or _text(subpath))
    return value.keys() == {"kind"} and value["kind"] in (
        "root", "minimal", "tmpdir", "slash_tmp")


def _known_entry_path(path: dict) -> bool:
    kind = path.get("type")
    if not isinstance(kind, str) or kind not in _ENTRY_PATHS:
        return False
    field, validate = _ENTRY_PATHS[kind]
    return path.keys() == {field, "type"} and validate(path[field])


_ENTRY_PATHS = {
    "path": ("path", _absolute_path),
    "glob_pattern": ("pattern", _text),
    "special": ("value", _known_special),
}


def reply(method: str, decision: str, scope: dict) -> dict:
    if method == PERMISSIONS:
        return {"permissions": scope["requested"] if decision == "accept" else {},
                "scope": "turn"}
    return {"decision": decision}
