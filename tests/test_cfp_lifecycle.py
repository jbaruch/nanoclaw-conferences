import io
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

EDITION = "lantern-ridge-2024"


@pytest.fixture
def state(tmp_path):
    path = tmp_path / "cfp-state.json"
    path.write_text(json.dumps({EDITION: {"status": "approved", "schema_version": 1}}))
    return path


def read(path):
    return json.loads(path.read_text())[EDITION]


def transition(commit_state, path, kind, *options):
    return commit_state.main(["--state", str(path), "--transition", kind, EDITION, *options])


def submit(commit_state, path, key, title):
    return transition(commit_state, path, "submitted", "--talk", key, "--title", title)


def test_approval_is_distinct_from_intent(commit_state, stamp_schema_version, state):
    assert stamp_schema_version.main(["--state", str(state)]) == 0
    assert "lifecycle" not in read(state)
    assert transition(commit_state, state, "intent", "--date", "2024-02-01") == 0
    assert read(state)["status"] == "approved"
    assert read(state)["lifecycle"]["intent"] == {"date": "2024-02-01"}


def test_mixed_outcomes_and_rejection_threshold(commit_state, state):
    assert submit(commit_state, state, "maps", "Maps of the Moss") == 0
    assert submit(commit_state, state, "stones", "Songs of the Stones") == 0
    assert (
        transition(commit_state, state, "rejected", "--talk", "maps", "--source", "notice-a") == 0
    )
    assert read(state)["lifecycle"]["stage"] == "submitted"
    assert (
        transition(commit_state, state, "rejected", "--talk", "stones", "--source", "notice-b") == 0
    )
    assert read(state)["lifecycle"]["stage"] == "rejected"
    assert (
        transition(commit_state, state, "accepted", "--talk", "stones", "--source", "notice-c") == 0
    )
    assert read(state)["lifecycle"]["stage"] == "accepted"
    assert read(state)["status"] == "sent"
    assert read(state)["submitted_talks"] == ["Maps of the Moss", "Songs of the Stones"]


def test_replay_after_delivery_preserves_revision(commit_state, state):
    assert submit(commit_state, state, "maps", "Maps of the Moss") == 0
    accepted = ("--talk", "maps", "--source", "notice-a", "--date", "2024-03-01")
    assert transition(commit_state, state, "accepted", *accepted) == 0
    assert (
        transition(commit_state, state, "delivered", "--talk", "maps", "--date", "2024-05-02") == 0
    )
    before = state.read_bytes()
    assert transition(commit_state, state, "accepted", *accepted) == 0
    assert state.read_bytes() == before
    lifecycle = read(state)["lifecycle"]
    assert lifecycle["revision"] == 3
    assert lifecycle["talks"]["maps"]["delivered"] == {"date": "2024-05-02"}


def test_migrates_legacy_submission_without_inferred_evidence(stamp_schema_version, state):
    titles = ["Maps of the Moss", "Songs of the Stones"]
    state.write_text(
        json.dumps(
            {
                EDITION: {
                    "status": "sent",
                    "submitted_talks": titles,
                    "schema_version": 1,
                    "updated": "2024-01-31",
                    "user_actioned": True,
                }
            }
        )
    )
    assert stamp_schema_version.main(["--state", str(state)]) == 0
    record = read(state)
    assert record["schema_version"] == 2
    assert record["submitted_talks"] == titles
    assert record["lifecycle"] == {
        "stage": "submitted",
        "revision": 0,
        "submitted": {},
        "talks": {title: {"title": title, "submitted": {}} for title in titles},
    }


def test_concurrent_updates_to_same_edition(commit_state, state_lock, state):
    with ThreadPoolExecutor(max_workers=2) as pool:
        with state_lock.locked(state):
            first = pool.submit(submit, commit_state, state, "maps", "Maps of the Moss")
            second = pool.submit(submit, commit_state, state, "stones", "Songs of the Stones")
        assert first.result(timeout=10) == second.result(timeout=10) == 0
    lifecycle = read(state)["lifecycle"]
    assert set(lifecycle["talks"]) == {"maps", "stones"}
    assert lifecycle["revision"] == 2


