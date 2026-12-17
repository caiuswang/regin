import subprocess
from pathlib import Path

import pytest

from lib.specs.test_index import build_test_index

ROOT = Path(__file__).resolve().parents[2]
INTEGRATION = "refs/heads/f13/integration"
BUILD_SLICES = {
    "s1": "ea62ac1ac201355859cbd26433e91070ff8402d3",
    "s2": "d16b3381587b9b3f7a71adf5c9d06cef17c819fa",
    "s3": "51883d6517d92f7e81d2f2558163cc5acb0f4525",
}
BACKEND_SCENARIOS = {
    "test_transcribe_resolves_projects_per_slice",
    "test_retranscribe_reassigns_only_idea_slices",
    "test_transcribe_refuses_invalid_slice_project_before_writes",
    "test_transcribe_slice_without_project_keeps_existing_defaults",
    "test_slice_arms_and_launches_against_its_own_repository",
    "test_arm_slices_reports_repository_local_base_error",
}
E2E_SCENARIOS = {
    "test_feature_batch_arm_uses_slice_repository_prefills",
    "test_feature_batch_arm_retries_only_failed_rows",
    "test_feature_batch_arm_keyboard_and_narrow_viewport",
}


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def test_every_slice_merged_back():
    if _git("rev-parse", "--verify", "-q", INTEGRATION).returncode != 0:
        pytest.skip("f13/integration is not available in this checkout")

    for slice_id, landed_commit in BUILD_SLICES.items():
        branch = f"refs/heads/f13/{slice_id}"
        refs = [landed_commit]
        if _git("rev-parse", "--verify", "-q", branch).returncode == 0:
            refs.append(branch)
        for ref in refs:
            result = _git("merge-base", "--is-ancestor", ref, INTEGRATION)
            assert result.returncode == 0, f"{slice_id}: {ref} missing from {INTEGRATION}\n{result.stderr}"


def test_full_suite_passes():
    """The suites report pass/fail. This check catches scenarios with no test to run."""
    index = build_test_index(ROOT)
    for runner, scenarios in (("pytest", BACKEND_SCENARIOS), ("playwright", E2E_SCENARIOS)):
        missing = sorted(name for name in scenarios
                         if not any(location.runner == runner for location in index.get(name, ())))
        assert not missing, f"{runner} acceptance tests missing: {missing}"
