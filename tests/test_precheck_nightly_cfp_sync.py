"""Tests for skills/nightly-cfp-sync/scripts/precheck-nightly-cfp-sync.py."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from runpy import run_path
from shutil import copyfile

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_REL = "skills/nightly-cfp-sync/scripts/precheck-nightly-cfp-sync.py"


@pytest.fixture
def precheck():
    spec = importlib.util.spec_from_file_location(
        "precheck_nightly_cfp_sync_under_test", REPO_ROOT / SCRIPT_REL
    )
    if spec is None or spec.loader is None:
        raise ImportError(
            f"cannot load {SCRIPT_REL}: confirm SCRIPT_REL still points at the "
            "checked-in script (update it if the script was renamed/moved) and rerun pytest"
        )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_decide_wakes_when_cursor_absent(precheck, tmp_path):
    cursor = tmp_path / "missing.json"
    now = datetime(2026, 5, 2, 3, 0, tzinfo=UTC)
    result = precheck.decide(now, cursor)
    assert result["wake_agent"] is True
    assert result["data"]["reason"] == "no_cursor"


def test_decide_no_wake_within_cadence(precheck, tmp_path):
    cursor = tmp_path / "cursor.json"
    cursor.write_text(json.dumps({"schema_version": 1, "last_run": "2026-05-01T03:00:00Z"}))
    now = datetime(2026, 5, 2, 3, 0, tzinfo=UTC)
    result = precheck.decide(now, cursor)
    assert result["wake_agent"] is False
    assert result["data"]["reason"] == "within_cadence"


def test_decide_wakes_when_cadence_elapsed(precheck, tmp_path):
    cursor = tmp_path / "cursor.json"
    cursor.write_text(json.dumps({"schema_version": 1, "last_run": "2026-04-28T03:00:00Z"}))
    now = datetime(2026, 5, 2, 3, 0, tzinfo=UTC)
    result = precheck.decide(now, cursor)
    assert result["wake_agent"] is True
    assert result["data"]["reason"] == "cadence_elapsed"


def test_decide_wakes_at_three_day_near_miss(precheck, tmp_path):
    # jbaruch/nanoclaw#803, jbaruch/nanoclaw-admin#353: the cursor stamps at run
    # completion, so on a daily cron the "every third day" fire lands ~71.8h
    # after the last stamp. With the cap below the 72h multiple this MUST wake;
    # a 72h cap slipped the run to every fourth day. Guards against the cap
    # regressing back to an exact multiple of the daily cron interval.
    cursor = tmp_path / "cursor.json"
    cursor.write_text(json.dumps({"schema_version": 1, "last_run": "2026-04-29T03:12:00Z"}))
    now = datetime(2026, 5, 2, 3, 0, tzinfo=UTC)
    result = precheck.decide(now, cursor)
    assert result["wake_agent"] is True
    assert result["data"]["reason"] == "cadence_elapsed"


def test_decide_wakes_on_future_timestamp(precheck, tmp_path):
    cursor = tmp_path / "cursor.json"
    cursor.write_text(json.dumps({"schema_version": 1, "last_run": "2030-01-01T00:00:00Z"}))
    now = datetime(2026, 5, 2, 3, 0, tzinfo=UTC)
    result = precheck.decide(now, cursor)
    assert result["wake_agent"] is True
    assert result["data"]["reason"] == "cursor_future"


def test_decide_wakes_on_unparseable_iso(precheck, tmp_path):
    cursor = tmp_path / "cursor.json"
    cursor.write_text(json.dumps({"schema_version": 1, "last_run": "garbage"}))
    now = datetime(2026, 5, 2, 3, 0, tzinfo=UTC)
    result = precheck.decide(now, cursor)
    assert result["wake_agent"] is True
    assert result["data"]["reason"] == "cursor_unparseable"


def test_decide_wakes_on_unsupported_schema(precheck, tmp_path):
    cursor = tmp_path / "cursor.json"
    cursor.write_text(json.dumps({"schema_version": 99, "last_run": "2026-05-01T03:00:00Z"}))
    now = datetime(2026, 5, 2, 3, 0, tzinfo=UTC)
    result = precheck.decide(now, cursor)
    assert result["wake_agent"] is True
    assert result["data"]["reason"] == "cursor_error"


def test_decide_wakes_on_malformed_json(precheck, tmp_path):
    cursor = tmp_path / "cursor.json"
    cursor.write_text("{not valid")
    now = datetime(2026, 5, 2, 3, 0, tzinfo=UTC)
    result = precheck.decide(now, cursor)
    assert result["wake_agent"] is True
    assert result["data"]["reason"] == "cursor_error"


def test_decide_cursor_permission_denied_fails_open(precheck, tmp_path):
    locked_dir = tmp_path / "locked"
    locked_dir.mkdir()
    cursor = locked_dir / "cursor.json"
    cursor.write_text(json.dumps({"schema_version": 1, "last_run": "2026-05-01T03:00:00Z"}))
    os.chmod(locked_dir, 0o000)
    try:
        now = datetime(2026, 5, 2, 3, 0, tzinfo=UTC)
        result = precheck.decide(now, cursor)
        assert result["wake_agent"] is True
        assert result["data"]["reason"] == "cursor_error"
    finally:
        os.chmod(locked_dir, 0o700)


def test_main_emits_json_and_exits_zero_within_cap(tmp_path):
    cursor = tmp_path / "cursor.json"
    cursor.write_text(json.dumps({"schema_version": 1, "last_run": datetime.now(UTC).isoformat()}))
    env = {**os.environ, "NIGHTLY_CFP_SYNC_CURSOR": str(cursor)}
    proc = subprocess.run(
        ["python3", str(REPO_ROOT / SCRIPT_REL)],
        capture_output=True,
        text=True,
        timeout=10,
        env=env,
    )
    assert proc.returncode == 0
    payload = json.loads(proc.stdout)
    assert payload["wake_agent"] is False
    assert payload["data"]["reason"] == "within_cadence"
    assert "discovery" not in payload["data"]


def test_main_fails_open_on_unexpected_error(precheck, monkeypatch, capsys):
    """outer-boundary-process-contract: an unexpected exception inside the
    decision path must not crash the precheck (which the scheduler reads as
    'do not wake'). main() catches it at the boundary, emits a fail-open
    wake payload, and still exits 0."""

    def _boom(*_a, **_k):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(precheck, "decide", _boom)
    code = precheck.main([])
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert code == 0
    assert payload["wake_agent"] is True
    assert payload["data"]["reason"] == "precheck_error"
    assert "RuntimeError: unexpected" in payload["data"]["error"]


@pytest.fixture
def staged_discovery(tmp_path):
    # Exercise the subprocess boundary in a clone with only local stub providers.
    skills = tmp_path / "skills"
    nightly = tmp_path / SCRIPT_REL
    nightly.parent.mkdir(parents=True)
    copyfile(REPO_ROOT / SCRIPT_REL, nightly)
    scripts = skills / "check-cfps" / "scripts"
    scripts.mkdir(parents=True)
    for script in ("scheduled-discovery.py", "discovery_handoff.py"):
        copyfile(REPO_ROOT / "skills/check-cfps/scripts" / script, scripts / script)
    return nightly, scripts


@pytest.mark.parametrize(
    ("speaker", "fetch", "status", "diagnostic"),
    [
        (
            'print(\'{"candidates": [{"slug": "fixture"}]}\')',
            'print(\'{"cfps": [], "feed_failure": false}\')',
            "ready",
            None,
        ),
        ('raise SystemExit("private provider diagnostic")', "", "failed", "Sessionize discovery"),
        ('print("not JSON")', "", "failed", "Sessionize discovery"),
        ('print("x" * (1024 * 1024 + 1))', "", "failed", "Sessionize discovery output exceeds"),
        (
            "print('{\"candidates\": []}')",
            'print(\'{"cfps": [], "feed_failure": true}\')',
            "failed",
            "All CFP feeds failed",
        ),
        ("print('{\"candidates\": []}')", 'print("{}")', "failed", "source feed fetch"),
    ],
)
def test_due_precheck_hands_off_stubbed_discovery(
    staged_discovery, tmp_path, speaker, fetch, status, diagnostic
):
    nightly, scripts = staged_discovery
    (scripts / "discover-open-cfps.py").write_text(speaker)
    (scripts / "check-cfps-fetch.py").write_text(fetch)
    cursor = tmp_path / "cursor.json"
    original = '{"schema_version": 1, "last_run": "2020-01-01T00:00:00Z"}'
    cursor.write_text(original)
    proc = subprocess.run(
        ["python3", str(nightly)],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
        env={**os.environ, "NIGHTLY_CFP_SYNC_CURSOR": str(cursor)},
    )
    payload = json.loads(proc.stdout)
    assert payload["wake_agent"] is True
    assert payload["data"]["reason"] == "cadence_elapsed"
    assert datetime.fromisoformat(payload["data"]["run_start"]).tzinfo == UTC
    discovery = payload["data"]["discovery"]
    assert discovery["status"] == status
    if diagnostic is not None:
        assert diagnostic in discovery["error"]
        assert "private provider diagnostic" not in proc.stdout
    else:
        assert discovery["candidates"] == [{"slug": "fixture"}]
        assert discovery["fetch"] == {"cfps": [], "feed_failure": False}
    assert cursor.read_text() == original


@pytest.mark.parametrize("slow", ["a", "b", "ab"])
def test_slow_feed_does_not_discard_healthy_nightly_result(staged_discovery, slow):
    nightly, scripts = staged_discovery
    fetcher = REPO_ROOT / "skills/check-cfps/scripts/check-cfps-fetch.py"
    copyfile(fetcher, scripts / "real-fetch.py")
    (scripts / "discover-open-cfps.py").write_text(
        """print('{"candidates": [{"slug": "speaker-fixture"}]}')"""
    )
    (scripts / "check-cfps-fetch.py").write_text(
        f"slow = {slow!r}\n"
        """
