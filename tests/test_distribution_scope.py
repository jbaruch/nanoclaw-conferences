"""Check the source layout of the two distributions."""

import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACR_SKILL = "acr/skills/check-cfps"
TESSL_SKILL = "skills/nightly-cfp-sync"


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


def test_tessl_keeps_one_listed_skill_at_the_deployed_cadence_identity():
    manifest = json.loads((ROOT / ".tessl-plugin/plugin.json").read_text(encoding="utf-8"))
    nightly = ROOT / TESSL_SKILL
    assert manifest["skills"] == [TESSL_SKILL]
    assert sorted((ROOT / "skills").glob("*/SKILL.md")) == [nightly / "SKILL.md"]
    # Core derives the task ID and prompt from the mount name and compares
    # these declaration fields before preserving the pending occurrence.
    lines = (nightly / "SKILL.md").read_text().split("---")[1].splitlines()
    assert {
        "name: nightly-cfp-sync",
        'cadence: "30 6 * * * (TZ=local)"',
        "list-in-default-session: true",
        'agentModel: "claude-sonnet-5-5"',
        'script: "scripts/precheck-nightly-cfp-sync.py"',
        "precheck_timeout_ms: 90000",
        'evidence: "cfp-state.json#_last_checked"',
    } <= set(lines)
    assert (nightly / "scripts/precheck-nightly-cfp-sync.py").is_file()
    assert (nightly / "scripts/stamp-cursor.py").is_file()
    assert not list((ROOT / "skills").rglob("mark-submitted.py"))


def test_nightly_discovery_uses_only_its_own_shipped_references():
    nightly = ROOT / TESSL_SKILL
    assert not any(path.is_symlink() for path in nightly.rglob("*"))
    for path in nightly.rglob("*.md"):
        content = path.read_text()
        assert "Skill(" not in content, path
        assert "tessl__check-cfps" not in content, path
        assert "skills/check-cfps/" not in content, path
        for reference in re.findall(r"\breferences/[\w-]+\.md\b", content):
            assert (nightly / reference).is_file(), (path, reference)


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
