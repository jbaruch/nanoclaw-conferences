#!/usr/bin/env python3
"""Keep the existing owner cadence entry point during the staged cutover."""

import json
import os
import sys
from datetime import timedelta
from pathlib import Path

# The cadence registry scans this entry point without following delegation.
# Keep this literal in sync with the guard in check-cfps/scripts.
CADENCE = timedelta(hours=60)


def main() -> int:
    skill = Path(__file__).absolute().parents[1]
    root = Path("/home/node/.claude/skills/tessl__check-cfps")
    if skill.name == "nightly-cfp-sync":
        root = skill.resolve().parent / "check-cfps"
    entry = root / "scripts" / Path(__file__).name
    try:
        entry.stat()
        os.execv(sys.executable, [sys.executable, str(entry), *sys.argv[1:]])
    except OSError as exc:
        error = (
            f"Cannot start check-cfps precheck (errno {exc.errno}). Check the skill installation."
        )
        payload = {"wake_agent": True, "data": {"reason": "precheck_error", "error": error}}
        print(json.dumps(payload))
        return 0


if __name__ == "__main__":
    sys.exit(main())
