"""Check the source layout of the two distributions."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACR_SKILL = "acr/skills/check-cfps"
TESSL_SKILL = "skills/check-cfps"


def test_acr_selects_only_the_standalone_skill():
    manifest = (ROOT / "agent-plugin.yaml").read_text(encoding="utf-8")
    # The manifest's artifacts block is kept last. ACR selects the whole
    # declared skill tree, not only its entry point.
    assert manifest.split("\nartifacts:\n")[1:] == [
        f"  skills:\n    - id: check-cfps\n      path: {ACR_SKILL}\n"
    ]
    skill = ROOT / ACR_SKILL
    assert not any(
        path.is_symlink() for path in (skill, *skill.parents) if path.is_relative_to(ROOT)
    )
    assert sorted(skill.iterdir()) == [skill / "SKILL.md"]
    entry = skill / "SKILL.md"
    assert entry.is_file() and not entry.is_symlink()
    assert "\ncadence:" not in entry.read_text(encoding="utf-8")


def test_tessl_ships_only_discovery_with_one_cadence():
    manifest = json.loads((ROOT / ".tessl-plugin/plugin.json").read_text(encoding="utf-8"))
    nightly = ROOT / "skills/nightly-cfp-sync"
    assert manifest["skills"] == [TESSL_SKILL, "skills/nightly-cfp-sync"]
    assert set((ROOT / "skills").glob("*/SKILL.md")) == {
        ROOT / TESSL_SKILL / "SKILL.md",
        nightly / "SKILL.md",
    }
    assert "\ncadence:" not in (ROOT / TESSL_SKILL / "SKILL.md").read_text()
    # Core derives the task ID and prompt from the mount name and compares
    # these declaration fields before preserving the pending occurrence.
    lines = (nightly / "SKILL.md").read_text().split("---")[1].splitlines()
    assert {
        "name: nightly-cfp-sync",
        'cadence: "30 6 * * * (TZ=local)"',
        'agentModel: "claude-sonnet-5-5"',
        'script: "scripts/precheck-nightly-cfp-sync.py"',
        "precheck_timeout_ms: 90000",
        'evidence: "cfp-state.json#_last_checked"',
    } <= set(lines)
    assert (nightly / "scripts/stamp-cursor.py").is_file()
    assert not list((ROOT / "skills").rglob("mark-submitted.py"))


def test_nightly_discovery_is_self_contained_and_in_sync():
    subprocess.run(
        [sys.executable, "tools/sync-nightly-discovery.py", "--check"], cwd=ROOT, check=True
    )
    nightly = ROOT / "skills/nightly-cfp-sync"
    for path in nightly.rglob("*.md"):
        content = path.read_text()
        assert "tessl__check-cfps" not in content
        assert "skills/check-cfps/" not in content


def test_tessl_excludes_acr_distribution_sources():
    paths = ["agent-plugin.yaml", f"{ACR_SKILL}/SKILL.md"]
    result = subprocess.run(
        [
            "git",
            "-c",
            f"core.excludesFile={ROOT / '.tesslignore'}",
            "check-ignore",
            "--no-index",
            "--verbose",
            *paths,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    matches = [line.split("\t", 1) for line in result.stdout.splitlines()]
    assert [path for _, path in matches] == paths
    for provenance, _ in matches:
        source, _, pattern = provenance.rsplit(":", 2)
        assert source == str(ROOT / ".tesslignore")
        assert not pattern.startswith("!"), provenance
