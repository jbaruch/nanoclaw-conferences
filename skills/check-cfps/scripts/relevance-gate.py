#!/usr/bin/env python3
"""Jev relevance gate for check-cfps Tier 3 (conferences #91).

Input: stdin array of candidates with a nonempty slug. Extra fields are ignored.
Reads the speaker profile and relevance criteria from the supplied local files.
Fetches bounded public meta descriptions and visible page topics; existing descriptions
and tags are also evidence. A Noul and a Choice question share each Jev request.
The feature's stdlib HTTP adapter makes one request per candidate. Its
recorded probabilities determine the route; provider labels are not gates.

Output: parallel JSON array of {slug, verdict: open|dismiss|model|preserve,
reason, fit?, kind?, probabilities?, evidence?,
evidence_status?, metadata_warning, shadow?}. The fit score is the Noul probability.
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
import http.client
import json
import math
import os
import subprocess
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import relevance_shadow
import website_meta
from relevance_evidence import CFP_FIELDS, build_evidence
from relevance_questions import PROPOSED_QUESTIONS, QUESTIONS
from state_lock import LockError

# Renew monthly from /v1/models; rerun the labelled calibration before changing.
MODEL = "jev-1.14.0"
HIGH_FIT = 0.85
LOW_FIT = 0.35
KIND_PROBABILITY = 0.80
ENDPOINT = "https://api.typesafe.ai/v1/systemone"
# Budget one UTF-8 byte per token, reserving space for provider framing.
LONG_CONTEXT_REQUEST_BYTES = 262_000 - 2_048
RESPONSE_BYTES = 1_048_576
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


class JevUnavailable(Exception):
    """A safe diagnostic without provider response text or credentials."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check_answer_keys(answers: object) -> dict:
    if not isinstance(answers, dict) or set(answers) != {"fit", "kind"}:
        raise JevUnavailable("TypeSafe did not answer both questions")
    return answers


def ask_jev(state: dict, *, questions: dict = QUESTIONS) -> dict:
    """One request for this feature's two judgments; no provider body in errors."""
    key = os.environ.get("TYPESAFE_API_KEY", "")
    if not key or any(char.isspace() for char in key):
        raise JevUnavailable("set TYPESAFE_API_KEY in the process environment")
    body = json.dumps(
        {"state": state, "model": MODEL, "questions": questions},
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )
    payload = body.encode("utf-8", errors="backslashreplace")
    if len(payload) > LONG_CONTEXT_REQUEST_BYTES:
        raise JevUnavailable("request exceeds the Jev long-context byte budget")
    if key in body:
        raise JevUnavailable("remove the API credential from the classifier state")
    request = urllib.request.Request(
        ENDPOINT,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
            "TypeSafe-Danger-Zone-Long-Context": "true",
        },
    )
    try:
        with urllib.request.build_opener(NoRedirect()).open(
            request, timeout=REQUEST_SECONDS
        ) as response:
            raw = response.read(RESPONSE_BYTES + 1)
        if len(raw) > RESPONSE_BYTES:
            raise JevUnavailable("TypeSafe response exceeded its byte limit")
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get("model") != MODEL:
            raise JevUnavailable("TypeSafe did not return the pinned model")
        return check_answer_keys(data.get("answers"))
    except urllib.error.HTTPError as exc:
        status = exc.code
        exc.close()
        raise JevUnavailable(f"TypeSafe HTTP {status}") from None
    except (OSError, urllib.error.URLError, http.client.HTTPException):
        raise JevUnavailable("cannot reach TypeSafe; check the network and gateway") from None
    except (ValueError, RecursionError):
        raise JevUnavailable("TypeSafe returned invalid JSON") from None


def probability(value) -> bool:
    return type(value) in (float, int) and 0 <= value <= 1 and math.isfinite(value)


def check_distribution(values, question="kind", *, questions=QUESTIONS) -> None:
    if (
        not isinstance(values, dict)
        or set(values) != set(questions[question]["criteria"])
        or not all(probability(value) for value in values.values())
        or not math.isclose(sum(values.values()), 1.0, abs_tol=0.025)
    ):
        raise JevUnavailable(f"TypeSafe returned an invalid {question} distribution")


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


def route(fit: float, probabilities: dict) -> str:
    check_distribution(probabilities)
    if not probability(fit):
        raise JevUnavailable("TypeSafe returned an invalid fit probability")
    if winner(probabilities) in (None, "unknown"):
        return "model"
    relevant = probabilities["core"] + probabilities["adjacent"]
    if fit <= LOW_FIT or irrelevant_mass(probabilities) >= KIND_PROBABILITY:
        return "dismiss"
    if fit >= HIGH_FIT and relevant >= KIND_PROBABILITY:
        return "open"
    return "model"


