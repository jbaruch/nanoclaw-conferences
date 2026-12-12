"""Build bounded classifier state from candidate metadata and recorded page previews."""

from __future__ import annotations

import json

# Limits count serialized ASCII JSON bytes, including string escapes.
CANDIDATE_BYTES = 12 * 1024
CONTEXT_BYTES = 16 * 1024
CFP_FIELDS = ("cfp_tracks", "audience", "delivery_format")
FIELDS = (
    "name",
    "city",
    "country",
    "is_online",
    "is_user_group",
    "source",
    "website",
    "cfp_url",
    *CFP_FIELDS,
    "tags",
    "organizer",
    "description",
    "cfp_text",
    "website_description",
)


def encoded_size(value) -> int:
    return len(json.dumps(value, ensure_ascii=True))


def clip(value, budget: int):
    if encoded_size(value) <= budget:
        return value, False
    if not isinstance(value, str) or budget < 2:
        return None, True
    low, high = 0, min(len(value), budget)
    while low < high:
        mid = (low + high + 1) // 2
        if encoded_size(value[:mid]) <= budget:
            low = mid
        else:
            high = mid - 1
    return value[:low], True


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
        # Limit any individual field so one long page or description cannot
        # consume the candidate budget.
        overhead = encoded_size({**evidence, key: None}) - encoded_size(None)
        value, clipped = clip(value, min(4 * 1024, CANDIDATE_BYTES - overhead))
        if clipped and key not in truncated:
            truncated.append(key)
        if value is not None:
            evidence[key] = value

    context = {}
    for key, value in (("speaker_profile", profile), ("relevance_criteria", criteria)):
        context[key], clipped = clip(value, CONTEXT_BYTES)
        if clipped:
            truncated.append(key)
    return {
        "candidate": evidence,
        **context,
        "evidence_status": {
            "missing": missing,
            "truncated": truncated,
            "website_warning": website.get("warning", ""),
            "cfp_warning": cfp.get("warning", ""),
        },
    }
