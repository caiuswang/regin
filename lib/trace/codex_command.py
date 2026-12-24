from __future__ import annotations

from lib.trace.transcript_parsers import _truncate_utf8

OUTPUT_CAP = 8_000
_COMMAND_CAP = 2_000
_TERMINAL_STATUSES = frozenset({"completed", "failed", "declined", "interrupted"})


def terminal_status(value: object, exit_code: object = None) -> str:
    status = value if isinstance(value, str) and value in _TERMINAL_STATUSES else "unknown"
    if type(exit_code) is int and status in ("completed", "unknown"):
        return "failed" if exit_code else "completed"
    return status


def input_attrs(command: str | None, cwd: str | None) -> dict:
    attrs = {"codex_command": True}
    if command:
        text, _ = _truncate_utf8(command, _COMMAND_CAP)
        attrs.update(command=text, command_preview=text[:200])
        if dropped := len(command.encode()) - len(text.encode()):
            attrs["command_truncated_bytes"] = dropped
    if cwd:
        attrs["cwd"] = cwd[:500]
    return attrs


def output_attrs(output: str | None, dropped: int = 0) -> dict:
    if output is None:
        return {}
    text, _ = _truncate_utf8(output, OUTPUT_CAP)
    dropped += len(output.encode()) - len(text.encode())
    return {"stdout": text, **({"stdout_truncated_bytes": dropped} if dropped else {})}
