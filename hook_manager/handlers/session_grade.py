"""Handler: grade a session on the mechanical screen tier when it ends.

`grade_session` had only manual callers (`regin grade run`, the grades page),
so `session_grades` stopped growing the day nobody ran it by hand. SessionEnd is
the event that makes a session gradeable; the screen tier reads span evidence
only, no judge agent.

It runs as a detached `regin grade run` rather than inline: Claude Code gives
SessionEnd hooks a short budget while it exits and kills what overruns, and the
grade must neither be lost to that nor delay the exit.

Distillation stays off: it spawns an external agent, a per-run decision for an
operator, not a side effect of every session closing. A later manual or deep
grade supersedes this one (`latest_grades` keeps the newest row per axis).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from ..core import HookPayload, HookResponse

_CLI = Path(__file__).resolve().parents[2] / 'cli' / 'regin.py'


def grade_command(trace_id: str) -> list[str]:
    return [sys.executable, str(_CLI), 'grade', 'run', trace_id,
            '--tier', 'screen', '--no-distill']


def handle_end(payload: HookPayload) -> HookResponse | None:
    trace_id = payload.session_id
    if not trace_id:
        return None
    try:
        from lib.settings import settings
        if not (settings.grader.enabled and settings.grader.grade_on_session_end):
            return None
        subprocess.Popen(
            grade_command(trace_id), cwd=str(_CLI.parents[1]),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception:  # noqa: BLE001 — housekeeping never breaks SessionEnd
        pass
    return None
