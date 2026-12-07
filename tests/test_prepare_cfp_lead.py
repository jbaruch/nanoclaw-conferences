"""Exercise the pre-checkpoint lead helper with synthetic evidence and state."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/nightly-cfp-sync/scripts/prepare-cfp-lead.py"
EVIDENCE = {
    "name": "Synthetic Conf 2024",
    "cfp_url": "https://SESSIONIZE.COM/synthetic-2024?ref=tracking#cfp",
    "deadline": "2024-06-30",
    "city": "Synthetic City",
    "conf_date": "2024-09-01",
}


def _run(state_path, *, pool=None, evidence=EVIDENCE):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--state", str(state_path)],
        input=json.dumps({"pool": [] if pool is None else pool, "evidence": evidence}),
        text=True,
        capture_output=True,
        check=False,
    )


def test_official_evidence_becomes_sessionize_candidate(tmp_path):
    state_path = tmp_path / "missing.json"
    result = _run(
        state_path,
        pool=[{"name": "Synthetic Conf 2023", "cfp_url": "https://sessionize.com/synthetic-2023/"}],
        evidence={
            **EVIDENCE,
            "name": "  Synthetic Conf 2024  ",
            "lead_url": "https://example.test/announcement",
            "event_hint": "Other Edition",
            "slug": "other-edition",
            "source": "example.test",
        },
    )

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "result": "candidate",
        "candidate": {
            **EVIDENCE,
            "cfp_url": "https://sessionize.com/synthetic-2024/",
            "slug": "synthetic-2024",
            "source": "sessionize-speaker-api",
        },
    }
    assert not state_path.exists()


@pytest.mark.parametrize(
    "row",
    [
        {"slug": "synthetic-2024"},
        {"slug": "imported-key", "cfp_url": "http://sessionize.com/synthetic-2024/?ref=feed"},
        {"name": "  SYNTHETIC CONF 2024  ", "cfp_url": "https://example.test/cfp"},
    ],
)
def test_pool_duplicate_does_not_return_replacement(tmp_path, row):
    result = _run(tmp_path / "missing.json", pool=[{**row, "deadline": "2024-06-15"}])

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"result": "duplicate", "matched_in": "pool"}


@pytest.mark.parametrize(
    ("key", "identity"),
    [
        ("synthetic-2024", {}),
        ("legacy-key", {"slug": "synthetic-2024"}),
        ("legacy-key", {"cfp_url": "http://sessionize.com/synthetic-2024/#cfp"}),
        ("legacy-key", {"cfp_url": "https://sessionize.com/Synthetic-2024/details"}),
    ],
)
def test_state_duplicate_never_changes_existing_deadline(tmp_path, key, identity):
    state_path = tmp_path / "cfp-state.json"
    original = json.dumps(
        {key: {**identity, "status": "dismissed", "user_actioned": True, "deadline": "2024-06-15"}}
    )
    state_path.write_text(original, encoding="utf-8")

    result = _run(state_path)

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"result": "duplicate", "matched_in": "state"}
    assert state_path.read_text(encoding="utf-8") == original


@pytest.mark.parametrize(
    "url",
    [
        "https://sessionize.com.example.test/synthetic-2024/",
        "https://sessionize.com@example.test/synthetic-2024/",
        "https://user:pass@sessionize.com/synthetic-2024/",
        "http://sessionize.com/synthetic-2024/",
        "https://sessionize.com/",
        "https://sessionize.com/synthetic-2024/another-edition/",
        "https://sessionize.com/\tsynthetic-2024/",
    ],
)
def test_unsupported_official_url_does_not_create_candidate(tmp_path, url):
    result = _run(tmp_path / "missing.json", evidence={**EVIDENCE, "cfp_url": url})

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["result"] == "rejected"
    assert payload["reason"]
    assert "candidate" not in payload


def test_unusable_state_fails_without_emitting_a_candidate(tmp_path):
    state_path = tmp_path / "cfp-state.json"
    state_path.write_text("[]", encoding="utf-8")

    result = _run(state_path)

    assert result.returncode == 1
    assert result.stdout == ""
    assert "expected a state object" in result.stderr
