"""F184 round-1 capture: screenshots archived and every P# carries a verdict.

Both artifacts live outside git on purpose — the screenshots under the main
checkout's gitignored ``frontend/screenshots/``, the gap table in the S2
task's body in the operator's database — so these tests read the main
checkout and skip where it is not present (CI, a fresh clone).
"""

from __future__ import annotations

import re
import sqlite3
import subprocess
from pathlib import Path

import pytest

ROUND = "frontend/screenshots/f184/round-1"
S2_EXTERNAL_ID = "184:S2"
VIEWPORTS = ("1440", "390")
SECTIONS = "BCDEFGHIJKLM"
PROBLEMS = [f"P{n}" for n in range(1, 11)]


def _main_checkout() -> Path:
    proc = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True, text=True, cwd=Path(__file__).parent)
    if proc.returncode != 0:
        pytest.skip(f"not inside a git checkout: {proc.stderr.strip()}")
    return Path(proc.stdout.strip()).parent


def _s2_body() -> str:
    db = _main_checkout() / "db" / "regin.db"
    if not db.exists():
        pytest.skip(f"{db} not present")
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        row = conn.execute(
            "SELECT body FROM agent_tasks WHERE external_id = ?",
            (S2_EXTERNAL_ID,)).fetchone()
    finally:
        conn.close()
    if row is None:
        pytest.skip(f"no task with external_id {S2_EXTERNAL_ID}")
    return row[0] or ""


def _gap_rows(body: str) -> dict[str, str]:
    """First cell → verdict cell (5th column) for every gap-table row."""
    rows = {}
    for line in body.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 6 and not set(cells[0]) <= {"-"}:
            rows[cells[0]] = cells[4]
    return rows


def test_round_screenshots_archived():
    root = _main_checkout() / ROUND
    if not root.is_dir():
        pytest.skip(f"{root} not present")
    for side in ("design", "current"):
        names = [p.name for p in (root / side).glob("*.png")]
        for vp in VIEWPORTS:
            assert any(n.startswith(f"{vp}-") for n in names), \
                f"{side}/ has no {vp} screenshot"


def test_every_problem_has_verdict():
    body = _s2_body()
    assert "差距表" in body, "S2 body carries no gap table"
    rows = _gap_rows(body)
    for p in PROBLEMS:
        assert p in rows, f"{p} has no row in the gap table"
        assert re.search("采纳|拒绝", rows[p]), \
            f"{p} verdict is not 采纳/拒绝: {rows[p]!r}"
    covered = {k[0] for k in rows if re.match(r"^[B-M]\d", k)}
    assert covered == set(SECTIONS), \
        f"sections missing from the gap table: {sorted(set(SECTIONS) - covered)}"
