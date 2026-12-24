import json
import re
from pathlib import Path

from hook_manager.core import HookPayload
from lib.activity_log import get_activity_logger


log = get_activity_logger("hooks")
_HEADER = re.compile(r"\*\*\* (Add|Update|Delete) File: (.+)")
_CONTEXT = re.compile(r"@@(?: .*)?")
_MOVE = "*** Move to: "
_TEXT_RESULT = re.compile(
    r"Exit code: (-?[0-9]+)\r?\nWall time: [0-9]+(?:\.[0-9]+)? seconds\r?\nOutput:\r?\n"
)
_NONLOCAL = re.compile(r"//|\\|[^/\\]+:")


class _SkipPatch(Exception):
    pass


def _check_result(response: object) -> None:
    if isinstance(response, str):
        result = _TEXT_RESULT.match(response)
        if result:
            if result[1] != "0":
                raise _SkipPatch("nonzero_exit_code")
            return
        try:
            response = json.loads(response)
        except (ValueError, RecursionError):
            raise _SkipPatch("unknown_result_format") from None
    metadata = response.get("metadata") if isinstance(response, dict) else None
    code = metadata.get("exit_code") if isinstance(metadata, dict) else None
    if type(code) is not int:
        raise _SkipPatch("unknown_exit_code")
    if code != 0:
        raise _SkipPatch("nonzero_exit_code")


def _local_path(name: str) -> Path:
    if not name.strip() or "\0" in name or "\r" in name or _NONLOCAL.match(name):
        raise _SkipPatch("invalid_or_nonlocal_path")
    return Path(name)


def _update_state(state: str, line: str) -> str:
    if _CONTEXT.fullmatch(line):
        if state == "context":
            raise _SkipPatch("empty_chunk")
        return "context"
    if state == "end":
        if line.strip():
            raise _SkipPatch("unexpected_line_after_eof")
        return "end"
    if line == "*** End of File" and state == "body":
        return "end"
    if not line or line.startswith((" ", "+", "-")):
        return "body"
    raise _SkipPatch("invalid_update")


def _validate_update(lines: list[str]) -> None:
    state = "start"
    for line in lines:
        state = _update_state(state, line)
    if state not in ("body", "end"):
        raise _SkipPatch("empty_update")


def _target(action: str, name: str, body: list[str]) -> Path | None:
    path = _local_path(name)
    if action == "Delete":
        if body:
            raise _SkipPatch("invalid_delete")
        return None
    if action == "Add":
        if not all(line.startswith("+") for line in body):
            raise _SkipPatch("invalid_add")
        return path
    if body and body[0].startswith(_MOVE):
        path = _local_path(body.pop(0)[len(_MOVE):])
    _validate_update(body)
    return path


def _patch_lines(command: str) -> list[str]:
    raw = command.replace("\r\n", "\n").strip().split("\n")
    lines = [line.rstrip() if line.startswith("*** ") else line for line in raw]
    if lines[0] != "*** Begin Patch" or lines[-1] != "*** End Patch":
        raise _SkipPatch("invalid_boundaries")
    return lines


def _parse(command: str) -> list[Path]:
    lines = _patch_lines(command)
    paths = []
    i = 1
    while i < len(lines) - 1:
        if lines[i].startswith("*** Environment ID:"):
            raise _SkipPatch("environment_id")
        header = _HEADER.fullmatch(lines[i])
        if not header:
            raise _SkipPatch("invalid_header")
        i += 1
        start = i
        while i < len(lines) - 1 and not _HEADER.fullmatch(lines[i]):
            i += 1
        path = _target(*header.groups(), lines[start:i])
        if path is not None:
            paths.append(path)
    return paths


def _local_base(cwd: str | None) -> Path | None:
    if not isinstance(cwd, str) or not cwd.strip() or "\0" in cwd or "\r" in cwd:
        return None
    base = _local_path(cwd)
    return base if base.is_absolute() else None


def _readable_targets(paths: list[Path], cwd: str | None) -> list[str]:
    base = _local_base(cwd)
    seen = set()
    targets = []
    for path in paths:
        if not path.is_absolute():
            if base is None:
                continue
            path = base / path
        try:
            path = path.resolve(strict=True)
            if path in seen or not path.is_file():
                continue
            seen.add(path)
            if "\0" not in path.read_text(encoding="utf-8"):
                targets.append(str(path))
        except (OSError, UnicodeError):
            continue
    return targets


def patch_targets(payload: HookPayload) -> list[str]:
    if payload.event != "PostToolUse" or payload.tool_name != "apply_patch":
        return []
    if payload.resolved_provider.provider_id != "codex":
        return []
    try:
        if payload.raw.get("tool_target_is_remote", False) is not False:
            raise _SkipPatch("remote_target")
        inputs = payload.tool_input
        if not isinstance(inputs, dict) or not isinstance(inputs.get("command"), str):
            raise _SkipPatch("invalid_command")
        _check_result(payload.tool_response)
        targets = _readable_targets(_parse(inputs["command"]), payload.cwd)
        if not targets:
            raise _SkipPatch("no_readable_targets")
        return targets
    except _SkipPatch as exc:
        log.read("codex_patch_skipped", reason=str(exc))
        return []