def evaluate_answers(answers: dict, *, legacy: bool = False) -> dict:
    check_answer_keys(answers)
    fit_type = "noul" if legacy else "choice"
    if answers["fit"]["type"] != fit_type or answers["kind"]["type"] != "choice":
        raise JevUnavailable("TypeSafe returned the wrong question types")
    probabilities = answers["kind"]["probabilities"]
    if legacy:
        fit = answers["fit"]["noul"]
        verdict = route(fit, probabilities)
        return {
            "verdict": verdict,
            "decision_reason": "insufficient routing confidence"
            if verdict == "model"
            else "routing band met",
            "fit": fit,
            "probabilities": probabilities,
        }

    fit_probabilities = answers["fit"]["probabilities"]
    check_distribution(fit_probabilities, "fit", questions=PROPOSED_QUESTIONS)
    fit = fit_probabilities["fit"]
    verdict = route(fit, probabilities)
    fit_choice = winner(fit_probabilities)
    kind_choice = winner(probabilities)
    if fit_choice in (None, "unsure"):
        verdict, reason = "model", "fit unsure or tied"
    elif kind_choice in (None, "unknown"):
        verdict, reason = "model", "audience unsure or tied"
    elif (
        # Preserve the negative mass implied by the original binary cutoff.
        verdict == "dismiss"
        and irrelevant_mass(probabilities) < KIND_PROBABILITY
        and (fit_choice != "poor_fit" or fit_probabilities["poor_fit"] < 1 - LOW_FIT)
    ):
        verdict, reason = "model", "insufficient poor-fit confidence"
    else:
        reason = "insufficient routing confidence" if verdict == "model" else "routing band met"
    return {
        "verdict": verdict,
        "decision_reason": reason,
        "fit": fit,
        "fit_choice": fit_choice,
        "fit_probabilities": fit_probabilities,
        "probabilities": probabilities,
    }


def effective_verdict(
    result: dict, *, shadow_active: bool, evidence_truncated: bool, page_unavailable: bool
) -> str:
    if result["verdict"] == "dismiss" and (
        evidence_truncated
        or page_unavailable
        or (shadow_active and irrelevant_mass(result["probabilities"]) < KIND_PROBABILITY)
    ):
        return "model"
    return result["verdict"]


def score(
    candidate: dict,
    profile: str,
    criteria: str,
    *,
    shadow_batch: str | None = None,
    ask=None,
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
        result = evaluate_answers((ask or ask_jev)(state), legacy=True)
    except (JevUnavailable, KeyError, TypeError) as exc:
        return {
            "slug": slug,
            "verdict": "model",
            "reason": f"Jev unavailable: {exc}"
            if isinstance(exc, JevUnavailable)
            else "Jev unavailable: TypeSafe returned an incomplete answer",
            **context,
            "metadata_warning": warning,
        }
    evidence_truncated = bool(state["evidence_status"]["truncated"])
    page_unavailable = bool((website_url or cfp_url) and warning) and not evidence_truncated
    verdict = effective_verdict(
        result,
        shadow_active=bool(shadow_batch),
        evidence_truncated=evidence_truncated,
        page_unavailable=page_unavailable,
    )
    redirected = verdict != result["verdict"]
    if redirected and evidence_truncated:
        result["decision_reason"] = "truncated evidence requires review"
    elif redirected and page_unavailable:
        result["decision_reason"] = "page metadata unavailable; review required"
    fit = result["fit"]
    probabilities = result["probabilities"]
    kind = max(probabilities, key=lambda label: probabilities[label])
    kind_probability = probabilities[kind]
    shadow = {}
    if redirected and not (evidence_truncated or page_unavailable):
        shadow = {
            "shadow": {
                "event": relevance_shadow.EVENT,
                "jev": "dismiss",
                "model": MODEL,
                "batch": shadow_batch,
            }
        }
    prefix = "Dismissed: " if verdict == "dismiss" else ""
    return {
        **shadow,
        "slug": slug,
        **result,
        "verdict": verdict,
        "kind": kind,
        "kind_probability": kind_probability,
        "metadata_warning": warning,
        **context,
        "reason": (
            f"{prefix}Jev relevance v1: fit={fit:.3f}, "
            f"kind={kind}, probability={kind_probability:.3f}; {result['decision_reason']}"
        ),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default="/workspace/trusted/user_professional.md")
    parser.add_argument("--criteria", default="/workspace/group/RELEVANCE-CRITERIA.md")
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
                lambda row: score(row, profile, criteria, shadow_batch=shadow_batch), candidates
            )
        )
    print(json.dumps(results, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
