#!/usr/bin/env python3
"""Read-only scheduled discovery entry point (check-cfps Steps 2–3).

Fetch once without reading CFP state or the travel schedule. The caller applies
local filters and feed deduplication only after submission reconciliation.
This entry point does not touch checkpoints, verification evidence, or the
cadence cursor. Stdout is one {wake_agent, data} envelope. Failures wake the
caller for reporting, not for a retry or a success stamp. Never forward raw
provider stderr.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from discovery_handoff import read_child_json


def _run(script: str) -> dict:
    output = read_child_json(
        [sys.executable, str(Path(__file__).with_name(script)), "--defer-state-filter"],
        timeout=40,
    )
    if not isinstance(output, dict):
        raise ValueError("expected a JSON object")
    return output


def discover() -> dict:
    stage = "Sessionize discovery"
    try:
        speaker = _run("discover-open-cfps.py")
        if not isinstance(speaker.get("candidates"), list):
            raise ValueError("missing candidates")

        stage = "source feed fetch"
        fetch = _run("check-cfps-fetch.py")
        if fetch.get("feed_failure") is True:
            return {"status": "failed", "error": "All CFP feeds failed"}
        if fetch.get("feed_failure") is not False or not isinstance(fetch.get("cfps"), list):
            raise ValueError("invalid fetch report")
    except OverflowError:
        return {"status": "failed", "error": f"{stage} output exceeds the handoff limit"}
    except (OSError, subprocess.SubprocessError, ValueError, RecursionError) as exc:
        return {"status": "failed", "error": f"{stage} failed: {type(exc).__name__}"}

    return {"status": "ready", "candidates": speaker["candidates"], "fetch": fetch}


if __name__ == "__main__":
    print(json.dumps({"wake_agent": True, "data": discover()}, separators=(",", ":")))