def test_drop_is_explicit_and_replayable(commit_state, state):
    assert transition(commit_state, state, "intent") == 0
    drop = ("--reason", "not_submitted", "--date", "2024-02-04")
    assert transition(commit_state, state, "dropped", *drop) == 0
    assert transition(commit_state, state, "dropped", *drop) == 0
    record = read(state)
    assert record["status"] == "approved"
    assert record["lifecycle"]["stage"] == "dropped"
    assert record["lifecycle"]["dropped"] == {"reason": "not_submitted", "date": "2024-02-04"}
    assert record["lifecycle"]["revision"] == 2


def test_confirmed_submission_merges_titles_against_fresh_edition(commit_state, state, monkeypatch):
    assert submit(commit_state, state, "maps", "Maps of the Moss") == 0
    assert (
        transition(commit_state, state, "accepted", "--talk", "maps", "--source", "notice-a") == 0
    )
    proposal = {EDITION: {"status": "sent", "submitted_talks": ["Songs of the Stones"]}}
    digests = state.with_name("expected.json")
    digests.write_text(json.dumps({EDITION: commit_state.record_digest(read(state))}))
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(proposal)))
    assert (
        commit_state.main(
            ["--state", str(state), "--submission-confirmed", "--expected-digests", str(digests)]
        )
        == 0
    )
    record = read(state)
    assert record["submitted_talks"] == ["Maps of the Moss", "Songs of the Stones"]
    assert record["lifecycle"]["stage"] == "accepted"
    assert record["lifecycle"]["talks"]["maps"]["outcome"]["source"] == "notice-a"
    assert record["lifecycle"]["revision"] == 3


def test_discovery_refresh_preserves_intent(commit_state, state, monkeypatch):
    assert transition(commit_state, state, "intent") == 0
    stale = {EDITION: {"status": "open", "schema_version": 1}}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(stale)))
    assert commit_state.main(["--state", str(state)]) == 0
    record = read(state)
    assert record["status"] == "open"
    assert record["schema_version"] == 2
    assert record["lifecycle"]["intent"] == {}
    assert record["lifecycle"]["revision"] == 1


def test_dedup_keeps_edition_with_intent(commit_state, state, dedup_by_url):
    url = "https://lantern-ridge.example/cfp"
    records = json.loads(state.read_text())
    records[EDITION]["cfp_url"] = url
    records["ridge-2024"] = {"cfp_url": url, "shown_in_brief": True}
    state.write_text(json.dumps(records))
    assert transition(commit_state, state, "intent") == 0
    assert dedup_by_url.main(["--state-path", str(state)]) == 0
    assert set(json.loads(state.read_text())) == {EDITION}
    assert read(state)["lifecycle"]["stage"] == "intent"


@pytest.mark.parametrize("future_on_disk", [True, False])
def test_future_schema_refuses_entire_discovery_commit(
    commit_state, state, monkeypatch, capsys, future_on_disk
):
    future = {"schema_version": 3, "future_evidence": "notice-a"}
    if future_on_disk:
        state.write_text(json.dumps({EDITION: future}))
    before = state.read_bytes()
    proposal = {"ridge-2025": {}, EDITION: {} if future_on_disk else future}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(proposal)))
    assert commit_state.main(["--state", str(state)]) == 1
    diagnostic = capsys.readouterr().err
    assert EDITION in diagnostic and "Upgrade the state writer" in diagnostic
    assert state.read_bytes() == before


