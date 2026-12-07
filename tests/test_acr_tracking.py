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
            "SELECT status, timezone, schema_version FROM public_cfp_observations_v1 ORDER BY key"
        ).fetchall() == [("closed", None, 1), ("open", None, 1)]


@pytest.mark.parametrize("same_batch", [False, True])
def test_reused_url_preserves_each_edition_and_updates_only_the_matching_one(tmp_path, same_batch):
    state = tmp_path / "tracking.sqlite"
    url = "https://example.org/cfp"
    prior = dict(OBSERVATION, official_url=url, status="closed")
    current = dict(prior, event="ExampleConf 2027", status="open", verified_on="2026-02-01")
    if same_batch:
        result = run(state, [prior, current])
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == {"written": 2, "skipped_older": 0}
    else:
        for edition in (prior, current):
            assert json.loads(run(state, [edition]).stdout) == {"written": 1, "skipped_older": 0}
    update = dict(
        current,
        event=" exampleconf  2027 ",
        official_url="https://EXAMPLE.org/cfp#deadline",
        deadline="November 1",
        verified_on="2026-02-02",
    )
    assert json.loads(run(state, [update]).stdout) == {"written": 1, "skipped_older": 0}
    assert json.loads(run(state, [current]).stdout) == {"written": 0, "skipped_older": 1}
    with sqlite3.connect(state) as db:
        assert db.execute(
            "SELECT event, status, deadline, verified_on FROM public_cfp_observations_v1 "
            "ORDER BY verified_on"
        ).fetchall() == [
            (prior["event"], "closed", "October 1", "2026-01-01"),
            (update["event"], "open", "November 1", "2026-02-02"),
        ]


@pytest.mark.parametrize(
    "invalid",
    [
        dict(OBSERVATION, status="unverified"),
        dict(OBSERVATION, official_url="https://user:pass@example.org/cfp"),
        dict(OBSERVATION, event="ExampleConf \ud800 2027"),
        dict(OBSERVATION, official_url="https://example.org/\ud800"),
        dict(OBSERVATION, event="OtherConf 2026", deadline="October 1\ud800"),
        dict(OBSERVATION, event="OtherConf 2026", timezone="UTC\ud800"),
        dict(OBSERVATION, verified_on="9999-01-01"),
        OBSERVATION,
        dict(
            OBSERVATION,
            event=" exampleconf  2026 ",
            official_url=OBSERVATION["official_url"] + "#cfp",
        ),
    ],
)
def test_invalid_batch_fails_before_opening_database(tmp_path, invalid):
    state = tmp_path / "tracking.sqlite"
    result = run(state, [OBSERVATION, invalid])
    assert result.returncode == 1
    assert "CFP tracking failed" in result.stderr
    assert "correct the JSON batch on stdin" in result.stderr
    assert "Traceback" not in result.stderr
    assert not result.stdout
    assert not state.exists()


def test_empty_batch_does_not_create_state(tmp_path):
    state = tmp_path / "tracking.sqlite"
    assert json.loads(run(state, []).stdout) == {"written": 0, "skipped_older": 0}
    assert not state.exists()


