"""S7 — the full suites cover every Acceptance Scenario of feature 197.

Running pytest and Playwright end to end is the slice's act; this test sits
inside that pytest run, so it cannot re-run it. What it can hold is the other
half of the bar: each Scenario's acceptance name is a pytest test of the same
name that a run collects and passes — not missing, renamed or skipped. All of
F197's Scenarios are backend behaviour, so none lives in the Playwright suite.
"""

from __future__ import annotations

import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

#: Feature 197's Acceptance Scenarios, in spec order, with the file that owns each.
SCENARIOS = {
    "test_codex_is_listed_without_the_experimental_flag": "tests/providers/test_codex_provider.py",
    "test_hooks_install_writes_all_events_and_trusts_them": "tests/hooks/test_codex_hooks_trust.py",
    "test_status_flags_an_untrusted_regin_hook": "tests/hooks/test_codex_hooks_trust.py",
    "test_hooks_install_without_codex_on_path": "tests/hooks/test_codex_hooks_trust.py",
    "test_subagent_hook_is_attributed_to_codex": "tests/providers/test_codex_provider.py",
    "test_rollout_import_builds_the_conversation": "tests/trace/test_codex_transcript.py",
    "test_legacy_rollout_is_parsed": "tests/trace/test_codex_transcript.py",
    "test_import_does_not_duplicate_hook_tool_spans": "tests/trace/test_codex_transcript.py",
    "test_rollout_import_is_idempotent": "tests/trace/test_codex_transcript.py",
    "test_subagent_nests_under_its_spawn_call": "tests/trace/test_codex_subagents.py",
    "test_stop_no_longer_ends_a_codex_session": "tests/providers/test_codex_provider.py",
    "test_mcp_register_uses_the_codex_cli": "tests/providers/test_codex_mcp_registration.py",
    "test_skills_deploy_to_the_agents_dir": "tests/providers/test_codex_provider.py",
    "test_codex_task_run_launches_over_app_server": "tests/tasks/test_codex_launch.py",
    "test_enqueue_during_an_active_turn_steers_it": "tests/tasks/test_codex_launch.py",
    "test_approval_request_parks_for_the_operator": "tests/tasks/test_codex_launch.py",
    "test_codex_cannot_launch_in_tmux": "tests/tasks/test_codex_launch.py",
}


def outcomes(junit: Path) -> dict[str, list[str]]:
    """Test function name → outcome of each case (parametrized ids folded in)."""
    found: dict[str, list[str]] = {}
    for case in ET.parse(junit).getroot().iter("testcase"):
        name = case.get("name", "").split("[", 1)[0]
        status = "passed"
        for tag in ("failure", "error", "skipped"):
            if case.find(tag) is not None:
                status = tag
        found.setdefault(name, []).append(status)
    return found


def scenario_gaps(found: dict[str, list[str]]) -> dict[str, list[str]]:
    return {name: found.get(name, ["missing"]) for name in SCENARIOS
            if set(found.get(name, [])) != {"passed"}}


def test_full_suite_passes(tmp_path):
    junit = tmp_path / "junit.xml"
    nodes = [f"{path}::{name}" for name, path in SCENARIOS.items()]
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "-p", "no:randomly", f"--junitxml={junit}", *nodes],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300,
    )
    assert junit.exists(), run.stdout[-3000:] + run.stderr[-2000:]
    gaps = scenario_gaps(outcomes(junit))
    assert not gaps, f"Scenarios with no passing same-named test: {gaps}\n{run.stdout[-3000:]}"


def test_skipped_or_absent_scenario_is_a_gap():
    found = {name: ["passed"] for name in SCENARIOS}
    found["test_legacy_rollout_is_parsed"] = ["passed", "skipped"]
    del found["test_codex_cannot_launch_in_tmux"]
    assert scenario_gaps(found) == {
        "test_legacy_rollout_is_parsed": ["passed", "skipped"],
        "test_codex_cannot_launch_in_tmux": ["missing"],
    }
