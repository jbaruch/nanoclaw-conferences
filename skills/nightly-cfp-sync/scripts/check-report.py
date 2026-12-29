#!/usr/bin/env python3
"""Read the inner JSON on stdin. Emit a verdict and just the pending notices.

Exit 0 for ready, skipped or a feed abort (failed). Invalid input exits 1
with a diagnostic. This check never touches the success cursor.
"""

import json
import sys


def check(report: object) -> dict:
    if not isinstance(report, dict):
        raise ValueError("expected a report object")
    if type(report.get("feed_failure", False)) is not bool:
        raise ValueError("invalid feed_failure")
    if report.get("feed_failure") is True:
        return {"verdict": "failed", "reason": "CFP feeds unavailable"}
    count = report.get("existing_verify_failed")
    verification = report.get("verification")
    if type(count) is not int or count < 0:
        raise ValueError("invalid existing_verify_failed")
    if verification not in ("live", "none-required", "skipped"):
        raise ValueError("unknown verification")
    notices = {}
    sources = report.get("sources")
    if not isinstance(sources, dict) or set(sources) != {
        "developers.events",
        "javaconferences.org",
    }:
        raise ValueError("expected both feeds from check-cfps-fetch.py")
    warnings = []
    failures = 0
    for name, health in sources.items():
        status = health.get("status") if isinstance(health, dict) else None
        if status in ("ok", "empty", "filtered"):
            continue
        if status in ("unreachable", "malformed_feed", "all_malformed"):
            failures += 1
        elif status != "partial":
            raise ValueError("invalid source status")
        warnings.append(f"{name}: {status}")
    if failures == len(sources):
        raise ValueError("all feeds failed")
    if warnings:
        notices["source_warnings"] = warnings
    if count:
        notices["existing_verify_failed"] = count
    for field in ("research_warnings", "policy_warnings", "fetch_warnings"):
        items = report.get(field) if field == "fetch_warnings" else report.get(field, [])
        if not isinstance(items, list) or not all(
            isinstance(item, str) and item.strip() for item in items
        ):
            raise ValueError(f"invalid {field}")
        if field == "fetch_warnings":
            # Feed health is already covered by source_warnings.
            travel = [item for item in items if "travel-schedule.json" in item]
            if travel:
                notices.setdefault("policy_warnings", []).extend(travel)
        elif items:
            notices[field] = items
    groups = report.get("ambiguous_urls", {})
    if not isinstance(groups, dict) or not all(
        url
        and isinstance(slugs, list)
        and slugs
        and all(isinstance(slug, str) and slug for slug in slugs)
        for url, slugs in groups.items()
    ):
        raise ValueError("invalid ambiguous_urls")
    if groups:
        notices["ambiguous_urls"] = groups
    return {"verdict": "skipped" if verification == "skipped" else "ready", "notices": notices}


def main() -> int:
    try:
        result = check(json.load(sys.stdin))
    except ValueError as error:
        print(f"Invalid CFP report: {error}. Rerun check-cfps in scheduled mode.", file=sys.stderr)
        print(json.dumps({"verdict": "failed"}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