import io
import json
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from runpy import run_path
from threading import Event

attempts = Path(__file__).with_suffix(".calls")
deadline_ms = int(datetime(2099, 1, 1, tzinfo=UTC).timestamp() * 1000)
feeds = {
    "https://developers.events/all-cfps.json": ("a", {
        "untilDate": deadline_ms,
        "link": "https://example.test/a",
        "conf": {"name": "Source A Conf", "location": "London, UK", "date": [deadline_ms]},
    }),
    "https://javaconferences.org/conferences.json": ("b", {
        "name": "Source B Conf",
        "locationName": "Madrid, Spain",
        "date": "2099-02-01",
        "cfpEndDate": "2099-01-01",
        "cfpLink": "https://example.test/b",
    }),
}

class StalledBody(io.BytesIO):
    def read(self, size=-1):
        Event().wait()

def urlopen(url, *, timeout):
    source, row = feeds[url]
    with attempts.open("a") as calls:
        calls.write(source)
    if source in slow:
        return StalledBody()
    return io.BytesIO(json.dumps([row]).encode())

urllib.request.urlopen = urlopen
main = run_path(str(Path(__file__).with_name("real-fetch.py")))["main"]
main.__globals__["NIGHTLY_FEEDS_TIMEOUT"] = 1
raise SystemExit(main())
"""
    )
    run = subprocess.run(
        ["python3", str(nightly), "--manual"],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    assert run.stderr == ""
    assert sorted((scripts / "check-cfps-fetch.calls").read_text()) == ["a", "b"]
    payload = json.loads(run.stdout)
    assert payload["wake_agent"] is True
    discovery = payload["data"]["discovery"]
    if slow == "ab":
        assert discovery == {"status": "failed", "error": "All CFP feeds failed"}
        return

    assert discovery["status"] == "ready"
    assert discovery["candidates"] == [{"slug": "speaker-fixture"}]
    fetch = discovery["fetch"]
    assert fetch["feed_failure"] is False
    failed, healthy = (
        ("developers.events", "javaconferences.org")
        if slow == "a"
        else ("javaconferences.org", "developers.events")
    )
    assert [row["source"] for row in fetch["cfps"]] == [healthy]
    assert fetch["sources"][healthy]["status"] == "ok"
    assert fetch["sources"][failed]["status"] == "unreachable"
    assert fetch["warnings"] == [
        f"Source {slow.upper()} ({failed}) unreachable: nightly fetch deadline exceeded"
    ]


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999"])
@pytest.mark.parametrize(
    ("child", "diagnostic"),
    [
        ("discover-open-cfps.py", "Sessionize discovery failed"),
        ("scheduled-discovery.py", "Discovery handoff failed"),
    ],
)
def test_non_finite_discovery_wakes_with_strict_json(staged_discovery, child, number, diagnostic):
    nightly, scripts = staged_discovery
    candidate = f'{{"candidates":[{{"slug":"fixture","name":{number}}}]}}'
    if child == "scheduled-discovery.py":
        candidate = (
            '{"wake_agent":true,"data":{"status":"ready",'
            '"fetch":{"cfps":[],"feed_failure":false},' + candidate[1:] + "}"
        )
    (scripts / child).write_text(f"print({candidate!r})")
    run = subprocess.run(
        ["python3", str(nightly), "--manual"],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    assert run.stderr == ""
    payload = json.loads(run.stdout)
    assert payload["wake_agent"] is True
    assert payload["data"]["reason"] == "manual"
    assert payload["data"]["run_start"]
    discovery = payload["data"]["discovery"]
    assert set(discovery) == {"status", "error"}
    assert discovery["status"] == "failed"
    assert diagnostic in discovery["error"]
    assert number not in run.stdout


def test_bounded_child_reader_times_out_even_with_stdout_open(staged_discovery):
    _, scripts = staged_discovery
    read_child_json = run_path(str(scripts / "discovery_handoff.py"))["read_child_json"]
    with pytest.raises(subprocess.TimeoutExpired):
        read_child_json(
            ["python3", "-c", "print('{}', flush=True); __import__('time').sleep(10)"], timeout=0.2
        )


def test_manual_precheck_bypasses_cap(staged_discovery, tmp_path):
    nightly, scripts = staged_discovery
    (scripts / "discover-open-cfps.py").write_text("""print('{"candidates": []}')""")
    (scripts / "check-cfps-fetch.py").write_text("""print('{"cfps": [], "feed_failure": false}')""")
    cursor = tmp_path / "cursor.json"
    cursor.write_text(json.dumps({"schema_version": 1, "last_run": datetime.now(UTC).isoformat()}))
    run = subprocess.run(
        ["python3", str(nightly), "--manual"],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
        env={**os.environ, "NIGHTLY_CFP_SYNC_CURSOR": str(cursor)},
    )
    payload = json.loads(run.stdout)
    assert payload["wake_agent"] is True
    assert payload["data"]["reason"] == "manual"
    assert payload["data"]["discovery"]["status"] == "ready"


def test_due_oversize_discovery_is_a_parseable_failure(staged_discovery, tmp_path):
    nightly, scripts = staged_discovery
    for script, data in [
        ("discover-open-cfps.py", "{'candidates': [{'slug': 'fixture', 'name': '界' * 200000}]}"),
        ("check-cfps-fetch.py", "{'cfps': [], 'feed_failure': False}"),
    ]:
        (scripts / script).write_text(
            "import json, sys\n"
            "from pathlib import Path\n"
            "assert sys.argv[1:] == ['--defer-state-filter']\n"
            "with Path(__file__).with_suffix('.calls').open('a') as calls:\n"
            "    calls.write('once\\n')\n"
            f"print(json.dumps({data}, ensure_ascii=False))\n",
            encoding="utf-8",
        )
    cursor = tmp_path / "cursor.json"
    original = '{"schema_version":1,"last_run":"2020-01-01T00:00:00Z"}'
    cursor.write_text(original)
    run = subprocess.run(
        ["python3", str(nightly)],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
        env={**os.environ, "NIGHTLY_CFP_SYNC_CURSOR": str(cursor)},
    )
    assert run.stderr == ""
    assert len(run.stdout) < 1024 * 1024
    payload = json.loads(run.stdout[-(1024 * 1024) :])
    assert payload["wake_agent"] is True
    assert payload["data"]["reason"] == "cadence_elapsed"
    assert payload["data"]["run_start"]
    discovery = payload["data"]["discovery"]
    assert set(discovery) == {"status", "error"}
    assert discovery["status"] == "failed"
    assert "exceeds" in discovery["error"]
    assert cursor.read_text() == original
    assert [path.read_text() for path in scripts.glob("*.calls")] == ["once\n", "once\n"]


def test_precheck_accepts_exact_limit_including_newline(precheck):
    payload = {
        "wake_agent": True,
        "data": {"reason": "manual", "discovery": {"status": "ready", "message": ""}},
    }
    discovery = payload["data"]["discovery"]
    discovery["message"] = "x" * (
        precheck.SCRIPT_MAX_OUTPUT_CHARS - len(precheck.serialize_wake(payload))
    )
    ready = precheck.serialize_wake(payload)
    assert len(ready) == precheck.SCRIPT_MAX_OUTPUT_CHARS
    assert json.loads(ready) == payload

    discovery["message"] += "x"
    assert json.loads(precheck.serialize_wake(payload))["data"]["discovery"]["status"] == "failed"


@pytest.mark.parametrize(
    "outcome",
    [
        subprocess.TimeoutExpired(["discovery"], 85),
        {"wake_agent": False},
    ],
)
def test_precheck_bad_handoff_wakes_for_failure(precheck, tmp_path, monkeypatch, outcome):
    def run(*_args, **_kwargs):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(precheck, "run_path", lambda _path: {"read_child_json": run})
    result = precheck.compose(datetime(2026, 5, 2, tzinfo=UTC), tmp_path / "missing")
    assert result["wake_agent"] is True
    assert result["data"]["discovery"]["status"] == "failed"
    assert "Discovery handoff failed" in result["data"]["discovery"]["error"]