def test_lookup_reports_retained_editions(dedup_by_url, state, monkeypatch, capsys):
    url = "https://lantern-ridge.example/cfp"
    editions = ["ridge-2027", "ridge-2026"]
    state.write_text(json.dumps({slug: {"cfp_url": url, "status": "sent"} for slug in editions}))
    args = ["--state-path", str(state)]
    assert dedup_by_url.main(args) == 0
    capsys.readouterr()
    monkeypatch.setattr("sys.stdin", io.StringIO(url))
    assert dedup_by_url.main([*args, "--lookup"]) == 0
    assert json.loads(capsys.readouterr().out) == {url: sorted(editions)}


@pytest.mark.parametrize("include_unrelated_update", [False, True])
def test_step_8_leaves_ambiguous_legacy_editions_unstamped(
    dedup_by_url,
    commit_state,
    stamp_schema_version,
    state,
    monkeypatch,
    capsys,
    include_unrelated_update,
):
    shared_url = "https://lantern-ridge.example/cfp"
    normal_url = "https://mountain-pass.example/cfp"
    retained = {
        "ridge-2026": {"cfp_url": shared_url, "status": "sent", "bot_notes": "First edition"},
        "ridge-2027": {"cfp_url": shared_url, "status": "sent", "bot_notes": "Second edition"},
    }
    normal = {"cfp_url": normal_url, "status": "open", "bot_notes": "Old notes"}
    state.write_text(
        json.dumps({**retained, "mountain-pass": normal} if include_unrelated_update else retained)
    )
    before = state.read_bytes()
    args = ["--state-path", str(state)]
    assert dedup_by_url.main(args) == 0
    assert json.loads(capsys.readouterr().out)["skipped_multi_user_actioned"] == 1

    update = {**normal, "bot_notes": "Updated notes"}
    proposal = {
        "ridge-2026": {**retained["ridge-2026"], "bot_notes": "Do not overwrite"},
        "ridge-alias": {"cfp_url": f"{shared_url}/?ref=feed", "status": "open"},
    }
    if include_unrelated_update:
        proposal["mountain-pass"] = update
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(proposal)))
    assert dedup_by_url.main([*args, "--lookup-working-set"]) == 0
    prepared = json.loads(capsys.readouterr().out)
    assert prepared["ambiguous_urls"] == {"lantern-ridge.example/cfp": sorted(retained)}
    assert prepared["lookup"] == ({normal_url: "mountain-pass"} if include_unrelated_update else {})
    assert prepared["entries"] == ({"mountain-pass": update} if include_unrelated_update else {})

    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(prepared["entries"])))
    assert commit_state.main(["--state", str(state)]) == 0
    assert json.loads(capsys.readouterr().out)["written"] == int(include_unrelated_update)
    assert dedup_by_url.main(args) == 0
    assert json.loads(capsys.readouterr().out)["slugs_dropped"] == 0
    excluded = [
        f"--exclude-slug={slug}" for slugs in prepared["ambiguous_urls"].values() for slug in slugs
    ]
    assert stamp_schema_version.main(["--state", str(state), *excluded]) == 0
    assert json.loads(capsys.readouterr().out)["stamped"] == int(include_unrelated_update)
    if include_unrelated_update:
        assert json.loads(state.read_text()) == {
            **retained,
            "mountain-pass": {**update, "schema_version": 2},
        }
    else:
        assert state.read_bytes() == before


