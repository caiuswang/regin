"""S5 — feature 192's acceptance: every scenario has a test, and the feature
page's own Playwright specs pass.

The pytest leg is the run this test sits inside (`pytest -q -n auto
--dist=loadfile`); running pytest again from here would only re-run itself.
The Playwright leg runs on private ports and a private scratch dir so it
cannot collide with a developer's suite on the default 8322/5174.
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
FRONTEND = REPO_ROOT / "frontend"

SCENARIOS = (
    "test_overview_has_no_acceptance_or_status",
    "test_overview_lists_tasks",
    "test_overview_tasks_truncate_to_workbench",
    "test_ledger_payload_serves_cost_fields",
    "test_overview_facts_keep_cost_line",
    "test_follow_up_button_on_overview_only",
    "test_follow_up_hidden_for_viewer",
    "test_task_sessions_are_spaced_and_distinct",
    "test_slices_tail_endpoint_removed",
    "test_slices_tail_button_removed",
    "test_declare_with_follows_picker",
    "test_declare_follows_prefilled_and_clearable",
)

SPECS = (
    "tests/f184-feature-page.spec.js",
    "tests/feature-slices.spec.js",
    "tests/feature-section-nav.spec.js",
    "tests/feature-task-sessions.spec.js",
    "tests/f180-dialogs.spec.js",
    "tests/f192-declare-follows.spec.js",
)

_PY_DEF = re.compile(r"^(?:async )?def (test_\w+)\(", re.M)
_JS_TEST = re.compile(r"""\btest\(\s*['"`](test_\w+)""")


def _defined() -> set[str]:
    names: set[str] = set()
    for path in (REPO_ROOT / "tests").rglob("test_*.py"):
        names.update(_PY_DEF.findall(path.read_text()))
    for path in (FRONTEND / "tests").glob("*.spec.js"):
        names.update(_JS_TEST.findall(path.read_text()))
    return names


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_feature_page_gates_pass(tmp_path):
    defined = _defined()
    missing = [name for name in SCENARIOS if name not in defined]
    assert not missing, "acceptance scenarios without a test: " + ", ".join(missing)

    if not (FRONTEND / "node_modules").exists() or shutil.which("npx") is None:
        pytest.skip("frontend/node_modules not installed — run `cd frontend && npm ci`")

    env = {
        **os.environ,
        "REGIN_E2E_API_PORT": str(_free_port()),
        "REGIN_E2E_VITE_PORT": str(_free_port()),
        "REGIN_E2E_SCRATCH": str(tmp_path / "scratch"),
    }
    run = subprocess.run(
        ["npx", "playwright", "test", "--project=chromium", "--reporter=line",
         f"--output={tmp_path / 'test-results'}", *SPECS],
        cwd=FRONTEND, env=env, capture_output=True, text=True, timeout=540,
    )
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]
