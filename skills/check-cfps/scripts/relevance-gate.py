#!/usr/bin/env python3
"""Jev relevance gate for check-cfps Tier 3 (conferences #91).

Input: stdin array of candidates with a nonempty slug. Extra fields are ignored.
Reads the speaker profile and relevance criteria from the supplied local files.
Fetches bounded public meta descriptions and visible page topics; existing descriptions
and tags are also evidence. Fit Noul and audience Choice questions share one standard Jev
request per candidate.

Output: parallel JSON array of {slug, verdict: open|dismiss|model|preserve,
reason, fit?, kind?, probabilities?, evidence?,
evidence_status?, metadata_warning, shadow?}. The fit score is the Noul probability of yes.
Scores are run artifacts; callers persist only the existing status/bot_notes
in CFP state. Low-fit-only dismissals carry a shadow marker during the first
seven days and use the model route. The window is tracked separately.
User-actioned and geo-dismissed rows are preserved without any network call.
Tiers 1 and 2 must run before this helper; pass only Tier 3 rows.

Exit 0: every row has an outcome (service failures and dismissals with failed
page previews route to model).
Exit 1: local profile/criteria unusable; run the whole cohort through Sonnet.
Exit 2: bad stdin/arguments; fix the input and rerun.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import relevance_shadow
import website_meta
from relevance_evidence import CFP_FIELDS, build_evidence, check_request_size
from relevance_questions import QUESTIONS
from state_lock import LockError

# Renew monthly from /v1/models; rerun the labelled calibration before changing.
MODEL = "jev-1.14.0"
# Keep the v1 probability bands pending calibration and standing approval:
# https://github.com/jbaruch/nanoclaw-conferences/issues/91#issuecomment-6215894169
HIGH_FIT = 0.85  # Require strong positive suitability before auto-opening.
LOW_FIT = 0.35  # Send weak suitability to dismissal, subject to shadow review.
KIND_PROBABILITY = 0.80  # Require strong combined relevant or irrelevant audience mass.
REQUEST_SECONDS = 30
WORKERS = 4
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


class ClientLookupError(Exception):
    """A safe diagnostic for an unavailable standard client installation."""


def load_jev(pinned: Path | None = None):
    """Use a trusted launcher pin, or search HOME outside the worker checkout."""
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
            raise ClientLookupError("the pinned Jev client path must be absolute")
        if not path.exists() and not path.is_symlink():
            continue
        if not path.is_file() or any(part.is_symlink() for part in (path, *path.parents)):
            raise ClientLookupError("the installed Jev client must be a regular, nonsymlink file")
        spec = importlib.util.spec_from_file_location("cfp_jev_client", path)
        if spec is None or spec.loader is None:
            raise ClientLookupError("cannot load the installed Jev client")
        client = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(client)
        except (OSError, ImportError, SyntaxError, ValueError):
            raise ClientLookupError("cannot import the installed Jev client") from None
        return client
    raise ClientLookupError("the installed coding-policy Jev client is missing")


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


def irrelevant_mass(probabilities: dict) -> float:
    return probabilities["off_topic"] + probabilities["not_dev"]


def winner(values: dict) -> str | None:
    highest = max(values.values())
    winners = [key for key, value in values.items() if value == highest]
    return winners[0] if len(winners) == 1 else None


def score(
    candidate: dict,
    profile: str,
    criteria: str,
    *,
    shadow_batch: str | None = None,
    client_path: Path | None = None,
    transport=None,
    fetch=None,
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
    read_page = fetch or metadata
    website_url = candidate.get("website")
    cfp_url = candidate.get("cfp_url")
    website = read_page(website_url or cfp_url or "")
    cfp = read_page(cfp_url) if cfp_url and website_url and cfp_url != website_url else {}
    state = build_evidence(candidate, profile, criteria, website, cfp)
    evidence = state["candidate"]
    context = {"evidence": evidence, "evidence_status": state["evidence_status"]}
    warning = "; ".join(dict.fromkeys(filter(None, (website.get("warning"), cfp.get("warning")))))
    try:
        check_request_size(state, QUESTIONS, MODEL)
        client = load_jev(client_path)
        try:
            answers = client.ask(
                state,
                QUESTIONS,
                model=MODEL,
                long_context=True,
                timeout=REQUEST_SECONDS,
                transport=transport,
            )
        except client.JevUnavailable as exc:
            raise ClientLookupError(str(exc)) from None
        audience = answers["kind"]
        probabilities = audience["probabilities"]
        if not math.isclose(sum(probabilities.values()), 1.0, abs_tol=0.025):
            raise ValueError("TypeSafe returned an invalid audience distribution")
    except (ClientLookupError, OSError, ValueError) as exc:
        return {
            "slug": slug,
            "verdict": "model",
            "reason": f"Jev unavailable: {exc}",
            **context,
            "metadata_warning": warning,
        }

    fit = answers["fit"]
    kind = max(probabilities, key=lambda label: probabilities[label])
    kind_probability = probabilities[kind]
    irrelevant = irrelevant_mass(probabilities)
    relevant = probabilities["core"] + probabilities["adjacent"]
    verdict, reason = "model", "insufficient routing confidence"
    shadow = {}
    # Apply the existing audience certainty floor before either automatic route.
    if audience["confidence"] < KIND_PROBABILITY:
        reason = "audience confidence below routing threshold"
    elif audience["choice"] == "unknown" or winner(probabilities) in (None, "unknown"):
        reason = "audience unsure or tied"
    elif fit <= LOW_FIT or irrelevant >= KIND_PROBABILITY:
        if state["evidence_status"]["truncated"]:
            reason = "truncated evidence requires review"
        elif (website_url or cfp_url) and warning:
            reason = "page metadata unavailable; review required"
        elif shadow_batch and irrelevant < KIND_PROBABILITY:
            reason = "low-fit dismissal requires independent shadow review"
            shadow = {
                "shadow": {
                    "event": relevance_shadow.EVENT,
                    "jev": "dismiss",
                    "model": MODEL,
                    "batch": shadow_batch,
                }
            }
        else:
            verdict, reason = "dismiss", "routing band met"
    elif fit >= HIGH_FIT and relevant >= KIND_PROBABILITY:
        verdict, reason = "open", "routing band met"
    prefix = "Dismissed: " if verdict == "dismiss" else ""
    return {
        **shadow,
        "slug": slug,
        "fit": fit,
        "probabilities": probabilities,
        "decision_reason": reason,
        "verdict": verdict,
        "kind": kind,
        "kind_probability": kind_probability,
        "metadata_warning": warning,
        **context,
        "reason": (
            f"{prefix}Jev relevance v1: fit={fit:.3f}, "
            f"kind={kind}, probability={kind_probability:.3f}; {reason}"
        ),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default="/workspace/trusted/user_professional.md")
    parser.add_argument("--criteria", default="/workspace/group/RELEVANCE-CRITERIA.md")
    parser.add_argument(
        "--jev-client", type=Path, help="trusted launcher pin to the installed Jev client"
    )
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
            or any(
                row.get(key) is not None
                and not isinstance(row[key], str)
                and not (
                    isinstance(row[key], list) and all(isinstance(item, str) for item in row[key])
                )
                for key in CFP_FIELDS
            )
            for row in candidates
        ):
            raise ValueError("expected an array of objects with nonempty slugs")
    except (ValueError, RecursionError):
        print("relevance-gate: supply a JSON array of objects with nonempty slugs", file=sys.stderr)
        return 2
    shadow_active = False
    if candidates:
        try:
            shadow_active = relevance_shadow.active(relevance_shadow.DIRECTORY, datetime.now(UTC))
        except (OSError, LockError, ValueError, RecursionError):
            shadow_active = True
            print(
                "relevance-gate: cannot read or start the shadow window; "
                "repair the shadow directory; low-fit-only rows still go to Sonnet",
                file=sys.stderr,
            )
    shadow_batch = uuid4().hex if shadow_active else None
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(
            pool.map(
                lambda row: score(
                    row, profile, criteria, shadow_batch=shadow_batch, client_path=args.jev_client
                ),
                candidates,
            )
        )
    print(json.dumps(results, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