def test_step_8_skips_new_url_for_ambiguous_target(
    dedup_by_url, commit_state, state, monkeypatch, capsys
):
    shared_url = "https://lantern-ridge.example/cfp"
    retained = {
        slug: {"cfp_url": shared_url, "status": "open", "lifecycle": {"revision": 1}}
        for slug in ("ridge-2026", "ridge-2027")
    }
    state.write_text(json.dumps(retained))
    args = ["--state-path", str(state)]
    assert dedup_by_url.main(args) == 0
    assert json.loads(capsys.readouterr().out)["skipped_multi_user_actioned"] == 1

    proposal = {"ridge-2026": {"cfp_url": "https://lantern-ridge.example/new", "status": "open"}}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(proposal)))
    assert dedup_by_url.main([*args, "--lookup-working-set"]) == 0
    prepared = json.loads(capsys.readouterr().out)
    assert prepared["ambiguous_urls"] == {"lantern-ridge.example/cfp": sorted(retained)}
    assert prepared["entries"] == {}

    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(prepared["entries"])))
    assert commit_state.main(["--state", str(state)]) == 0
    assert json.loads(capsys.readouterr().out)["written"] == 0
    assert json.loads(state.read_text()) == retained

    monkeypatch.setattr("sys.stdin", io.StringIO("{}"))
    assert dedup_by_url.main([*args, "--lookup-working-set"]) == 0
    assert json.loads(capsys.readouterr().out)["ambiguous_urls"] == prepared["ambiguous_urls"]


def test_step_8_reports_and_excludes_duplicate_added_after_lookup(
    dedup_by_url, commit_state, stamp_schema_version, state, monkeypatch, capsys
):
    shared_url = "https://sessionize.com/ridge-2027"
    legacy = {"cfp_url": f"{shared_url}/?source=feed", "status": "sent", "schema_version": 1}
    unrelated = {"status": "open", "schema_version": 1}
    state.write_text(json.dumps({"ridge-2026": legacy, "mountain-pass": unrelated}))
    dedup_args = ["--state-path", str(state)]
    write_args = ["--state", str(state)]

    assert dedup_by_url.main(dedup_args) == 0
    assert json.loads(capsys.readouterr().out)["skipped_multi_user_actioned"] == 0
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"mountain-pass": unrelated})))
    assert dedup_by_url.main([*dedup_args, "--lookup-working-set"]) == 0
    prepared = json.loads(capsys.readouterr().out)
    assert prepared["ambiguous_urls"] == {}

    # The confirmation writer commits after the discovery snapshot.
    confirmation = {
        "cfp_url": shared_url,
        "status": "sent",
        "user_actioned": True,
        "submitted_talks": ["Maps of the Moss"],
    }
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"ridge-2027": confirmation})))
    assert commit_state.main([*write_args, "--submission-confirmed"]) == 0
    confirmed = json.loads(state.read_text())["ridge-2027"]
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(prepared["entries"])))
    assert commit_state.main(write_args) == 0
    capsys.readouterr()

    assert dedup_by_url.main(dedup_args) == 0
    captured = capsys.readouterr()
    post_write = json.loads(captured.out)
    assert post_write["slugs_dropped"] == 0
    assert post_write["skipped_multi_user_actioned"] == 1
    assert "sessionize.com/ridge-2027" in captured.err and "manual review needed" in captured.err
    ambiguous_urls = prepared["ambiguous_urls"]
    for url, slugs in post_write["ambiguous_urls"].items():
        ambiguous_urls[url] = sorted(set(ambiguous_urls.get(url, [])) | set(slugs))
    report = {"ambiguous_urls": ambiguous_urls}
    assert report == {"ambiguous_urls": {"sessionize.com/ridge-2027": ["ridge-2026", "ridge-2027"]}}
    excluded = [
        f"--exclude-slug={slug}" for slugs in report["ambiguous_urls"].values() for slug in slugs
    ]
    assert stamp_schema_version.main([*write_args, *excluded]) == 0
    assert json.loads(capsys.readouterr().out)["stamped"] == 1
    assert json.loads(state.read_text()) == {
        "ridge-2026": legacy,
        "ridge-2027": confirmed,
        "mountain-pass": {**unrelated, "schema_version": 2},
    }


def test_schema_contract_requires_readers_first():
    contract = Path(__file__).resolve().parents[1] / "skills/check-cfps/state-schema.md"
    text = " ".join(contract.read_text().split())
    assert (
        "Readers accepting both versions 1 and 2 must be deployed before the writer "
        "switches to version 2" in text
    )
