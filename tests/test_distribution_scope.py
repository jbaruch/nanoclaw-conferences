"""The ACR package ships discovery, not the Tessl account-action surfaces."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DISCOVERY = "skills/check-cfps"
SUBMISSION_RULE = "rules/conference-proposal-submission.md"


def test_acr_selects_only_the_discovery_tree():
    manifest = (ROOT / "agent-plugin.yaml").read_text(encoding="utf-8")
    # The pinned ACR publisher selects the entire declared skill tree.
    assert manifest.partition("\nartifacts:\n")[2].splitlines() == [
        "  skills:",
        "    - id: check-cfps",
        f"      path: {DISCOVERY}",
    ]
    for path in (ROOT / DISCOVERY).rglob("*.md"):
        text = path.read_text(encoding="utf-8").lower()
        for cue in (
            "submit to a named conference",
            "submit to [conf]",
            "подавай на [conf]",
            "private profile",
            "owner.answer.v1",
            "conference-proposal-submission",
            "mcp__gmail__",
            "mcp__google_calendar__",
        ):
            assert cue not in text, f"{path.relative_to(ROOT)} exposes {cue}"


def test_tessl_keeps_the_legacy_skills_and_submission_rule():
    manifest = json.loads((ROOT / ".tessl-plugin/plugin.json").read_text(encoding="utf-8"))
    assert set(manifest["skills"]) >= {
        DISCOVERY,
        "skills/conference-followups",
        "skills/nightly-cfp-sync",
    }
    assert SUBMISSION_RULE in manifest["rules"]
    rule = (ROOT / SUBMISSION_RULE).read_text(encoding="utf-8")
    assert "requires: check-cfps" in rule
    assert "owner.answer.v1" in rule and "Submit only after Baruch selects" in rule
    state_contract = ROOT / DISCOVERY / "references/state-management.md"
    assert "`status: sent`, `user_actioned: true`, update `updated`" in state_contract.read_text(
        encoding="utf-8"
    )
