import json
import shlex
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from runpy import run_path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/check-cfps/scripts/prepare-x-evidence.py"
PREPARE = run_path(str(SCRIPT))["prepare"]
NOW = datetime(2026, 12, 4, 18, tzinfo=UTC)
COMMAND = (sys.executable, str(SCRIPT), "--now", NOW.strftime("%Y-%m-%dT%H:%M:%SZ"))
SKILL = SCRIPT.parent.parent / "SKILL.md"
SNAPSHOT_PATH = "/workspace/group/state/social/x-conference-evidence.json"
RECEIVER_MOUNT = "/home/node/.claude/skills/tessl__check-cfps/scripts/prepare-x-evidence.py"


def pointer(post_id="101", **overrides):
    return {
        "id": post_id,
        "author_id": "202",
        "author": "public_author",
        "event_url": "https://sessionize.com/jvm-workshop-2027",
        "first_seen_for": "2026-12-03T14:58:00.000Z",
    } | overrides


def snapshot(*entries):
    return {"schema_version": 1, "entries": list(entries)}


def report(*entries, invalid=0, outside=0, conflicts=()):
    return {
        "pointers": list(entries),
        "invalid_rows": invalid,
        "out_of_window_rows": outside,
        "conflicting_ids": list(conflicts),
    }


def run(raw, tmp_path):
    return subprocess.run(
        COMMAND,
        input=raw,
        capture_output=True,
        text=True,
        cwd=tmp_path,
        check=False,
    )


def run_step_4(local, official_urls=()):
    step_4 = SKILL.read_text(encoding="utf-8").split("## Step 4", 1)[1].split("## Step 5", 1)[0]
    command = next(
        block.split("```", 1)[0]
        for block in step_4.split("```bash\n")[1:]
        if RECEIVER_MOUNT in block.split("```", 1)[0]
    )
    command = command.replace(SNAPSHOT_PATH, shlex.quote(str(local))).replace(
        f"python3 {RECEIVER_MOUNT}", shlex.join(COMMAND)
    )
    return subprocess.run(
        ["bash", "-e", "-c", f'official_cfp_urls=("$@")\n{command}', "step4", *official_urls],
        cwd=local.parent,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("case", ["missing", "malformed", "empty", "stale", "fresh-duplicate"])
def test_step_4_public_snapshot_is_optional(case, tmp_path):
    local = tmp_path / "x-conference-evidence.json"
    fresh = pointer()
    payloads = {
        "malformed": "{",
        "empty": json.dumps(snapshot()),
        "stale": json.dumps(snapshot(pointer(first_seen_for="2025-01-01T00:00:00.000Z"))),
        "fresh-duplicate": json.dumps(snapshot(fresh, fresh)),
    }
    if case != "missing":
        local.write_text(payloads[case], encoding="utf-8")
    state = tmp_path / "cfp-state.json"
    state.write_text("{}", encoding="utf-8")
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}

    result = run_step_4(local)

    assert result.returncode == 0, result.stderr
    if case in {"missing", "malformed"}:
        assert result.stdout == ""
    else:
        expected = {
            "empty": report(),
            "stale": report(outside=1),
            "fresh-duplicate": report(fresh),
        }[case]
        uncorroborated = [fresh["event_url"]] if case == "fresh-duplicate" else []
        assert json.loads(result.stdout) == expected | {"uncorroborated": uncorroborated}
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == before


@pytest.mark.parametrize(
    ("official_slug", "expected_uncorroborated"),
    [(None, True), ("jvm-workshop-2026", True), ("jvm-workshop-2027", False)],
    ids=["no-official-record", "other-edition", "exact-official-edition"],
)
def test_step_4_disposition_does_not_admit_or_duplicate_a_candidate(
    tmp_path, official_slug, expected_uncorroborated
):
    fresh = pointer()
    local = tmp_path / "x-conference-evidence.json"
    local.write_text(json.dumps(snapshot(fresh, pointer("102"))), encoding="utf-8")
    state = tmp_path / "cfp-state.json"
    state.write_text("{}", encoding="utf-8")
    build = run_path(str(SCRIPT.with_name("discover-open-cfps.py")))["build_candidates"]
    prepare_batch = run_path(str(SCRIPT.with_name("prepare-sessionize-batch.py")))["prepare"]
    events = (
        [
            {
                "name": "JVM Workshop",
                "cfpLink": f"https://sessionize.com/{official_slug}/",
                "cfpDates": {"endUtc": "2026-12-20T00:00:00Z"},
            }
        ]
        if official_slug
        else []
    )
    pool = build(events, set())["candidates"]
    checkpoint = tmp_path / "candidates.json"
    checkpoint.write_text(json.dumps(pool), encoding="utf-8")
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}

    result = run_step_4(local, [row["cfp_url"] for row in pool])

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        **report(fresh, pointer("102")),
        "uncorroborated": [fresh["event_url"]] if expected_uncorroborated else [],
    }
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == before
    entries = [
        dict(row, id=row["slug"], cohort="new") for row in json.loads(checkpoint.read_text())
    ]
    prepared = prepare_batch(entries)
    assert not prepared["non_sessionize"]
    assert not prepared["unverifiable"]
    assert prepared["sessionize"] == (
        [{"id": official_slug, "cohort": "new", "slug": official_slug}] if official_slug else []
    )


@pytest.mark.parametrize("copies", [1, 2], ids=["valid-pointer", "duplicate-pointer"])
def test_cli_reads_producer_shape_and_writes_only_stdout(tmp_path, copies):
    entry = pointer(author="202")
    state = tmp_path / "cfp-state.json"
    original = '{"jvm-workshop-2027":{"deadline":"2026-12-20","user_actioned":true}}'
    state.write_text(original, encoding="utf-8")

    result = run(json.dumps(snapshot(*([entry] * copies))), tmp_path)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == report(entry)
    assert state.read_text(encoding="utf-8") == original
    assert list(tmp_path.iterdir()) == [state]


