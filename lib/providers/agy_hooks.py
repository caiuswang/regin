"""Install/uninstall regin's hooks in Antigravity's named-group hooks.json.

Antigravity (`agy`) reads hooks from ``~/.gemini/config/hooks.json``, where
top-level keys are named hook groups (e.g. ``"regin"``, ``"regin-debug"``,
or user-owned groups like ``"my-lint"``). Inside each group, lifecycle events
use flat command arrays while tool events use matcher-grouped arrays:

* ``SessionStart``, ``PreInvocation``, ``Stop``:
  ``[{"type": "command", "command": "...", "timeout": 60}]``
* ``PreToolUse``, ``PostToolUse``:
  ``[{"matcher": "*", "hooks": [{"type": "command", "command": "...", "timeout": 60}]}]``

Regin owns only its matching commands under ``"regin"`` (hook_manager) and
``"regin-debug"`` (debug fan-out), leaving all other groups and foreign
checkouts untouched.
"""

from __future__ import annotations

import copy
import json
from typing import Callable

REGIN_GROUP = "regin"
DEBUG_GROUP = "regin-debug"
DEFAULT_MATCHER = "*"

MATCHER_GROUPED_EVENTS: frozenset[str] = frozenset({"PreToolUse", "PostToolUse"})
FLAT_EVENTS: frozenset[str] = frozenset({"SessionStart", "PreInvocation", "Stop"})


def is_grouped_event(event: str) -> bool:
    return event in MATCHER_GROUPED_EVENTS


