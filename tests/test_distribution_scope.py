"""Check the source layout of the two distributions."""

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACR_SKILL = "acr/skills/check-cfps"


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


def test_tessl_selects_the_legacy_overlay_without_a_submission_rule():
    manifest = json.loads((ROOT / ".tessl-plugin/plugin.json").read_text(encoding="utf-8"))
    assert sorted(manifest["skills"]) == [
        "skills/check-cfps",
        "skills/conference-followups",
        "skills/nightly-cfp-sync",
    ]
    assert "rules" not in manifest
    assert not (ROOT / "rules/conference-proposal-submission.md").exists()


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
