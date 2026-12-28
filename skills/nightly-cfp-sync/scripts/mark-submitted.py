#!/usr/bin/env python3
"""Mark CFPs from submission confirmation mail: status sent, mail archived.

Reads confirmations from the last 30 days that are still in the inbox, through
the OneCLI gateway, which holds the Google credential. A matched CFP gets
`status: sent`, `user_actioned: true` and its talk titles through check-cfps'
commit-state.py; a CFP already sent gains any new talk title. Then the mail leaves
the inbox, so no confirmation is read twice. Mail with no matching CFP stays in the
inbox and is reported. An Oxford Abstracts confirmation counts only when its
subject names OCX.

No arguments. Exit 0 prints {"marked": [slugs], "archived": N, "unmatched": [senders]}.
Exit 1: Gmail or state failure, with the cause on stderr; nothing further runs.

Python callers can pass run(on_committed=callback). The callback receives
(edition, revision) for each lifecycle revision advanced by the successful
state commit, before any mail is archived. If a callback raises, the exception
propagates and skips the remaining callbacks and all archive requests. The
whole batch stays committed, so a retry can archive the confirmations without
replaying their revision pairs.
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
STATE = Path("/workspace/group/cfp-state.json")
INSTALLED_COMMIT = Path("/home/node/.claude/skills/tessl__check-cfps/scripts/commit-state.py")
SOURCE_COMMIT = Path(__file__).resolve().parents[2] / "check-cfps" / "scripts" / "commit-state.py"
QUERIES = (
    'from:events.sessionize.com "successfully submitted"',
    'from:socallinuxexpo.org subject:"session proposal has been received"',
    'from:oxfordabstracts.com subject:"thank you for submitting your proposal"',
)
SESSIONIZE = re.compile(r"([a-z0-9-]+)@events\.sessionize\.com", re.IGNORECASE)
RECEIVED_PREFIX = "your session proposal has been received:"


def gmail(method: str, path: str, *, params: dict | None = None, body: dict | None = None) -> dict:
    query = f"?{urllib.parse.urlencode(params, doseq=True)}" if params else ""
    request = urllib.request.Request(
        f"{GMAIL}{path}{query}",
        data=None if body is None else json.dumps(body).encode(),
        headers={"content-type": "application/json"},
        method=method,
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def confirmations(api: Callable[..., dict]) -> list[dict]:
    found = {}
    for query in QUERIES:
        listed = api(
            "GET", "/messages", params={"q": f"{query} in:inbox newer_than:30d", "maxResults": 100}
        )
        for row in listed.get("messages", []):
            if row["id"] in found:
                continue
            raw = api(
                "GET",
                f"/messages/{row['id']}",
                params={"format": "metadata", "metadataHeaders": ["From", "Subject"]},
            )
            headers = {h["name"].lower(): h["value"] for h in raw["payload"]["headers"]}
            found[row["id"]] = {
                "id": row["id"],
                "from": headers.get("from", ""),
                "subject": headers.get("subject", ""),
            }
    return list(found.values())


def _latest(records: dict, matches: Callable[[str, dict], bool]) -> str | None:
    hits = [slug for slug, record in records.items() if matches(slug, record)]
    return max(hits, key=lambda slug: str(records[slug].get("conf_date") or ""), default=None)


def _new_sessionize_record(slug: str) -> dict:
    return {
        "name": slug.replace("-", " ").title(),
        "slug": slug,
        "cfp_url": f"https://sessionize.com/{slug}",
        "source": "submission-mail",
    }


def resolve(mail: dict, records: dict) -> tuple[str | None, str | None, dict | None]:
    """The (slug, talk title, record to create) a confirmation belongs to."""
    sender, subject = mail["from"], mail["subject"]
    sessionize = SESSIONIZE.search(sender)
    if sessionize:
        slug = sessionize.group(1).lower()
        known = _latest(
            records,
            lambda key, record: (
                key == slug or str(record.get("cfp_url") or "").rstrip("/").endswith(f"/{slug}")
            ),
        )
        if known:
            return known, subject, None
        alias = re.fullmatch(r"(.+)-(?=[a-z]*[0-9])[a-z0-9]{5}", slug)
        if alias:
            prefix = alias[1]
            matches = []
            for key, record in records.items():
                try:
                    url = urllib.parse.urlsplit(str(record.get("cfp_url") or ""))
                except ValueError:
                    continue
                host = url.hostname or ""
                if host != "sessionize.com" and not host.endswith(".sessionize.com"):
                    continue
                names = (key.lower(), url.path.strip("/").split("/", 1)[0].lower())
                if any(name == prefix or name.startswith(prefix + "-") for name in names):
                    matches.append(key)
            if len(matches) == 1:
                return matches[0], subject, None
            if matches:
                return None, None, None
        return slug, subject, _new_sessionize_record(slug)
    if "socallinuxexpo.org" in sender:
        title = subject[len(RECEIVED_PREFIX) :].strip() if ":" in subject else None
        known = _latest(
            records, lambda _, record: "socallinuxexpo.org" in str(record.get("cfp_url") or "")
        )
        return known, title, None
    if "oxfordabstracts.com" in sender and "ocx" in subject.lower():
        known = _latest(
            records,
            lambda key, record: "ocx" in key.lower() or "ocx" in str(record.get("name")).lower(),
        )
        return known, None, None
    return None, None, None


def plan(mails: list[dict], records: dict, today: str) -> tuple[dict, list[dict], list[str]]:
    """The tracker updates, the mail to archive and the senders nothing matched."""
    updates: dict = {}
    archive: list[dict] = []
    unmatched: list[str] = []
    for mail in mails:
        slug, title, created = resolve(mail, records)
        if slug is None:
            unmatched.append(mail["from"])
            continue
        archive.append(mail)
        record = updates.get(slug) or created or records[slug]
        talks = set(record.get("submitted_talks", []))
        if record.get("status") == "sent" and (not title or title in talks):
            continue
        if title:
            talks.add(title)
        updates[slug] = {
            **record,
            "status": "sent",
            "user_actioned": True,
            "updated": today,
            "submitted_talks": sorted(talks),
        }
    return updates, archive, sorted(set(unmatched))


def _commit_script() -> Path:
    owner = Path(__file__).absolute().parents[1]
    if owner.name == "acr__jbaruch__nanoclaw-conferences__nightly-cfp-sync":
        return (
            owner.parent / "acr__jbaruch__nanoclaw-conferences__check-cfps/scripts/commit-state.py"
        )
    return INSTALLED_COMMIT if INSTALLED_COMMIT.exists() else SOURCE_COMMIT


def _sync_state_directory() -> None:
    sibling = _commit_script().with_name("state_lock.py")
    spec = importlib.util.spec_from_file_location("state_lock", sibling)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {sibling}; restore the CFP script bundle")
    state_lock = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(state_lock)
    state_lock.sync_state_directory(STATE)


def commit(updates: dict) -> list[dict]:
    done = subprocess.run(
        [
            sys.executable,
            str(_commit_script()),
            "--state",
            str(STATE),
            "--submission-confirmed",
            "--report-committed",
        ],
        input=json.dumps(updates),
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise RuntimeError(f"commit-state failed: {done.stderr.strip()}")
    return json.loads(done.stdout)["committed"]


def run(
    api: Callable[..., dict] = gmail,
    today: str | None = None,
    *,
    on_committed: Callable[[str, int], None] | None = None,
) -> dict:
    """Record submissions, hand off committed revisions, then archive mail."""
    day = today or datetime.now(UTC).date().isoformat()
    records = {
        slug: record
        for slug, record in json.loads(STATE.read_text()).items()
        if not slug.startswith("_") and isinstance(record, dict)
    }
    updates, archive, unmatched = plan(confirmations(api), records, day)
    if updates:
        committed = commit(updates)
        if on_committed is not None:
            for pair in committed:
                on_committed(pair["edition"], pair["revision"])
    elif archive:
        # A previous write may have renamed the state file before its sync failed.
        _sync_state_directory()
    for mail in archive:
        api("POST", f"/messages/{mail['id']}/modify", body={"removeLabelIds": ["INBOX"]})
    return {"marked": sorted(updates), "archived": len(archive), "unmatched": unmatched}


def main() -> int:
    try:
        print(json.dumps(run()))
    except (OSError, RuntimeError, ValueError, KeyError, urllib.error.URLError) as error:
        print(f"mark-submitted: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
