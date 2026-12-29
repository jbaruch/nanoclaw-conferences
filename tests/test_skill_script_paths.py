"""Each `${SKILL_MOUNT}<skill>/scripts/<file>` command must resolve to
`skills/<skill>/scripts/<file>` in a declared skill. The mount includes
the parent directory and the active provider prefix.
"""

from __future__ import annotations

import json
import re
import shlex
from collections.abc import Iterator
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
MOUNT = re.compile(r"\$\{SKILL_MOUNT\}([^\s`'\")/]+)(/[^\s`'\")]*)?")
COMMAND = re.compile(
    r"^(?P<skill>[a-z0-9-]+)/(?P<kind>scripts|references)/(?P<file>[A-Za-z0-9._-]+)$"
)
INTERPRETERS = frozenset({"python", "python3", "bash", "sh", "node"})
SCRIPT_SUFFIXES = (".py", ".sh", ".mjs", ".js")
FENCE = re.compile(r"^\s*```")
INLINE = re.compile(r"`([^`\n]+)`")
DECLARED = re.compile(r"^\$\{SKILL_MOUNT\}[a-z0-9-]+/scripts/[A-Za-z0-9._-]+$")


def _authored_scope() -> list[Path]:
    files: list[Path] = []
    manifest = json.loads((REPO_ROOT / ".tessl-plugin" / "plugin.json").read_text())
    for skill in manifest["skills"]:
        root = REPO_ROOT / skill
        if not (root / "scripts").is_dir():
            continue
        files.append(root / "SKILL.md")
        files.extend(sorted((root / "references").glob("*.md")))
    return [f for f in files if f.exists()]


def _mount_paths() -> list[tuple[Path, str]]:
    found = []
    for path in _authored_scope():
        for match in MOUNT.finditer(path.read_text(encoding="utf-8")):
            found.append((path, match.group(1) + (match.group(2) or "")))
    return found


def test_every_mount_path_names_a_shipped_skill_script_or_explicit_reference():
    manifest = json.loads((REPO_ROOT / ".tessl-plugin" / "plugin.json").read_text(encoding="utf-8"))
    shipped = {Path(s).name for s in manifest["skills"]}
    paths = _mount_paths()
    assert len(paths) >= 10
    for source, tail in paths:
        command = COMMAND.match(tail)
        assert command, (
            f"{source.relative_to(REPO_ROOT)}: {tail} is not a declared native script or reference"
        )
        assert command["skill"] in shipped, (
            f"{source.relative_to(REPO_ROOT)}: {command['skill']} is not shipped"
        )
        target = REPO_ROOT / "skills" / command["skill"] / command["kind"] / command["file"]
        if command["kind"] == "references":
            assert target.suffix == ".md"
            assert target.relative_to(REPO_ROOT).as_posix() in source.read_text(encoding="utf-8")
        assert target.is_file(), f"{source.relative_to(REPO_ROOT)}: {tail} has no co-shipped file"


def _tokens(line: str) -> list[str]:
    """Shell words of `line`, quotes removed; an unbalanced quote (prose
    or a heredoc body) falls back to whitespace words with quotes stripped."""
    try:
        return shlex.split(line, comments=True)
    except ValueError:
        return [word.strip("'\"") for word in line.split()]


def _invoked(line: str) -> Iterator[str]:
    """Every script `line` runs: the first operand after an interpreter,
    options and all, and any word that is itself a script path."""
    words = _tokens(line)
    for index, word in enumerate(words):
        if Path(word).name in INTERPRETERS:
            operands = [w for w in words[index + 1 :] if not w.startswith("-")]
            if operands:
                yield operands[0]
        elif word.endswith(SCRIPT_SUFFIXES) and "/" in word:
            yield word


def _command_lines(text: str) -> Iterator[str]:
    """Lines inside fenced code blocks, and inline code spans that call an
    interpreter."""
    fenced = False
    for line in text.splitlines():
        if FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            yield line
            continue
        for span in INLINE.findall(line):
            if any(Path(w).name in INTERPRETERS for w in _tokens(span)):
                yield span


def _invocations() -> list[tuple[Path, str]]:
    found = []
    for path in _authored_scope():
        for line in _command_lines(path.read_text(encoding="utf-8")):
            found.extend((path, script) for script in _invoked(line))
    return found


def test_every_script_invocation_uses_the_declared_mount_root():
    """NanoClaw mounts no other root: a `.tessl/plugins/...`, a repo-relative
    `skills/...`, an abbreviated `.../`, or a `$HOME` path all fail here."""
    invocations = _invocations()
    assert len(invocations) >= 10
    for source, script in invocations:
        assert DECLARED.match(script), (
            f"{source.relative_to(REPO_ROOT)}: `{script}` is not "
            "${SKILL_MOUNT}<skill>/scripts/<file>"
        )
