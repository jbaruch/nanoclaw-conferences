"""Guard the split between the public ACR skill and the Tessl overlay."""

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACR_SKILL = Path("acr/skills/check-cfps")
ACR_FILES = {
    "SKILL.md",
    "references/public-sources.md",
    "references/tracking-state.md",
    "scripts/track-cfps.py",
}


def test_acr_selects_only_the_standalone_skill():
    manifest = (ROOT / "agent-plugin.yaml").read_text(encoding="utf-8")
    # ACR includes the full declared skill directory. Keep the artifacts block
    # last and reject any additional artifact or included source.
    assert manifest.split("\nartifacts:\n")[1:] == [
        f"  skills:\n    - id: check-cfps\n      path: {ACR_SKILL.as_posix()}\n"
    ]
    skill = ROOT / ACR_SKILL
    assert all(not (ROOT / path).is_symlink() for path in (ACR_SKILL, *ACR_SKILL.parents))
    paths = list(skill.rglob("*"))
    assert not any(path.is_symlink() for path in paths)
    assert {path.relative_to(skill).as_posix() for path in paths if path.is_file()} == ACR_FILES


def test_tessl_keeps_the_existing_overlay():
    manifest = json.loads((ROOT / ".tessl-plugin/plugin.json").read_text(encoding="utf-8"))
    assert manifest["skills"] == [
        "skills/check-cfps",
        "skills/nightly-cfp-sync",
        "skills/conference-followups",
    ]
    assert "rules" not in manifest


def test_tessl_excludes_acr_sources():
    paths = ["agent-plugin.yaml", *(str(ACR_SKILL / path) for path in sorted(ACR_FILES))]
    ignore = ROOT / ".tesslignore"
    result = subprocess.run(
        ["git", "-c", f"core.excludesFile={ignore}", "check-ignore", "--no-index", "-v", *paths],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    matches = [line.split("\t", 1) for line in result.stdout.splitlines()]
    assert [path for _, path in matches] == paths
    for provenance, _ in matches:
        source, _, pattern = provenance.rsplit(":", 2)
        assert source == str(ignore)
        assert not pattern.startswith("!")
