#!/usr/bin/env python3
"""Cadence precheck co-located with the check-cfps discovery backend.

The existing nightly-cfp-sync entry point delegates here during cutover.
This script has no cadence registration of its own.

Due wakes include the run start and check-cfps read-only discovery result.
The agent retains verification and all success-state writes.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from discovery_handoff import MAX_OUTPUT_BYTES, describe_child_failure, read_child_json

# 60h, not the 72h "every third day" multiple of the 24h daily cron interval:
# the cursor stamps at run completion, so a cap at an exact multiple leaves the
# 3-day fire ~71.8h old and slips the run to every fourth day. 60h stays above
# the 48h two-day fire (so the run isn't every other day) and clears the 72h
# near-miss — a half-period of slack that also absorbs the local-TZ cron's DST
# drift. jbaruch/nanoclaw#803, jbaruch/nanoclaw-admin#353.
CADENCE = timedelta(hours=60)
DEFAULT_CURSOR_PATH = "/workspace/group/state/nightly-cfp-sync-cursor.json"
SUPPORTED_SCHEMA_VERSION = 1


def _parse_iso(value: str) -> datetime | None:
    try:
        normalised = value[:-1] + "+00:00" if value.endswith("Z") else value
        return datetime.fromisoformat(normalised)
    except (TypeError, ValueError):
        return None


def _read_cursor(path: Path) -> tuple[str | None, str | None]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None, None
    except OSError as exc:
        return None, f"cursor read failed: {exc}"
    except UnicodeDecodeError as exc:
        return None, f"cursor not valid UTF-8: {exc}"
    if not text.strip():
        return None, None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, f"cursor JSON malformed: {exc}"
    if not isinstance(data, dict):
        return None, f"cursor root is {type(data).__name__}; expected object"
    schema = data.get("schema_version")
    if schema != SUPPORTED_SCHEMA_VERSION:
        return None, f"cursor schema_version={schema!r}; expected {SUPPORTED_SCHEMA_VERSION}"
    last_run = data.get("last_run")
    if not isinstance(last_run, str):
        return None, f"cursor last_run is {type(last_run).__name__}; expected string"
    return last_run, None


def decide(now_utc: datetime, cursor_path: Path) -> dict:
    last_run_iso, err = _read_cursor(cursor_path)

    if err is not None:
        return {
            "wake_agent": True,
            "data": {"reason": "cursor_error", "error": err, "cursor_path": str(cursor_path)},
        }

    if last_run_iso is None:
        return {
            "wake_agent": True,
            "data": {"reason": "no_cursor", "cursor_path": str(cursor_path)},
        }

    last_run = _parse_iso(last_run_iso)
    if last_run is None:
        return {
            "wake_agent": True,
            "data": {
                "reason": "cursor_unparseable",
                "last_run_raw": last_run_iso,
                "cursor_path": str(cursor_path),
            },
        }

    if last_run.tzinfo is None:
        return {
            "wake_agent": True,
            "data": {
                "reason": "cursor_naive_datetime",
                "last_run_raw": last_run_iso,
                "cursor_path": str(cursor_path),
            },
        }

    age = now_utc - last_run
    age_hours = age.total_seconds() / 3600.0

    if age < timedelta(0):
        return {
            "wake_agent": True,
            "data": {
                "reason": "cursor_future",
                "last_run": last_run_iso,
                "age_hours": round(age_hours, 2),
            },
        }

    if age >= CADENCE:
        return {
            "wake_agent": True,
            "data": {
                "reason": "cadence_elapsed",
                "last_run": last_run_iso,
                "age_hours": round(age_hours, 2),
                "cadence_hours": CADENCE.total_seconds() / 3600.0,
            },
        }

    return {
        "wake_agent": False,
        "data": {
            "reason": "within_cadence",
            "last_run": last_run_iso,
            "age_hours": round(age_hours, 2),
            "cadence_hours": CADENCE.total_seconds() / 3600.0,
        },
    }


def compose(now_utc: datetime, cursor_path: Path, *, manual: bool = False) -> dict:
    payload = (
        {"wake_agent": True, "data": {"reason": "manual"}}
        if manual
        else decide(now_utc, cursor_path)
    )
    if not payload["wake_agent"]:
        return payload

    data = payload["data"]
    data["run_start"] = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    data["discovery"] = discover()
    return payload


def discover() -> dict:
    stage = "Sessionize discovery"
    try:
        speaker = _run("discover-open-cfps.py")
        if not isinstance(speaker.get("candidates"), list):
            raise ValueError("missing candidates")

        stage = "source feed fetch"
        fetch = _run("check-cfps-fetch.py")
        if fetch.get("feed_failure") is True:
            return {
                "status": "failed",
                "error": "All CFP feeds failed. Check feed availability and format.",
            }
        if fetch.get("feed_failure") is not False or not isinstance(fetch.get("cfps"), list):
            raise ValueError("invalid fetch report")
    except (OSError, subprocess.SubprocessError, ValueError, OverflowError, RecursionError) as exc:
        return {"status": "failed", "error": f"{stage} {describe_child_failure(exc)}"}

    return {"status": "ready", "candidates": speaker["candidates"], "fetch": fetch}


def _run(script: str) -> dict:
    # Both sequential stages must fit inside the existing scheduler budget.
    output = read_child_json(
        [sys.executable, str(Path(__file__).with_name(script)), "--defer-state-filter"],
        timeout=40,
    )
    if not isinstance(output, dict):
        raise ValueError("expected a JSON object")
    return output


def serialize_wake(payload: dict) -> str:
    def line(value: dict) -> str:
        return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":")) + "\n"

    try:
        output = line(payload)
    except (ValueError, RecursionError):
        error = "Discovery handoff is not valid JSON"
    else:
        if len(output) <= MAX_OUTPUT_BYTES:
            return output
        error = f"Discovery handoff exceeds the runner's {MAX_OUTPUT_BYTES}-character stdout limit"

    data = payload["data"]
    return line(
        {
            "wake_agent": True,
            "data": {
                "reason": data["reason"],
                "run_start": data.get("run_start"),
                "discovery": {
                    "status": "failed",
                    "error": error,
                },
            },
        }
    )


def main(argv: list[str] | None = None, *, now: datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manual", action="store_true", help="Explicit on-demand refresh")
    args = parser.parse_args(argv)
    cursor_path = Path(os.environ.get("NIGHTLY_CFP_SYNC_CURSOR", DEFAULT_CURSOR_PATH))
    try:
        now_utc = now if now is not None else datetime.now(UTC)
        payload = compose(now_utc, cursor_path, manual=args.manual)
    # outer-boundary-process-contract: nonzero exit or invalid stdout hides
    # the scheduler wake. Emit valid fail-open JSON without raw error text.
    except Exception as exc:
        payload = {
            "wake_agent": True,
            "data": {
                "reason": "precheck_error",
                "error": f"{type(exc).__name__}. Check the cadence precheck installation.",
                "cursor_path": str(cursor_path),
            },
        }
    sys.stdout.write(serialize_wake(payload))
    return 0


if __name__ == "__main__":
    sys.exit(main())
