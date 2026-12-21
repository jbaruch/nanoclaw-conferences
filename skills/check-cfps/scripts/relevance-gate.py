#!/usr/bin/env python3
"""Jev relevance gate for check-cfps Tier 3 (conferences #91).

Input: stdin array of candidates with a nonempty slug. Extra fields are ignored.
Reads the speaker profile and relevance criteria from the supplied local files.
Fetches bounded public meta descriptions and visible page topics; existing descriptions
and tags are also evidence. One Noul and one Choice share each Jev request.
The installed Jev client makes one request per candidate. The fit and audience
probabilities determine the route.

Output: parallel JSON array of {slug, verdict: open|dismiss|model|preserve,
reason, fit?, kind?, probabilities?, evidence?, metadata_warning}.
Successful scores may be reused from the skill-owned relevance cache.
Callers persist only the existing status/bot_notes in CFP state.
User-actioned and geo-dismissed rows are preserved without any network call.
Tiers 1 and 2 must run before this helper; pass only Tier 3 rows.

Exit 0: every row has an outcome (service/metadata failures route to model).
Exit 1: local profile/criteria unusable; run the whole cohort through Sonnet.
Exit 2: bad stdin/arguments; fix the input and rerun.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import sqlite3
import stat
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import website_meta
from relevance_questions import QUESTIONS

# Renew monthly from /v1/models; rerun the labelled calibration before changing.
MODEL = "jev-1.14.0"
HIGH_FIT = 0.85
LOW_FIT = 0.35
KIND_PROBABILITY = 0.80
REQUEST_SECONDS = 30
WORKERS = 4
CACHE_PATH = Path("/workspace/group/state/cfp-relevance.sqlite3")
CACHE_VERSION = 1
CACHE_SECONDS = 7 * 24 * 60 * 60
FIELDS = (
    "name",
    "description",
    "tags",
    "city",
    "country",
    "is_online",
    "website",
    "source",
    "organizer",
    "is_user_group",
)
STRING_FIELDS = (
    "name",
    "description",
    "city",
    "country",
    "source",
    "website",
    "cfp_url",
    "bot_notes",
)


class JevUnavailable(Exception):
    """A safe diagnostic without provider response text or credentials."""


def load_jev(pinned: Path | None = None):
    """Use a trusted launcher pin, or search HOME outside the worker checkout."""
    if pinned is None and (launcher_pin := os.environ.get("JEV_CLIENT_PATH")):
        pinned = Path(launcher_pin)
    if pinned is None:
        home = Path.home()
        candidates = [
            home / renderer / "skills/acr__jbaruch__coding-policy__jev/jev-client.py"
            for renderer in (".claude", ".codex", ".cursor", ".agents")
        ]
    else:
        candidates = [pinned]
    for path in candidates:
        if not path.is_absolute():
            raise JevUnavailable("the pinned Jev client path must be absolute")
        if not path.exists() and not path.is_symlink():
            continue
        if not path.is_file() or any(part.is_symlink() for part in (path, *path.parents)):
            raise JevUnavailable("the installed Jev client must be a regular, nonsymlink file")
        spec = importlib.util.spec_from_file_location("cfp_jev_client", path)
        if spec is None or spec.loader is None:
            raise JevUnavailable("cannot load the installed Jev client")
        client = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(client)
        except (OSError, ImportError, SyntaxError, ValueError):
            raise JevUnavailable("cannot import the installed Jev client") from None
        return client
    raise JevUnavailable("the installed coding-policy Jev client is missing")


def ask_jev(state: dict, *, client_path: Path | None, transport) -> dict:
    """Send the approved v1 request through the installed client."""
    key = os.environ.get("TYPESAFE_API_KEY", "")
    if any(char.isspace() for char in key):
        raise JevUnavailable("set TYPESAFE_API_KEY in the process environment")
    request = {"state": state, "model": MODEL, "questions": QUESTIONS}
    if key and key in json.dumps(request, ensure_ascii=False, allow_nan=False):
        raise JevUnavailable("remove the API credential from the classifier state")
    client = load_jev(client_path)
    if not key:
        endpoint = urllib.request.Request(client.ENDPOINT)
        if not urllib.request.getproxies().get(endpoint.type) or urllib.request.proxy_bypass(
            endpoint.host
        ):
            raise JevUnavailable("set TYPESAFE_API_KEY or configure OneCLI for the TypeSafe host")
    try:
        return client.ask(
            state, QUESTIONS, model=MODEL, timeout=REQUEST_SECONDS, transport=transport
        )
    except client.JevUnavailable as exc:
        raise JevUnavailable(str(exc)) from None


def probability(value) -> bool:
    return type(value) in (float, int) and math.isfinite(value) and 0 <= value <= 1


def check_distribution(values) -> None:
    if (
        not isinstance(values, dict)
        or set(values) != set(QUESTIONS["kind"]["criteria"])
        or not all(probability(value) for value in values.values())
        or not math.isclose(sum(values.values()), 1.0, abs_tol=0.025)
    ):
        raise JevUnavailable("TypeSafe returned an invalid audience distribution")


def metadata(url: str) -> dict:
    if not url:
        return {"description": "", "warning": "no website supplied"}
    try:
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--fetch-meta", url],
            capture_output=True,
            text=True,
            timeout=website_meta.FETCH_SECONDS,
            check=True,
        )
        return json.loads(result.stdout)
    except (subprocess.SubprocessError, OSError, ValueError):
        return {"description": "", "warning": "website metadata unavailable"}


def route(fit: float, probabilities: dict) -> str:
    check_distribution(probabilities)
    if not probability(fit):
        raise JevUnavailable("TypeSafe returned an invalid fit probability")
    highest = max(probabilities.values())
    winners = [key for key, value in probabilities.items() if value == highest]
    if len(winners) != 1 or winners[0] == "unknown":
        return "model"
    irrelevant = probabilities["off_topic"] + probabilities["not_dev"]
    relevant = probabilities["core"] + probabilities["adjacent"]
    if fit <= LOW_FIT or irrelevant >= KIND_PROBABILITY:
        return "dismiss"
    if fit >= HIGH_FIT and relevant >= KIND_PROBABILITY:
        return "open"
    return "model"


def cache_key(candidate: dict, evidence: dict, warning: str, profile: str, criteria: str) -> str:
    inputs = {
        "evidence": evidence,
        "metadata_warning": warning,
        "cfp_url": candidate.get("cfp_url"),
        "conf_date": candidate.get("conf_date"),
        "deadline": candidate.get("deadline"),
        "profile": profile,
        "criteria": criteria,
        "questions": json.dumps(QUESTIONS),
        "model": MODEL,
        "thresholds": [HIGH_FIT, LOW_FIT, KIND_PROBABILITY],
    }
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def open_cache(path: Path) -> sqlite3.Connection:
    # Only prepare_cache creates the file, with private permissions.
    return sqlite3.connect(path.absolute().as_uri() + "?mode=rw", uri=True)


def prepare_cache(path: Path) -> Path | None:
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or (info.st_uid, info.st_gid) != (os.geteuid(), os.getegid())
            ):
                raise PermissionError("cache must belong to the running agent")
            if stat.S_IMODE(info.st_mode) != 0o600:
                os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
        with closing(open_cache(path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS scores ("
                "slug TEXT PRIMARY KEY, schema_version INTEGER NOT NULL, "
                "cache_key TEXT NOT NULL, expires_at REAL NOT NULL, result TEXT NOT NULL)"
            )
            db.execute("DELETE FROM scores WHERE expires_at <= ?", (time.time(),))
        final = path.lstat()
        if (
            not os.path.samestat(info, final)
            or (final.st_uid, final.st_gid) != (os.geteuid(), os.getegid())
            or stat.S_IMODE(final.st_mode) != 0o600
        ):
            raise PermissionError("cache ownership or permissions changed")
    except (OSError, sqlite3.Error):
        print("relevance-gate: cache unavailable; check the cache path", file=sys.stderr)
        return None
    return path


def read_cached(path: Path, slug: str, key: str) -> dict | None:
    try:
        with closing(open_cache(path)) as db:
            row = db.execute(
                "SELECT result FROM scores WHERE slug = ? AND cache_key = ? "
                "AND schema_version = ? AND expires_at > ?",
                (slug, key, CACHE_VERSION, time.time()),
            ).fetchone()
        if row is not None:
            return json.loads(row[0])
    except (sqlite3.Error, ValueError):
        print("relevance-gate: cache read failed; refreshing this score", file=sys.stderr)
    return None


def store_cached(path: Path, slug: str, key: str, result: dict) -> None:
    try:
        with closing(open_cache(path)) as db, db:
            db.execute(
                "INSERT INTO scores (slug, schema_version, cache_key, expires_at, result) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(slug) DO UPDATE SET "
                "schema_version = excluded.schema_version, cache_key = excluded.cache_key, "
                "expires_at = excluded.expires_at, result = excluded.result "
                "WHERE scores.schema_version <= excluded.schema_version",
                (slug, CACHE_VERSION, key, time.time() + CACHE_SECONDS, json.dumps(result)),
            )
    except sqlite3.Error:
        print("relevance-gate: cache write failed; check the cache path", file=sys.stderr)


def score(
    candidate: dict,
    profile: str,
    criteria: str,
    *,
    client_path: Path | None = None,
    transport=None,
    fetch=None,
    cache: Path | None = None,
) -> dict:
    slug = candidate["slug"]
    notes = candidate.get("bot_notes") or ""
    if candidate.get("user_actioned") is True or (
        candidate.get("status") == "dismissed" and "Geo:" in notes
    ):
        return {
            "slug": slug,
            "verdict": "preserve",
            "reason": "prior action",
            "metadata_warning": "",
        }
    evidence = {key: candidate[key] for key in FIELDS if key in candidate}
    cfp_url = candidate.get("cfp_url")
    preview_url = candidate.get("website") or cfp_url or ""
    meta = (fetch or metadata)(preview_url)
    evidence["website_description"] = meta["description"]
    if preview_url and meta["warning"] and not meta["description"]:
        cache = None
    if cache is not None:
        key = cache_key(candidate, evidence, meta["warning"], profile, criteria)
        if (cached := read_cached(cache, slug, key)) is not None:
            return cached
    else:
        key = ""
    state = {"candidate": evidence, "speaker_profile": profile, "relevance_criteria": criteria}
    try:
        answers = ask_jev(state, client_path=client_path, transport=transport)
        fit = answers["fit"]
        probabilities = answers["kind"]["probabilities"]
        verdict = route(fit, probabilities)
    except (JevUnavailable, KeyError, ValueError, TypeError, RecursionError) as exc:
        return {
            "slug": slug,
            "verdict": "model",
            "reason": f"Jev unavailable: {exc}"
            if isinstance(exc, JevUnavailable)
            else "Jev unavailable: TypeSafe returned an incomplete answer",
            "evidence": evidence,
            "metadata_warning": meta["warning"],
        }
    kind = max(probabilities, key=lambda label: probabilities[label])
    kind_probability = probabilities[kind]
    review_reason = ""
    if verdict == "dismiss":
        if not meta["description"].strip():
            review_reason = "Sonnet review: website evidence unavailable. "
        elif cfp_url and cfp_url != preview_url:
            review_reason = "Sonnet review: CFP page was not fetched. "
        if review_reason:
            verdict = "model"
    prefix = "Dismissed: " if verdict == "dismiss" else ""
    result = {
        "slug": slug,
        "verdict": verdict,
        "fit": fit,
        "kind": kind,
        "probabilities": probabilities,
        "kind_probability": kind_probability,
        "metadata_warning": meta["warning"],
        "evidence": evidence,
        "reason": (
            f"{review_reason}{prefix}Jev relevance v1: fit={fit:.3f}, "
            f"kind={kind}, probability={kind_probability:.3f}"
        ),
    }
    if cache is not None:
        store_cached(cache, slug, key, result)
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default="/workspace/trusted/user_professional.md")
    parser.add_argument("--criteria", default="/workspace/group/RELEVANCE-CRITERIA.md")
    parser.add_argument(
        "--jev-client", type=Path, help="trusted launcher pin to the installed Jev client"
    )
    parser.add_argument("--cache", type=Path, default=CACHE_PATH)
    parser.add_argument("--fetch-meta", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.fetch_meta is not None:
        print(json.dumps(website_meta.fetch_description(args.fetch_meta)))
        return 0
    try:
        profile = Path(args.profile).read_text(encoding="utf-8")
        criteria = Path(args.criteria).read_text(encoding="utf-8")
        if not profile.strip() or not criteria.strip():
            raise ValueError("empty profile or criteria")
    except (OSError, UnicodeError, ValueError):
        print(
            "relevance-gate: restore the local speaker profile and relevance criteria; "
            "use Sonnet for this cohort",
            file=sys.stderr,
        )
        return 1
    try:
        candidates = json.load(sys.stdin)
        json.dumps(candidates, allow_nan=False)
        if not isinstance(candidates, list) or any(
            not isinstance(row, dict)
            or not isinstance(row.get("slug"), str)
            or not row["slug"]
            or any(
                row.get(key) is not None and not isinstance(row[key], str) for key in STRING_FIELDS
            )
            for row in candidates
        ):
            raise ValueError("expected an array of objects with nonempty slugs")
    except (ValueError, RecursionError):
        print("relevance-gate: supply a JSON array of objects with nonempty slugs", file=sys.stderr)
        return 2
    cache = prepare_cache(args.cache) if candidates else None
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(
            pool.map(
                lambda row: score(row, profile, criteria, client_path=args.jev_client, cache=cache),
                candidates,
            )
        )
    print(json.dumps(results, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
