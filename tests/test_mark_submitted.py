"""Submission confirmations against mail shaped like the owner's real messages."""

from __future__ import annotations

import importlib.util
import json
import os
import stat
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/nightly-cfp-sync/scripts/mark-submitted.py"
TODAY = "2026-11-03"


@pytest.fixture
def owner(tmp_path, monkeypatch) -> Any:
    spec = importlib.util.spec_from_file_location("mark_submitted_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    state = tmp_path / "cfp-state.json"
    state.write_text(
        json.dumps(
            {
                "_last_checked": "2026-11-02T12:00:00Z",
                "devsum-2027": {
                    "name": "DevSum 2027",
                    "status": "open",
                    "cfp_url": "https://sessionize.com/devsum-2027",
                    "conf_date": "2027-05-20",
                },
                "already": {
                    "name": "Already",
                    "status": "sent",
                    "user_actioned": True,
                    "cfp_url": "https://sessionize.com/already",
                },
                "scale-23x": {
                    "name": "SCaLE 23x",
                    "status": "expired",
                    "cfp_url": "https://www.socallinuxexpo.org/scale/23x/cfp",
                    "conf_date": "2026-03-05",
                },
                "southern-california-linux-expo-scale-24x-2027": {
                    "name": "SCaLE 24x",
                    "status": "open",
                    "cfp_url": "https://www.socallinuxexpo.org/scale/24x/cfp",
                    "conf_date": "2027-03-04",
                },
                "ocx-2027": {"name": "OCX 2027", "status": "open", "conf_date": "2027-04-14"},
            }
        )
    )
    monkeypatch.setattr(module, "STATE", state)
    monkeypatch.setattr(module, "INSTALLED_COMMIT", tmp_path / "absent.py")
    return module


class Gmail:
    def __init__(self, mails):
        self.mails = mails
        self.archived = []

    def __call__(self, method, path, *, params: Any = None, body=None):
        if method == "POST":
            assert body == {"removeLabelIds": ["INBOX"]}
            self.archived.append(path.split("/")[2])
            return {}
        if path == "/messages":
            query = params["q"]
            assert query.endswith(" in:inbox newer_than:30d")
            domain = query.split()[0].removeprefix("from:")
            hits = [m for m in self.mails if domain in m["from"] and "INBOX" in m["labels"]]
            return {"messages": [{"id": m["id"]} for m in hits]}
        mail = next(m for m in self.mails if m["id"] == path.rsplit("/", 1)[-1])
        return {
            "labelIds": mail["labels"],
            "payload": {
                "headers": [
                    {"name": "From", "value": mail["from"]},
                    {"name": "Subject", "value": mail["subject"]},
                ]
            },
        }


def mail(identifier, sender, subject, labels=("INBOX", "IMPORTANT")):
    return {"id": identifier, "from": sender, "subject": subject, "labels": list(labels)}


def saved(owner, slug):
    return json.loads(owner.STATE.read_text())[slug]


@pytest.mark.parametrize(
    ("sender", "slug"),
    [
        ("devopscon-cm8cd", "devopscon-mlcon-ai-engineering-summit-2027"),
        ("codemotion-roma-ph4yg", "codemotion-roma-2027"),
        ("ai-fokus-yq9at", "ai-fokus-2027"),
    ],
)
def test_sessionize_alias_updates_the_tracked_event(owner, sender, slug):
    records = {slug: {"status": "open", "cfp_url": f"https://sessionize.com/{slug}"}}
    confirmation = mail("alias", f"{sender}@events.sessionize.com", "A Talk")
    updates, archive, unmatched = owner.plan([confirmation], records, TODAY)
    assert list(updates) == [slug]
    assert updates[slug]["status"] == "sent"
    assert archive == [confirmation]
    assert unmatched == []


def test_sessionize_alias_matches_the_tracker_supported_subdomain(owner):
    slug = "subevent-2027"
    records = {
        "unrelated": {"status": "open", "cfp_url": "https://[broken/event"},
        slug: {"status": "open", "cfp_url": f"https://events.sessionize.com/{slug}"},
    }
    confirmation = mail("subdomain", "subevent-abc12@events.sessionize.com", "A Talk")
    updates, archive, unmatched = owner.plan([confirmation], records, TODAY)
    assert list(updates) == [slug]
    assert archive == [confirmation]
    assert unmatched == []


def test_sessionize_city_slug_is_not_a_sender_alias(owner):
    records = {
        "devoxx-uk-2027": {"status": "open", "cfp_url": "https://sessionize.com/devoxx-uk-2027"}
    }
    confirmation = mail("city", "devoxx-paris@events.sessionize.com", "A Talk")
    updates, archive, unmatched = owner.plan([confirmation], records, TODAY)
    assert list(updates) == ["devoxx-paris"]
    assert archive == [confirmation]
    assert unmatched == []


def test_ambiguous_sessionize_alias_leaves_the_confirmation_in_the_inbox(owner):
    records = {
        key: {"status": "open", "cfp_url": f"https://sessionize.com/{key}"}
        for key in ("ai-fokus-2027", "ai-fokus-2028")
    }
    confirmation = mail("alias", "ai-fokus-yq9at@events.sessionize.com", "A Talk")
    assert owner.plan([confirmation], records, TODAY) == ({}, [], [confirmation["from"]])


def test_sessionize_confirmations_mark_the_event_with_every_talk_and_archive(owner):
    api = Gmail(
        [
            mail("a1", "devsum-2027@events.sessionize.com", "Like It or Not, You're the CTO Now"),
            mail(
                "a2", "devsum-2027@events.sessionize.com", "The Agent That Didn't Know Who to Ask"
            ),
        ]
    )
    result = owner.run(api, TODAY)
    assert result == {"marked": ["devsum-2027"], "archived": 2, "unmatched": []}
    record = saved(owner, "devsum-2027")
    assert record["status"] == "sent" and record["user_actioned"] is True
    assert record["updated"] == TODAY and record["conf_date"] == "2027-05-20"
    assert record["submitted_talks"] == [
        "Like It or Not, You're the CTO Now",
        "The Agent That Didn't Know Who to Ask",
    ]
    assert sorted(api.archived) == ["a1", "a2"]


def test_an_event_missing_from_the_tracker_is_added_as_sent(owner):
    api = Gmail([mail("b1", "new-conf-2027@events.sessionize.com", "A Talk")])
    assert owner.run(api, TODAY)["marked"] == ["new-conf-2027"]
    record = saved(owner, "new-conf-2027")
    assert record["cfp_url"] == "https://sessionize.com/new-conf-2027"
    assert record["status"] == "sent" and record["name"] == "New Conf 2027"


def test_scale_marks_the_newest_edition_and_takes_the_title_after_the_colon(owner):
    api = Gmail(
        [
            mail(
                "c1",
                "info@socallinuxexpo.org",
                "Your session proposal has been received: The Case of the Missing Bottleneck",
            )
        ]
    )
    assert owner.run(api, TODAY)["marked"] == ["southern-california-linux-expo-scale-24x-2027"]
    record = saved(owner, "southern-california-linux-expo-scale-24x-2027")
    assert record["submitted_talks"] == ["The Case of the Missing Bottleneck"]
    assert saved(owner, "scale-23x")["status"] == "expired"


def test_oxford_abstracts_matches_by_conference_name(owner):
    api = Gmail(
        [
            mail(
                "d1",
                "no-reply@oxfordabstracts.com",
                "OCX27 - Thank you for submitting your proposal to speak at OCX",
            )
        ]
    )
    assert owner.run(api, TODAY)["marked"] == ["ocx-2027"]
    assert saved(owner, "ocx-2027")["submitted_talks"] == []


def test_a_sent_event_gains_a_later_talk_title(owner):
    state = json.loads(owner.STATE.read_text())
    state["already"]["submitted_talks"] = ["Talk A"]
    owner.STATE.write_text(json.dumps(state))
    api = Gmail([mail("e1", "already@events.sessionize.com", "Talk B")])
    assert owner.run(api, TODAY) == {"marked": ["already"], "archived": 1, "unmatched": []}
    assert saved(owner, "already")["submitted_talks"] == ["Talk A", "Talk B"]


def test_a_sent_event_with_that_title_is_not_rewritten_but_its_mail_leaves_the_inbox(owner):
    state = json.loads(owner.STATE.read_text())
    state["already"]["submitted_talks"] = ["Talk A"]
    owner.STATE.write_text(json.dumps(state))
    before = saved(owner, "already")
    api = Gmail([mail("e1", "already@events.sessionize.com", "Talk A")])
    committed = []
    assert owner.run(api, TODAY, on_committed=lambda *pair: committed.append(pair)) == {
        "marked": [],
        "archived": 1,
        "unmatched": [],
    }
    assert committed == []
    assert saved(owner, "already") == before


def test_archived_mail_is_never_read_again(owner):
    # Last night's confirmation, already archived, must not land on a newer edition.
    api = Gmail(
        [
            mail(
                "f1",
                "info@socallinuxexpo.org",
                "Your session proposal has been received: Old Talk",
                labels=("IMPORTANT",),
            )
        ]
    )
    assert owner.run(api, TODAY) == {"marked": [], "archived": 0, "unmatched": []}
    assert saved(owner, "southern-california-linux-expo-scale-24x-2027")["status"] == "open"


def test_an_oxford_abstracts_confirmation_for_another_conference_is_not_ocx(owner):
    api = Gmail(
        [
            mail(
                "f2",
                "no-reply@oxfordabstracts.com",
                "RSE26 - Thank you for submitting your proposal",
            )
        ]
    )
    assert owner.run(api, TODAY) == {
        "marked": [],
        "archived": 0,
        "unmatched": ["no-reply@oxfordabstracts.com"],
    }
    assert saved(owner, "ocx-2027")["status"] == "open"


def test_a_confirmation_with_no_matching_cfp_stays_in_the_inbox_and_is_reported(owner):
    state = json.loads(owner.STATE.read_text())
    del state["ocx-2027"]
    owner.STATE.write_text(json.dumps(state))
    api = Gmail([mail("g1", "no-reply@oxfordabstracts.com", "OCX27 - Thank you")])
    assert owner.run(api, TODAY) == {
        "marked": [],
        "archived": 0,
        "unmatched": ["no-reply@oxfordabstracts.com"],
    }
    assert api.archived == []


def test_a_failed_state_write_archives_nothing(owner):
    api = Gmail([mail("h1", "devsum-2027@events.sessionize.com", "A Talk")])
    state = json.loads(owner.STATE.read_text())
    state["devsum-2027"]["schema_version"] = 999
    owner.STATE.write_text(json.dumps(state))
    committed = []

    with pytest.raises(RuntimeError, match="commit-state failed"):
        owner.run(api, TODAY, on_committed=lambda *pair: committed.append(pair))
    assert committed == []
    assert api.archived == []


def test_retry_syncs_visible_submission_before_archiving(owner, commit_state, monkeypatch):
    slug = "devsum-2027"
    api = Gmail([mail("h1", f"{slug}@events.sessionize.com", "A Talk")])
    real_fsync = os.fsync
    directory_synced = False

    def fail_directory_sync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError("directory sync failed")
        real_fsync(fd)

    def track_directory_sync(fd):
        nonlocal directory_synced
        real_fsync(fd)
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            directory_synced = True

    def archive_after_sync(method, path, **kwargs):
        if method == "POST":
            assert directory_synced
        return api(method, path, **kwargs)

    state = json.loads(owner.STATE.read_text())
    state[slug].update(status="sent", submitted_talks=["A Talk"])
    monkeypatch.setattr(os, "fsync", fail_directory_sync)
    with pytest.raises(OSError, match="directory sync failed"):
        commit_state._atomic_write_json(owner.STATE, state)
    assert saved(owner, slug)["status"] == "sent"

    with pytest.raises(OSError, match="directory sync failed"):
        owner.run(api, TODAY)
    assert api.archived == []

    monkeypatch.setattr(os, "fsync", track_directory_sync)
    assert owner.run(archive_after_sync, TODAY) == {"marked": [], "archived": 1, "unmatched": []}
    assert api.archived == ["h1"]


def test_committed_revisions_are_delivered_before_a_failed_archive(owner):
    gmail = Gmail(
        [
            mail("a1", "devsum-2027@events.sessionize.com", "A Talk"),
            mail("a2", "devsum-2027@events.sessionize.com", "Another Talk"),
            mail("a3", "new-conf@events.sessionize.com", "A Talk"),
        ]
    )
    committed = {}

    def receive(edition, revision):
        assert edition not in committed
        assert revision == saved(owner, edition)["lifecycle"]["revision"]
        committed[edition] = revision

    def fail_archive(method, path, **kwargs):
        if method == "POST":
            assert committed == {"devsum-2027": 1, "new-conf": 1}
            raise OSError("archive failed")
        return gmail(method, path, **kwargs)

    with pytest.raises(OSError, match="archive failed"):
        owner.run(fail_archive, TODAY, on_committed=receive)
    assert saved(owner, "devsum-2027")["submitted_talks"] == ["A Talk", "Another Talk"]
    assert owner.run(gmail, TODAY, on_committed=receive)["archived"] == 3


def test_first_callback_failure_keeps_both_commits_and_retry_only_archives(owner):
    api = Gmail(
        [
            mail("a1", "devsum-2027@events.sessionize.com", "First Talk"),
            mail("a2", "new-conf@events.sessionize.com", "Second Talk"),
        ]
    )
    delivered = []

    def fail_first(edition, revision):
        delivered.append((edition, revision))
        raise RuntimeError("callback failed")

    with pytest.raises(RuntimeError, match="callback failed"):
        owner.run(api, TODAY, on_committed=fail_first)

    assert delivered == [("devsum-2027", 1)]
    assert api.archived == []
    for edition, title in [("devsum-2027", "First Talk"), ("new-conf", "Second Talk")]:
        record = saved(owner, edition)
        assert record["status"] == "sent"
        assert record["submitted_talks"] == [title]
        assert record["lifecycle"]["revision"] == 1

    assert owner.run(api, TODAY, on_committed=fail_first) == {
        "marked": [],
        "archived": 2,
        "unmatched": [],
    }
    assert api.archived == ["a1", "a2"]


def test_an_approved_or_auto_dismissed_cfp_flips_to_sent(owner):
    # Live shape from 2026-11-02: a blocked-prefix auto-dismissal the owner submitted to anyway.
    state = json.loads(owner.STATE.read_text())
    state["devopsdays-zurich-2027"] = {
        "status": "dismissed",
        "cfp_url": "https://sessionize.com/devopsdays-zurich-2027",
        "bot_notes": "Auto-dismissed: blocked prefix 'devopsdays'",
    }
    state["approved-conf"] = {
        "status": "approved",
        "user_actioned": True,
        "cfp_url": "https://sessionize.com/approved-conf",
    }
    owner.STATE.write_text(json.dumps(state))
    api = Gmail(
        [
            mail("i1", "devopsdays-zurich-2027@events.sessionize.com", "A Talk"),
            mail("i2", "approved-conf@events.sessionize.com", "A Talk"),
        ]
    )
    assert owner.run(api, TODAY)["marked"] == ["approved-conf", "devopsdays-zurich-2027"]
    assert saved(owner, "devopsdays-zurich-2027")["status"] == "sent"
    assert saved(owner, "approved-conf")["status"] == "sent"


def test_acr_writer_uses_its_own_package_sibling(owner, tmp_path, monkeypatch):
    prefix = "acr__jbaruch__nanoclaw-conferences__"
    caller = tmp_path / (prefix + "nightly-cfp-sync") / "scripts/mark-submitted.py"
    monkeypatch.setattr(owner, "__file__", str(caller))
    expected = tmp_path / (prefix + "check-cfps") / "scripts/commit-state.py"
    assert owner._commit_script() == expected
