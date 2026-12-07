#!/usr/bin/env python3
"""Filter a supplied Socials schema-1 snapshot into advisory X pointers.

Reads JSON from stdin and writes a report to stdout. An invalid snapshot
exits 1. Optionally report editions without an exact match in the caller's
independent official evidence. No network or state access or candidate generation.
"""

import argparse
import json
import re
import sys
from datetime import UTC, datetime, timedelta

FIELDS = {"id", "author_id", "author", "event_url", "first_seen_for"}
NATIVE_ID = re.compile(r"[1-9][0-9]{0,24}")
HANDLE = re.compile(r"[A-Za-z0-9_]{1,15}")
OCCURRENCE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z")
EVENT_URL = re.compile(r"https://sessionize\.com/[a-z0-9-]+-20[0-9]{2}/?")
RETENTION = timedelta(days=4)


def first_seen(row: object) -> datetime | None:
    if (
        not isinstance(row, dict)
        or row.keys() != FIELDS
        or not all(isinstance(value, str) for value in row.values())
    ):
        return None

    author_id, author = row["author_id"], row["author"]
    if (
        not NATIVE_ID.fullmatch(row["id"])
        or not NATIVE_ID.fullmatch(author_id)
        or (author != author_id and not HANDLE.fullmatch(author))
        or not EVENT_URL.fullmatch(row["event_url"])
        or not OCCURRENCE.fullmatch(row["first_seen_for"])
    ):
        return None

    try:
        return datetime.fromisoformat(row["first_seen_for"])
    except ValueError:
        return None


def prepare(snapshot: object, *, now: datetime) -> dict:
    if (
        not isinstance(snapshot, dict)
        or snapshot.keys() != {"schema_version", "entries"}
        or type(snapshot["schema_version"]) is not int
        or snapshot["schema_version"] != 1
        or not isinstance(snapshot["entries"], list)
    ):
        raise ValueError("Expected a Socials schema-1 pointer snapshot on stdin")

    by_id: dict[str, dict] = {}
    conflicts: set[str] = set()
    invalid_rows = out_of_window_rows = 0
    cutoff = now - RETENTION
    for row in snapshot["entries"]:
        first = first_seen(row)
        if first is None:
            invalid_rows += 1
            continue
        if not cutoff <= first <= now:
            out_of_window_rows += 1
            continue

        pointer = row | {"event_url": row["event_url"].rstrip("/")}
        post_id = pointer["id"]
        if post_id in conflicts:
            continue
        if post_id not in by_id:
            by_id[post_id] = pointer
        elif by_id[post_id] != pointer:
            del by_id[post_id]
            conflicts.add(post_id)

    return {
        "pointers": list(by_id.values()),
        "invalid_rows": invalid_rows,
        "out_of_window_rows": out_of_window_rows,
        "conflicting_ids": sorted(conflicts),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument(
        "--now",
        help="Use a fixed UTC instant (YYYY-MM-DDTHH:MM:SSZ) instead of the current UTC time.",
    )
    parser.add_argument(
        "--official-urls", nargs="*", help="Independently confirmed open CFP URLs from this run."
    )
    args = parser.parse_args()
    if args.now is None:
        now = datetime.now(UTC)
    else:
        try:
            now = datetime.strptime(args.now, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        except ValueError:
            parser.error("--now must be a UTC instant of the form YYYY-MM-DDTHH:MM:SSZ")

    try:
        snapshot = json.load(sys.stdin)
    except (ValueError, RecursionError):
        snapshot = None
    try:
        report = prepare(snapshot, now=now)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1

    if args.official_urls is not None:
        official = {url.rstrip("/") for url in args.official_urls if EVENT_URL.fullmatch(url)}
        report["uncorroborated"] = sorted(
            {pointer["event_url"] for pointer in report["pointers"]} - official
        )

    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
