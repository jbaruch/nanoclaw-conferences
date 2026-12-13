#!/usr/bin/env python3
"""Record and report the seven-day Jev low-fit shadow.

record takes stdin JSON with gate `scores` and a `sonnet` decision map keyed
by slug (open, dismiss, uncertain). Missing decisions are counted separately.
report reads saved batches and prints aggregate JSON. Neither touches CFP state.
Exit 1 signals a storage failure; exit 2 signals invalid input or stored data.
"""

import argparse
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

from state_lock import locked

DIRECTORY = Path("/workspace/group/state/cfp-relevance-shadow-v1")
DURATION = timedelta(days=7)
OUTCOMES = {"open", "dismiss", "uncertain"}
EVENT = "jev_cfp_low_fit_shadow"
BATCH_ID = re.compile(r"[0-9a-f]{32}")


def write_json(directory: Path, payload, name: str) -> None:
    stream = NamedTemporaryFile(
        dir=directory, prefix=".pending-", mode="w", encoding="utf-8", delete=False
    )
    pending = Path(stream.name)
    try:
        with stream:
            json.dump(payload, stream, allow_nan=False)
            stream.write("\n")
        os.replace(pending, directory / name)
    finally:
        pending.unlink(missing_ok=True)


def active(directory: Path, now: datetime) -> bool:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "start.json"
    with locked(path):
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            value = now.isoformat()
        if isinstance(value, str):
            timestamp = value
        elif (
            isinstance(value, dict)
            and type(value.get("schema_version")) is int
            and value["schema_version"] == 1
            and isinstance(value.get("started_at"), str)
        ):
            timestamp = value["started_at"]
        else:
            raise ValueError("invalid shadow start")
        started = datetime.fromisoformat(timestamp)
        if started.tzinfo is None or started > now:
            raise ValueError("invalid shadow start")
        if isinstance(value, str):
            write_json(directory, {"schema_version": 1, "started_at": timestamp}, path.name)
        return now < started + DURATION


def record(directory: Path, payload) -> int:
    if not isinstance(payload, dict):
        raise ValueError("expected an object")
    scores, decisions = payload.get("scores"), payload.get("sonnet")
    if not isinstance(scores, list) or not isinstance(decisions, dict):
        raise ValueError("expected scores and sonnet decisions")
    rows = []
    seen = set()
    batch = None
    for score in scores:
        if not isinstance(score, dict):
            raise ValueError("invalid score row")
        if "shadow" not in score:
            continue
        slug, shadow = score.get("slug"), score["shadow"]
        if (
            not isinstance(slug, str)
            or not slug
            or slug in seen
            or score.get("verdict") != "model"
            or not isinstance(shadow, dict)
            or shadow.get("jev") != "dismiss"
            or shadow.get("event") != EVENT
            or not isinstance(shadow.get("model"), str)
        ):
            raise ValueError("invalid or duplicate shadow score")
        batch_id = shadow.get("batch")
        if (
            not isinstance(batch_id, str)
            or not BATCH_ID.fullmatch(batch_id)
            or (batch is not None and batch != batch_id)
        ):
            raise ValueError("expected a single valid shadow batch ID")
        batch = batch_id
        seen.add(slug)
        sonnet = decisions.get(slug, "missing")
        if slug in decisions and (not isinstance(sonnet, str) or sonnet not in OUTCOMES):
            raise ValueError("invalid Sonnet decision")
        rows.append(
            {
                "event": EVENT,
                "schema_version": 1,
                "slug": slug,
                "model": shadow["model"],
                "jev": "dismiss",
                "sonnet": sonnet,
            }
        )
    if decisions.keys() - seen:
        raise ValueError("Sonnet decision without a shadow score")
    if batch is not None:
        directory.mkdir(parents=True, exist_ok=True)
        write_json(directory, rows, f"batch-{batch}.json")
    return len(rows)


def report(directory: Path) -> dict:
    counts: Counter[str] = Counter(dict.fromkeys(sorted(OUTCOMES | {"missing"}), 0))
    try:
        batches = list(directory.iterdir())
    except FileNotFoundError:
        batches = []
    for path in batches:
        if not (path.name.startswith("batch-") and path.suffix == ".json"):
            continue
        rows = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(rows, list):
            raise ValueError("invalid stored batch")
        for row in rows:
            if (
                not isinstance(row, dict)
                or row.get("event") != EVENT
                or row.get("schema_version") != 1
                or row.get("jev") != "dismiss"
                or not isinstance(row.get("sonnet"), str)
                or row["sonnet"] not in OUTCOMES | {"missing"}
            ):
                raise ValueError("invalid stored decision")
            counts[row["sonnet"]] += 1
    return {
        "sonnet_dispositions": counts,
        "calibration": "confounded",
        "calibration_reason": (
            "Different instructions and evidence. "
            "Interactive Sonnet can research additional evidence."
        ),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("record", "report"))
    parser.add_argument("--directory", type=Path, default=DIRECTORY)
    args = parser.parse_args(argv)
    try:
        if args.command == "record":
            result = {"recorded": record(args.directory, json.load(sys.stdin))}
        else:
            result = report(args.directory)
    except OSError:
        print("relevance shadow: check the shadow directory and permissions", file=sys.stderr)
        return 1
    except (ValueError, RecursionError) as exc:
        # Decoder errors can include untrusted input, so use a fixed diagnostic.
        print(
            f"relevance shadow: invalid {args.command} data ({type(exc).__name__})", file=sys.stderr
        )
        return 2
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
