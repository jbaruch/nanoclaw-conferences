"""Exercise the standalone package's local tracking CLI in offline fixtures."""

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

TRACKER = Path(__file__).resolve().parents[1] / "acr/skills/check-cfps/scripts/track-cfps.py"
OBSERVATION = {
    "event": "ExampleConf 2026",
    "official_url": "https://example.org/2026/cfp?edition=2026",
    "status": "open",
    "deadline": "October 1",
    "timezone": None,
    "verified_on": "2026-01-01",
}


def run(state, batch):
    return subprocess.run(
        [sys.executable, str(TRACKER), "--state", str(state)],
        input=json.dumps(batch),
        text=True,
        capture_output=True,
        check=False,
    )


def test_tracking_persists_updates_and_preserves_newer_evidence(tmp_path):
    state = tmp_path / "tracking.sqlite"
    other = dict(OBSERVATION, official_url="https://example.org/other")
    assert json.loads(run(state, [OBSERVATION, other]).stdout)["written"] == 2
    closed = dict(OBSERVATION, status="closed", verified_on="2026-01-02")
    closed["official_url"] += "#closure"
    assert json.loads(run(state, [closed]).stdout)["written"] == 1
    assert json.loads(run(state, [OBSERVATION]).stdout) == {"written": 0, "skipped_older": 1}
    with sqlite3.connect(state) as db:
        assert db.execute(
            "SELECT status, timezone FROM public_cfp_observations_v1 ORDER BY key"
        ).fetchall() == [("closed", None), ("open", None)]


@pytest.mark.parametrize(
    "invalid",
    [
        dict(OBSERVATION, status="unverified"),
        dict(OBSERVATION, official_url="https://user:pass@example.org/cfp"),
        dict(OBSERVATION, verified_on="9999-01-01"),
        OBSERVATION,
    ],
)
def test_invalid_batch_fails_before_opening_database(tmp_path, invalid):
    state = tmp_path / "tracking.sqlite"
    result = run(state, [OBSERVATION, invalid])
    assert result.returncode == 1
    assert "CFP tracking failed" in result.stderr
    assert not state.exists()


def test_empty_batch_does_not_create_state(tmp_path):
    state = tmp_path / "tracking.sqlite"
    assert json.loads(run(state, []).stdout) == {"written": 0, "skipped_older": 0}
    assert not state.exists()


def test_write_errors_are_reported_without_replacing_existing_file(tmp_path):
    state = tmp_path / "unrelated.json"
    state.write_text("{}")
    result = run(state, [OBSERVATION])
    assert result.returncode == 1
    assert "CFP tracking failed" in result.stderr
    assert state.read_text() == "{}"
