"""Build classifier state from candidate metadata and recorded page previews."""

from __future__ import annotations

import json

# Approved aggregate bound, including the model, question text and JSON framing.
LONG_CONTEXT_REQUEST_BYTES = 262_000 - 2_048


def check_request_size(state: dict, questions: dict, model: str) -> None:
    request = {"state": state, "model": model, "questions": questions}
    size = len(json.dumps(request, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    if size > LONG_CONTEXT_REQUEST_BYTES:
        raise ValueError("request exceeds the Jev long-context byte budget")


CFP_FIELDS = ("cfp_tracks", "audience", "delivery_format")
FIELDS = (
    "cfp_text",
    "website_description",
    *CFP_FIELDS,
    "name",
    "city",
    "country",
    "is_online",
    "is_user_group",
    "source",
    "website",
    "cfp_url",
    "tags",
    "organizer",
    "description",
)


def build_evidence(candidate: dict, profile: str, criteria: str, website: dict, cfp: dict) -> dict:
    values = {
        **candidate,
        "website_description": website.get("description") or "",
        "cfp_text": cfp.get("description") or "",
    }
    evidence: dict = {}
    missing = []
    truncated = [
        key
        for key, page in (("website_description", website), ("cfp_text", cfp))
        if page.get("truncated")
    ]
    for key in FIELDS:
        value = values.get(key)
        if value is None or value in ("", [], {}) or (isinstance(value, str) and not value.strip()):
            missing.append(key)
            continue
        evidence[key] = value

    return {
        "candidate": evidence,
        "speaker_profile": profile,
        "relevance_criteria": criteria,
        "evidence_status": {
            "missing": missing,
            "truncated": truncated,
            "website_warning": website.get("warning", ""),
            "cfp_warning": cfp.get("warning", ""),
        },
    }
