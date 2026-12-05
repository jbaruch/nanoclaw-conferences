#!/usr/bin/env python3
"""Build at most one interactive Sessionize candidate before `save candidates`.

Stdin is a JSON object with `pool` (the already merged candidate array) and
`evidence` (official `name`, `deadline` as YYYY-MM-DD, `cfp_url`, and optional
`city` and `conf_date`). Step 4 confirms the edition, open status, deadline,
and official submission link and applies the existing hard filters first.
This helper does not fetch evidence or decide whether a CFP is open.

Stdout is one JSON result:
  {"result": "candidate", "candidate": {...Step 2 candidate...}}
  {"result": "duplicate", "matched_in": "pool"|"state"}
  {"result": "rejected", "reason": "..."} for a non-official-link URL shape

All state record statuses count for slug and URL dedup, including legacy URLs
under a different state key. Conference-name dedup applies to the pool.
The helper never modifies the pool or the state file. A missing state file
means first run. Malformed input or unusable state exits 1 with a diagnostic.
"""

import argparse
import json
import re
import runpy
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_STATE_PATH = Path("/workspace/group/cfp-state.json")
normalise_url = runpy.run_path(str(Path(__file__).with_name("dedup-by-url.py")))["normalise_url"]


def official_slug(url: object) -> str | None:
    """Accept only a direct HTTPS Sessionize edition link."""
    if not isinstance(url, str) or any(
        char.isspace() or ord(char) < 32 or char in "\\\x7f" for char in url
    ):
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme != "https" or parts.netloc.lower() not in {
        "sessionize.com",
        "sessionize.com:443",
    }:
        return None
    match = re.fullmatch(r"/([a-zA-Z0-9_-]+)/?", parts.path)
    return match[1] if match else None


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _same_submission(slug: str, url_key: str, row: dict) -> bool:
    existing_url = normalise_url(row.get("cfp_url"))
    # Stored verification uses the first path segment, including for legacy
    # links with a subpath. Never derive a Sessionize slug from another host.
    host, _, path = (existing_url or "").partition("/")
    return (
        _text(row.get("slug")).lower() == slug
        or existing_url == url_key
        or (host == "sessionize.com" and path.split("/")[0].lower() == slug)
    )


def prepare(evidence: dict, pool: list[dict], state: dict) -> dict:
    slug = official_slug(evidence.get("cfp_url"))
    if slug is None:
        return {"result": "rejected", "reason": "Expected a direct HTTPS Sessionize submission URL"}
    name = _text(evidence.get("name"))
    deadline = _text(evidence.get("deadline"))
    if not name:
        raise ValueError("evidence requires a name and a YYYY-MM-DD deadline")
    try:
        if date.fromisoformat(deadline).isoformat() != deadline:
            raise ValueError
    except ValueError:
        raise ValueError("evidence deadline must be a YYYY-MM-DD date") from None

    slug_key = slug.lower()
    url_key = f"sessionize.com/{slug}"
    name_key = name.lower()
    for row in pool:
        if _text(row.get("name")).lower() == name_key or _same_submission(slug_key, url_key, row):
            return {"result": "duplicate", "matched_in": "pool"}
    for key, row in state.items():
        if not key.startswith("_") and isinstance(row, dict):
            if key.lower() == slug_key or _same_submission(slug_key, url_key, row):
                return {"result": "duplicate", "matched_in": "state"}

    return {
        "result": "candidate",
        "candidate": {
            "name": name,
            "city": _text(evidence.get("city")) or None,
            "conf_date": _text(evidence.get("conf_date")) or None,
            "deadline": deadline,
            "cfp_url": f"https://{url_key}/",
            "slug": slug,
            "source": "sessionize-speaker-api",
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prepare a confirmed interactive CFP lead.")
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE_PATH)
    args = parser.parse_args(argv)
    try:
        data = json.load(sys.stdin)
        if not isinstance(data, dict) or not isinstance(data.get("evidence"), dict):
            raise ValueError("stdin must contain an evidence object")
        pool = data.get("pool")
        if not isinstance(pool, list) or not all(isinstance(row, dict) for row in pool):
            raise ValueError("stdin must contain a pool array of objects")
        try:
            state = json.loads(args.state.read_text(encoding="utf-8"))
        except FileNotFoundError:
            state = {}
        if not isinstance(state, dict):
            raise ValueError(f"{args.state}: expected a state object")
        result = prepare(data["evidence"], pool, state)
    except (OSError, ValueError, RecursionError) as exc:
        print(f"prepare-cfp-lead: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