def test_memory_state_is_rejected_without_reporting_a_write(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = run(":memory:", [OBSERVATION])
    assert result.returncode == 1
    assert "on-disk SQLite file" in result.stderr
    assert not result.stdout
    assert not list(tmp_path.iterdir())


def test_relative_disk_state_persists_valid_unicode_and_same_date_updates(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    state = Path("tracking.sqlite")
    observation = dict(OBSERVATION, event="Conférence 2026")
    for status in ("open", "closed"):
        result = run(state, [dict(observation, status=status)])
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == {"written": 1, "skipped_older": 0}
    with sqlite3.connect(state) as db:
        assert db.execute("SELECT event, status FROM public_cfp_observations_v1").fetchall() == [
            (observation["event"], "closed")
        ]


def test_write_errors_are_reported_without_replacing_existing_file(tmp_path):
    state = tmp_path / "unrelated.json"
    state.write_text("{}")
    result = run(state, [OBSERVATION])
    assert result.returncode == 1
    assert "CFP tracking failed" in result.stderr
    assert f"could not write --state {str(state)!r}" in result.stderr
    assert "new file in an existing writable directory" in result.stderr
    assert not result.stdout
    assert state.read_text() == "{}"


def test_missing_parent_reports_remedy_without_creating_directories(tmp_path):
    state = tmp_path / "missing directory" / "tracking.sqlite"
    result = run(state, [OBSERVATION])
    assert result.returncode == 1
    assert f"could not write --state {str(state)!r}" in result.stderr
    assert "new file in an existing writable directory" in result.stderr
    assert not result.stdout
    assert not state.parent.exists()


def test_tracker_does_not_modify_unreleased_unversioned_table(tmp_path):
    state = tmp_path / "tracking.sqlite"
    with sqlite3.connect(state) as db:
        db.execute(
            """CREATE TABLE public_cfp_observations_v1 (
                key TEXT PRIMARY KEY, event TEXT NOT NULL, official_url TEXT NOT NULL,
                status TEXT NOT NULL, deadline TEXT, timezone TEXT, verified_on TEXT NOT NULL
            )"""
        )
    before = state.read_bytes()
    result = run(state, [OBSERVATION])
    assert result.returncode == 1
    assert "schema_version" in result.stderr
    assert "new file in an existing writable directory" in result.stderr
    assert not result.stdout
    assert state.read_bytes() == before


@pytest.mark.parametrize("version", [2, None])
def test_unsupported_stored_version_rejects_entire_batch(tmp_path, version):
    state = tmp_path / "tracking.sqlite"
    assert run(state, [OBSERVATION]).returncode == 0
    with sqlite3.connect(state) as db:
        db.execute("ALTER TABLE public_cfp_observations_v1 RENAME TO fixture_v1")
        db.execute(
            """CREATE TABLE public_cfp_observations_v1 (
                key TEXT PRIMARY KEY, event TEXT NOT NULL, official_url TEXT NOT NULL,
                status TEXT NOT NULL, deadline TEXT, timezone TEXT, verified_on TEXT NOT NULL,
                schema_version INTEGER
            )"""
        )
        db.execute(
            """INSERT INTO public_cfp_observations_v1
            SELECT key, event, official_url, status, deadline, timezone, verified_on, ?
            FROM fixture_v1""",
            (version,),
        )
        db.execute("DROP TABLE fixture_v1")
    before = state.read_bytes()
    new = dict(OBSERVATION, event="OtherConf 2026")
    same_date = dict(OBSERVATION, status="closed")
    for batch in ([new, same_date], [new]):
        result = run(state, batch)
        assert result.returncode == 1
        assert "unsupported schema_version" in result.stderr
        assert not result.stdout
        assert state.read_bytes() == before


def test_database_error_rolls_back_earlier_writes_in_batch(tmp_path):
    state = tmp_path / "tracking.sqlite"
    assert run(state, [OBSERVATION]).returncode == 0
    with sqlite3.connect(state) as db:
        db.execute(
            """CREATE TRIGGER reject_closed BEFORE INSERT ON public_cfp_observations_v1
            WHEN NEW.status = 'closed' BEGIN SELECT RAISE(ABORT, 'fixture rejection'); END"""
        )
    update = dict(OBSERVATION, deadline="November 1", verified_on="2026-01-02")
    rejected = dict(OBSERVATION, event="OtherConf 2026", status="closed")
    result = run(state, [update, rejected])
    assert result.returncode == 1
    assert "fixture rejection" in result.stderr
    assert not result.stdout
    with sqlite3.connect(state) as db:
        assert db.execute("SELECT deadline FROM public_cfp_observations_v1").fetchall() == [
            (OBSERVATION["deadline"],)
        ]
