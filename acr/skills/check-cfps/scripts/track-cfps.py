#!/usr/bin/env python3
"""Upsert explicitly verified public CFP observations into an opt-in local ledger."""

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

FIELDS = {"event", "official_url", "status", "deadline", "timezone", "verified_on"}
SCHEMA_VERSION = 1


def observations(payload):
    """Validate the entire batch before opening a database."""
    if not isinstance(payload, list):
        raise ValueError("expected a JSON array of verified observations")
    rows = {}
    for item in payload:
        if not isinstance(item, dict) or item.keys() != FIELDS:
            raise ValueError("observation fields must be: " + ", ".join(sorted(FIELDS)))
        for field in ("event", "official_url", "verified_on"):
            if not isinstance(item[field], str) or not item[field].strip():
                raise ValueError(f"{field} must be nonempty text")
        for field in ("deadline", "timezone"):
            if item[field] is not None and (
                not isinstance(item[field], str) or not item[field].strip()
            ):
                raise ValueError(f"{field} must be nonempty text or null")
        if item["status"] not in ("open", "closed"):
            raise ValueError("status must be verified open or closed")
        for field, value in item.items():
            if value is not None:
                try:
                    value.encode("utf-8")
                except UnicodeEncodeError as exc:
                    raise ValueError(f"{field} must contain valid Unicode text") from exc
        verified = date.fromisoformat(item["verified_on"])
        if verified.isoformat() != item["verified_on"] or verified > date.today():
            raise ValueError("verified_on must be a non-future YYYY-MM-DD date")
        raw_url = item["official_url"]
        url = urlsplit(raw_url)
        if (
            any(c.isspace() or ord(c) < 32 for c in raw_url)
            or url.scheme not in ("http", "https")
            or not url.hostname
            or url.username is not None
        ):
            raise ValueError("official_url must be a public HTTP(S) URL without credentials")
        normalized_url = url._replace(netloc=url.netloc.lower(), fragment="").geturl()
        edition = " ".join(item["event"].casefold().split())
        key = json.dumps([normalized_url, edition], separators=(",", ":"))
        if key in rows:
            raise ValueError("duplicate official URL and event edition in batch")
        rows[key] = (
            key,
            item["event"],
            raw_url,
            item["status"],
            item["deadline"],
            item["timezone"],
            item["verified_on"],
            SCHEMA_VERSION,
        )
    return list(rows.values())


def track(path, rows):
    """Apply one transaction, without overwriting newer observations."""
    if path == Path(":memory:"):
        raise ValueError("--state must name an on-disk SQLite file, not :memory:")
    if not rows:
        return 0
    # Pass an absolute filesystem path so SQLite cannot interpret it as a URI.
    with closing(sqlite3.connect(path.absolute())) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            """CREATE TABLE IF NOT EXISTS public_cfp_observations_v1 (
                key TEXT PRIMARY KEY, event TEXT NOT NULL, official_url TEXT NOT NULL,
                status TEXT NOT NULL, deadline TEXT, timezone TEXT, verified_on TEXT NOT NULL,
                schema_version INTEGER NOT NULL CHECK (schema_version = 1)
            )"""
        )
        unsupported = db.execute(
            """SELECT 1 FROM public_cfp_observations_v1
            WHERE schema_version IS NOT ? OR typeof(schema_version) != 'integer' LIMIT 1""",
            (SCHEMA_VERSION,),
        ).fetchone()
        if unsupported is not None:
            raise ValueError("tracker contains an unsupported schema_version; no rows were changed")
        changes = db.executemany(
            """INSERT INTO public_cfp_observations_v1
                (key, event, official_url, status, deadline, timezone, verified_on, schema_version)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                event = excluded.event, official_url = excluded.official_url,
                status = excluded.status, deadline = excluded.deadline,
                timezone = excluded.timezone, verified_on = excluded.verified_on
            WHERE excluded.verified_on >= public_cfp_observations_v1.verified_on""",
            rows,
        )
        return changes.rowcount


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path, help="dedicated local SQLite file")
    args = parser.parse_args()
    try:
        rows = observations(json.load(sys.stdin))
    except (ValueError, OSError, RecursionError) as exc:
        print(f"CFP tracking failed: correct the JSON batch on stdin ({exc}).", file=sys.stderr)
        return 1
    try:
        written = track(args.state, rows)
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(
            f"CFP tracking failed: could not write --state {str(args.state)!r} ({exc}). "
            "Retry with a writable, dedicated v1 tracker database or a new file in an "
            "existing writable directory. If SQLite reports a lock, wait for it to clear.",
            file=sys.stderr,
        )
        return 1
    print(json.dumps({"written": written, "skipped_older": len(rows) - written}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