def _read_data(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def _matcher_key(entry: dict):
    matcher = entry.get("matcher")
    try:
        hash(matcher)
    except TypeError:
        return repr(matcher)
    return matcher


def _iter_group_events(data: dict):
    for group_name, group_val in data.items():
        if not isinstance(group_name, str) or not isinstance(group_val, dict):
            continue
        for event, entries in group_val.items():
            if isinstance(event, str) and isinstance(entries, list):
                yield group_name, event, entries


def _iter_entry_hooks(entry) -> list[tuple[str, object, dict]]:
    """Return ``(shape, matcher_key, hook_dict)`` tuples from one list entry."""
    if not isinstance(entry, dict):
        return []
    inner = entry.get("hooks")
    if isinstance(inner, list):
        mkey = _matcher_key(entry)
        return [("grouped", mkey, h) for h in inner if isinstance(h, dict)]
    if "command" in entry:
        return [("flat", None, entry)]
    return []


def _iter_matching_hooks(path: str, is_ours: Callable[[str], bool]):
    data = _read_data(path)
    for group_name, event, entries in _iter_group_events(data):
        for entry in entries:
            for shape, mkey, hook in _iter_entry_hooks(entry):
                cmd = hook.get("command")
                if isinstance(cmd, str) and is_ours(cmd):
                    yield group_name, event, shape, mkey, hook


def installed_command_map(path: str, is_ours: Callable[[str], bool]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for _, event, _, _, hook in _iter_matching_hooks(path, is_ours):
        out.setdefault(event, []).append(hook["command"])
    return out


def installed_timeout_map(path: str, is_ours: Callable[[str], bool]) -> dict[str, list]:
    out: dict[str, list] = {}
    for _, event, _, _, hook in _iter_matching_hooks(path, is_ours):
        out.setdefault(event, []).append(hook.get("timeout"))
    return out


def routed_events(path: str, is_ours: Callable[[str], bool]) -> set[str]:
    return set(installed_command_map(path, is_ours))


def duplicate_events(path: str, is_ours: Callable[[str], bool]) -> list[str]:
    """Events carrying more than one copy of our hook for the same matcher."""
    counts: dict[tuple[str, object], int] = {}
    for _, event, _, mkey, _ in _iter_matching_hooks(path, is_ours):
        key = (event, mkey if is_grouped_event(event) else None)
        counts[key] = counts.get(key, 0) + 1
    return sorted({event for (event, _), n in counts.items() if n > 1})


def shape_drift_events(
    path: str,
    is_ours: Callable[[str], bool],
    expected_group: str = REGIN_GROUP,
) -> list[str]:
    """Routed events written in the wrong group or wrong flat/grouped shape."""
    drifted: set[str] = set()
    for group_name, event, shape, mkey, _ in _iter_matching_hooks(path, is_ours):
        if group_name != expected_group:
            drifted.add(event)
            continue
        if is_grouped_event(event):
            if shape != "grouped" or not isinstance(mkey, str) or not mkey:
                drifted.add(event)
        elif shape != "flat":
            drifted.add(event)
    return sorted(drifted)


def malformed_events(
    path: str,
    groups: tuple[str, ...] = (REGIN_GROUP, DEBUG_GROUP),
) -> list[str]:
    """Event keys under regin's groups whose value is not a list."""
    data = _read_data(path)
    out: set[str] = set()
    for group in groups:
        group_val = data.get(group)
        if not isinstance(group_val, dict):
            continue
        for event, entries in group_val.items():
            if isinstance(event, str) and not isinstance(entries, list):
                out.add(event)
    return sorted(out)


def _make_entry(event: str, command: str, timeout: int) -> dict:
    hook = {"type": "command", "command": command, "timeout": int(timeout)}
    if is_grouped_event(event):
        return {"matcher": DEFAULT_MATCHER, "hooks": [hook]}
    return hook


def _strip_grouped_entry(entry: dict, is_match: Callable[[str], bool]) -> tuple[dict | None, int]:
    inner = entry["hooks"]
    kept = [
        h for h in inner
        if not (isinstance(h, dict) and isinstance(h.get("command"), str) and is_match(h["command"]))
    ]
    dropped = len(inner) - len(kept)
    if dropped == 0:
        return entry, 0
    if not kept:
        return None, dropped
    return {**entry, "hooks": kept}, dropped


def _strip_event_entries(entries: list, is_match: Callable[[str], bool]) -> tuple[list, int]:
    kept_entries: list = []
    removed = 0
    for entry in entries:
        if not isinstance(entry, dict):
            kept_entries.append(entry)
            continue
        if isinstance(entry.get("hooks"), list):
            next_entry, dropped = _strip_grouped_entry(entry, is_match)
            removed += dropped
            if next_entry is not None:
                kept_entries.append(next_entry)
            continue
        cmd = entry.get("command")
        if isinstance(cmd, str) and is_match(cmd):
            removed += 1
            continue
        kept_entries.append(entry)
    return kept_entries, removed


def _strip_matching_from_data(data: dict, is_match: Callable[[str], bool]) -> int:
    total = 0
    for group_name in list(data.keys()):
        group_val = data[group_name]
        if not isinstance(group_val, dict):
            continue
        group_removed = 0
        for event in list(group_val.keys()):
            entries = group_val[event]
            if not isinstance(entries, list):
                continue
            filtered, dropped = _strip_event_entries(entries, is_match)
            group_removed += dropped
            if filtered or not dropped:
                group_val[event] = filtered
            else:
                del group_val[event]
        total += group_removed
        if group_removed and not group_val:
            del data[group_name]
    return total


def install(
    path: str,
    events: list[str],
    command_for_event: Callable[[str], str],
    *,
    timeout: int = 60,
    group: str = REGIN_GROUP,
    is_ours: Callable[[str], bool],
    write_json: Callable[[dict, str], None],
) -> bool:
    """Write or refresh regin's named group in hooks.json.

    Returns True when the file changed, False when already up to date.
    Preserves all other top-level groups and foreign-checkout entries.
    """
    existing = _read_data(path)
    updated = copy.deepcopy(existing)
    _strip_matching_from_data(updated, is_ours)

    if group in updated and not isinstance(updated[group], dict):
        return False
    target = updated.setdefault(group, {})
    for event in events:
        if event in target and not isinstance(target[event], list):
            continue
        target.setdefault(event, []).append(
            _make_entry(event, command_for_event(event), timeout)
        )

    if updated == existing:
        return False
    write_json(updated, path)
    return True


def uninstall(
    path: str,
    *,
    is_ours: Callable[[str], bool],
    write_json: Callable[[dict, str], None],
) -> int:
    """Remove matching hook entries across groups. Returns count removed."""
    data = _read_data(path)
    if not data:
        return 0
    removed = _strip_matching_from_data(data, is_ours)
    if not removed:
        return 0
    write_json(data, path)
    return removed
