"""Feature #140 — arming a task with a launch provider.

`provider` rides inside the attempt's `params_json` (no schema change — the
column is Text), so a run launched through kimi keeps its provider next to its
other launch parameters. Claude-only dimensions (permission_mode/effort) are
validated against Claude's vocabulary only when the run is Claude's: a kimi
run skips them rather than dying on a vocabulary that means nothing there.
"""

from __future__ import annotations

import pytest

from lib.tasks.arm import parse_arm
from lib.tasks.capture import CaptureRejected


def test_arm_accepts_provider_kimi():
    fields = parse_arm({"provider": "kimi"})
    assert fields["params"]["provider"] == "kimi"


def test_arm_defaults_provider_claude():
    fields = parse_arm({})
    assert fields["params"]["provider"] == "claude"


def test_arm_rejects_unknown_provider():
    with pytest.raises(CaptureRejected) as err:
        parse_arm({"provider": "gpt5"})
    assert err.value.field == "provider"


def test_kimi_arm_holds_claude_words_to_kimi_vocabulary():
    """R5: kimi declares its own mode ids, so a Claude-only tier is refused
    rather than sent to an agent with no such mode."""
    with pytest.raises(CaptureRejected) as err:
        parse_arm({"provider": "kimi", "permission_mode": "acceptEdits"})
    assert err.value.field == "permission_mode"
    assert parse_arm({"provider": "kimi", "permission_mode": "plan"}
                     )["params"]["permission_mode"] == "plan"


def test_kimi_tmux_arm_drops_what_its_pane_cannot_carry():
    fields = parse_arm({"provider": "kimi", "launch": "tmux",
                        "permission_mode": "plan"})
    assert fields["params"]["permission_mode"] == ""
    assert fields["dropped"] == ["permission_mode"]


def test_claude_arm_still_validates_its_vocabulary():
    with pytest.raises(CaptureRejected) as err:
        parse_arm({"provider": "claude", "permission_mode": "omniscient"})
    assert err.value.field == "permission_mode"