def test_valid_pointer_cannot_replace_a_sessionize_verification_cohort(tmp_path, monkeypatch):
    advisory = run(json.dumps(snapshot(pointer())), tmp_path)
    assert advisory.returncode == 0, advisory.stderr
    (entry,) = json.loads(advisory.stdout)["pointers"]

    monkeypatch.delenv("SESSIONIZE_EVENT_API_KEY", raising=False)
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT.with_name("verify-sessionize.py")),
            "--run-dir",
            str(tmp_path),
        ],
        input=json.dumps([entry]),
        capture_output=True,
        text=True,
        cwd=tmp_path,
        check=False,
    )

    assert result.returncode == 1
    assert result.stdout == ""
    assert 'needs `cohort` of "new" or "stored"' in result.stderr
    assert not list(tmp_path.iterdir())


def test_freshness_is_inclusive_and_rejects_future_and_expired_entries():
    lower = pointer("111", first_seen_for="2026-11-30T18:00:00.000Z")
    upper = pointer("112", first_seen_for="2026-12-04T18:00:00.000Z")
    expired = pointer("111", first_seen_for="2026-11-30T17:59:59.999Z")
    future = pointer("112", first_seen_for="2026-12-04T18:00:00.001Z")
    assert PREPARE(snapshot(expired, lower, upper, future), now=NOW) == report(
        lower, upper, outside=2
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://sessionize.com/jvm-workshop-2027",
        "https://sessionize.com/jvm-workshop",
        "https://sessionize.com/JVM-workshop-2027",
        "https://www.sessionize.com/jvm-workshop-2027",
        "https://sessionize.com.evil.test/jvm-workshop-2027",
        "https://sessionize.com@elsewhere.test/jvm-workshop-2027",
        "https://sessionize.com:443/jvm-workshop-2027",
        "https://sessionize.com/jvm-workshop-2027?",
        "https://sessionize.com/jvm-workshop-2027#",
        "https://sessionize.com/jvm-workshop-2027/proposals",
        "https://sessionize.com/jvm-workshop-2027//",
        "https://sessionize.com/jvm%2dworkshop-2027",
        "https://sessionize.com/jvm-workshop-2027\n",
    ],
)
def test_rejects_non_edition_urls(url):
    assert PREPARE(snapshot(pointer(event_url=url)), now=NOW) == report(invalid=1)


@pytest.mark.parametrize(
    "entry",
    [
        None,
        {"first_seen_for": "2026-12-03T14:58:00.000Z", "post": {"id": "101"}},
        pointer("x-dm-101"),
        pointer("0101"),
        pointer(author_id=202),
        pointer(author="@public_author"),
        pointer(first_seen_for="2026-12-03T14:58:00+00:00"),
        pointer(first_seen_for="2026-11-31T14:58:00.000Z"),
        pointer(text="unexpected post text"),
        pointer(deadline="2026-12-20"),
    ],
)
def test_invalid_entry_does_not_discard_usable_pointers(entry):
    assert PREPARE(snapshot(entry, pointer()), now=NOW) == report(pointer(), invalid=1)


def test_collapses_normalized_replays_by_post_id_not_edition():
    first = pointer()
    trailing_slash = first | {"event_url": first["event_url"] + "/"}
    second = pointer("102")
    assert PREPARE(snapshot(first, trailing_slash, second), now=NOW) == report(first, second)


@pytest.mark.parametrize(
    "change",
    [
        {"author_id": "203", "author": "other_author"},
        {"event_url": "https://sessionize.com/jvm-workshop-2026"},
        {"first_seen_for": "2026-12-02T14:58:00.000Z"},
    ],
)
def test_conflicting_fresh_pointers_are_dropped(change):
    first = pointer()
    assert PREPARE(snapshot(first, first | change, first, pointer("102")), now=NOW) == report(
        pointer("102"), conflicts=["101"]
    )


@pytest.mark.parametrize(
    "raw",
    [
        "[",
        "[]",
        "null",
        '{"candidates":[],"unavailable":[]}',
        '{"conference_evidence":[]}',
        '{"schema_version":1,"discovery":{},"entries":[]}',
        '{"schema_version":2,"entries":[]}',
        '{"schema_version":true,"entries":[]}',
        '{"schema_version":1.0,"entries":[]}',
        '{"schema_version":1,"entries":{}}',
        '{"schema_version":1}',
    ],
)
def test_bad_input_is_not_an_empty_snapshot(raw, tmp_path):
    result = run(raw, tmp_path)
    assert result.returncode == 1
    assert result.stdout == ""
    assert "Expected a Socials schema-1 pointer snapshot" in result.stderr


def test_missing_snapshot_produces_no_advisory_output_or_files(tmp_path):
    result = run("", tmp_path)
    assert result.returncode == 1
    assert result.stdout == ""
    assert "Expected a Socials schema-1 pointer snapshot" in result.stderr
    assert not list(tmp_path.iterdir())


def test_cli_rejects_an_invalid_clock_override(tmp_path):
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--now", "2026-12-04T18:00:00"],
        input=json.dumps(snapshot(pointer())),
        capture_output=True,
        text=True,
        cwd=tmp_path,
        check=False,
    )
    assert result.returncode == 2
    assert result.stdout == ""
    assert "--now must be a UTC instant" in result.stderr


def test_empty_snapshot_is_valid():
    assert PREPARE(snapshot(), now=NOW) == report()
