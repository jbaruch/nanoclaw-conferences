"""CFP lifecycle fields written by the state owner."""

from datetime import date

SCHEMA_VERSION = 2
OUTCOMES = ("rejected", "accepted", "withdrawn")
TRANSITIONS = ("intent", "submitted", *OUTCOMES, "delivered", "dropped")
DROP_REASONS = ("not_submitted", "withdrawn", "cancelled")


def submission_titles(record):
    titles = record.get("submitted_talks")
    if titles is None:
        return []
    if not isinstance(titles, list) or any(not isinstance(title, str) for title in titles):
        raise ValueError("repair submitted_talks to contain a list of titles")
    return titles


def migrate(record):
    """Initialize lifecycle from the legacy submission fields."""
    version = record.get("schema_version", 0)
    if type(version) is int and version == SCHEMA_VERSION:
        return False
    if type(version) is not int or version not in (0, 1):
        raise ValueError(f"schema version {version!r} requires a compatible state owner")
    record["schema_version"] = SCHEMA_VERSION
    if record.get("status") == "sent":
        record["lifecycle"] = {
            "revision": 0,
            "stage": "submitted",
            "submitted": {},
            "talks": {
                title: {"title": title, "submitted": {}} for title in submission_titles(record)
            },
        }
    return True


def _stage(lifecycle):
    outcomes = {talk.get("outcome", {}).get("status") for talk in lifecycle["talks"].values()}
    if "dropped" in lifecycle:
        return "dropped"
    if "accepted" in outcomes:
        return "accepted"
    if outcomes == {"rejected"}:
        return "rejected"
    if "submitted" in lifecycle:
        return "submitted"
    return "intent"


def _finish(lifecycle):
    lifecycle["revision"] += 1
    lifecycle["stage"] = _stage(lifecycle)


def _project_submission(record, lifecycle):
    record["status"] = "sent"
    record["user_actioned"] = True
    record["submitted_talks"] = sorted({talk["title"] for talk in lifecycle["talks"].values()})


def merge_legacy_submission(record, titles):
    """Record a legacy sent update and return whether the revision advanced."""
    migrate(record)
    lifecycle = record.setdefault("lifecycle", {"revision": 0, "talks": {}})
    talks = lifecycle["talks"]
    known_titles = {talk["title"] for talk in talks.values()}
    changed = "submitted" not in lifecycle
    lifecycle.setdefault("submitted", {})
    for title in sorted(set(titles) - known_titles):
        key = title
        suffix = 2
        while key in talks:
            key = f"{title} ({suffix})"
            suffix += 1
        talks[key] = {"title": title, "submitted": {}}
        changed = True
    if changed:
        _project_submission(record, lifecycle)
        _finish(lifecycle)
    return changed


def _apply_evidence(target, field, evidence):
    previous = target.get(field)
    if previous is None:
        target[field] = evidence
        return True
    if any(key in previous and previous[key] != value for key, value in evidence.items()):
        raise ValueError(f"conflicting {field} evidence; check the recorded values and retry")
    if evidence.keys() <= previous.keys():
        return False
    previous.update(evidence)
    return True


def record_transition(
    record, kind, *, talk_key=None, title=None, source=None, day=None, reason=None
):
    """Apply one caller-supplied transition and return whether it changed."""
    if day is not None and date.fromisoformat(day).isoformat() != day:
        raise ValueError("use YYYY-MM-DD for the transition date")
    if source is not None and not source.strip():
        raise ValueError("supply a nonempty source identifier")
    evidence = {
        key: value for key, value in (("date", day), ("source", source)) if value is not None
    }
    if kind in OUTCOMES and (not source or not talk_key):
        raise ValueError("supply --talk and --source for a talk outcome")
    if talk_key is not None and (not talk_key.strip() or kind in ("intent", "dropped")):
        raise ValueError("supply a nonempty talk key only for a submission, outcome or delivery")
    if title is not None and (kind != "submitted" or not talk_key or not title.strip()):
        raise ValueError("supply a nonempty title only when submitting a talk")
    if kind == "dropped":
        if reason is None:
            raise ValueError("supply --reason for a drop")
        evidence["reason"] = reason
    elif reason is not None:
        raise ValueError("use --reason only for a drop")

    migrated = migrate(record)
    lifecycle = record.setdefault("lifecycle", {"revision": 0, "talks": {}})
    talks = lifecycle["talks"]
    target = lifecycle
    if talk_key is not None:
        if talk_key not in talks:
            if kind != "submitted" or title is None:
                raise ValueError("record the talk submission with --talk and --title first")
            talks[talk_key] = {"title": title}
        target = talks[talk_key]
        if title is not None and target["title"] != title:
            raise ValueError("use the title already recorded for this talk key")
    if kind in OUTCOMES:
        previous = target.get("outcome")
        if previous and OUTCOMES.index(previous["status"]) > OUTCOMES.index(kind):
            return migrated
        if previous and previous["status"] != kind:
            del target["outcome"]
        evidence["status"] = kind
        kind = "outcome"
    if kind == "delivered" and not talk_key:
        raise ValueError("supply --talk for delivery")
    if _apply_evidence(target, kind, evidence):
        if kind == "submitted":
            lifecycle.setdefault("submitted", {})
            _project_submission(record, lifecycle)
        _finish(lifecycle)
        return True
    return migrated
