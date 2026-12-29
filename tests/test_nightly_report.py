"""Exercise the scheduled handoff without tools, storage or a live provider."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/nightly-cfp-sync/scripts/check-report.py"
REPORT = {
    "existing_verify_failed": 0,
    "verification": "live",
    "sources": {"developers.events": {"status": "ok"}, "javaconferences.org": {"status": "empty"}},
}


def run_report(raw):
    return subprocess.run([sys.executable, str(SCRIPT)], input=raw, capture_output=True, text=True)


@pytest.mark.parametrize(
    "raw",
    [
        "{",
        json.dumps({**REPORT, "sources": {"developers.events": {"status": "unknown"}}}),
        json.dumps({**REPORT, "sources": {"developers.events": {"status": "unreachable"}}}),
        "[]",
        json.dumps({**REPORT, "feed_failure": "true"}),
        json.dumps(
            {
                "verification": "live",
                "sources": {
                    "developers.events": {"status": "ok"},
                    "javaconferences.org": {"status": "empty"},
                },
            }
        ),
        json.dumps({**REPORT, "existing_verify_failed": -1}),
        json.dumps({**REPORT, "existing_verify_failed": True}),
        json.dumps({**REPORT, "verification": "unknown"}),
        json.dumps({"verification": "live", "existing_verify_failed": 0}),
        json.dumps({**REPORT, "policy_warnings": "bad"}),
        json.dumps({**REPORT, "ambiguous_urls": {"example.org": "slug"}}),
    ],
)
def test_malformed_report_blocks_cursor(raw):
    result = run_report(raw)
    assert result.returncode == 1
    assert json.loads(result.stdout) == {"verdict": "failed"}
    assert "Rerun" in result.stderr


def test_feed_abort_overrides_a_success_report():
    result = run_report(json.dumps({**REPORT, "feed_failure": True}))
    assert result.returncode == 0
    assert json.loads(result.stdout)["verdict"] == "failed"


def test_empty_run_preserves_source_notice():
    warnings = ["developers.events: unreachable"]
    result = run_report(
        json.dumps(
            {
                **REPORT,
                "verification": "none-required",
                "sources": {**REPORT["sources"], "developers.events": {"status": "unreachable"}},
            }
        )
    )
    assert result.returncode == 0
    assert json.loads(result.stdout) == {
        "verdict": "ready",
        "notices": {"source_warnings": warnings},
    }


def test_skipped_verification_holds_cursor_but_keeps_notices():
    notices = {"existing_verify_failed": 2, "ambiguous_urls": {"example.org": ["a", "b"]}}
    result = run_report(json.dumps({**REPORT, **notices, "verification": "skipped"}))
    assert result.returncode == 0
    assert json.loads(result.stdout) == {"verdict": "skipped", "notices": notices}


def test_clean_run_has_no_notices():
    result = run_report(json.dumps(REPORT))
    assert result.returncode == 0
    assert json.loads(result.stdout) == {"verdict": "ready", "notices": {}}
