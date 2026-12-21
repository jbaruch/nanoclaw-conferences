"""Tests for skills/check-cfps/scripts/verify-sessionize.py.

The driver collapses prepare -> per-slug live events fetch -> apply into one
step so the Sessionize round-trip can't be skipped by the agent
(jbaruch/nanoclaw-conferences#7), and writes the verification-evidence marker
the stamp gate reads (jbaruch/nanoclaw-conferences#8).

Contract under test (matches the host's universal API the tool used to call):
  - per-slug GET {base}/event?slug=..., X-API-KEY header, raw event normalized
    in-script via the ported normalizeSessionizeEvent.
  - a per-slug failure isolates to {slug, error} -> apply marks it
    verify_failed; it never sinks the rest of the cohort.
  - NO fabricated verdicts: a total outage makes every entry verify_failed,
    evidence shows nothing resolved, exit 0 (the verify_failed decisions are the
    product Step 8 persists).
  - empty Sessionize slug set: no call, slugs_expected=0.
  - missing SESSIONIZE_EVENT_API_KEY with slugs -> exit 1; malformed stdin -> 1.
"""

from __future__ import annotations

import email.message
import io
import json
import urllib.error
from datetime import UTC, datetime

import pytest

_BASE = "https://sessionize.com/api/universal"

# A raw Sessionize universal-event payload (the shape the API returns, pinned
# from the host's normalizeSessionizeEvent fixture). Far-future CFP end keeps
# cfp_open independent of the wall clock.
_RAW_OPEN_EVENT = {
    "name": "Devoxx Belgium 2026",
    "cfpDates": {
        "startUtc": "2026-01-01T00:00:00Z",
        "endUtc": "2999-12-31T23:59:59Z",
        "start": "2026-01-01",
        "end": "2999-12-31",
    },
    "eventDates": {"start": "2026-10-05", "end": "2026-10-09"},
    "location": {"full": "Antwerp, Belgium", "city": "Antwerp", "country": "Belgium"},
    "isOnline": False,
    "cfpLink": "https://sessionize.com/devoxx-be-2026",
}


class _FakeResponse:
    def __init__(self, body: object):
        self._body = json.dumps(body).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def read(self):
        return self._body


def _patch_fetch(monkeypatch, by_slug=None, raise_for=None, capture=None):
    """Patch the global urllib.request.urlopen. `by_slug` maps slug -> raw
    event body; `raise_for` maps slug -> exception to raise (per-slug failure);
    `capture` (list) collects (url, X-API-KEY) tuples."""
    by_slug = by_slug or {}
    raise_for = raise_for or {}

    def _fake_urlopen(request, timeout=None):
        url = request.full_url
        slug = url.split("slug=", 1)[1]
        if capture is not None:
            capture.append((url, request.headers.get("X-api-key")))
        if slug in raise_for:
            raise raise_for[slug]
        return _FakeResponse(by_slug.get(slug, _RAW_OPEN_EVENT))

    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)


def _entry(entry_id, slug, cohort="stored"):
    return {
        "id": entry_id,
        "cohort": cohort,
        "cfp_url": f"https://sessionize.com/{slug}",
        "source": "sessionize-speaker-api",
    }


def _evidence(run_dir):
    return json.loads((run_dir / "verify-evidence.json").read_text(encoding="utf-8"))


def _drive(module, entries, api_key, run_dir, base=_BASE):
    """drive() takes prepare()'s output; build it here so tests pass entries."""
    return module.drive(module.prepare(entries), base, api_key, run_dir)


# --- normalization port ----------------------------------------------------


def test_normalize_event_maps_nested_fields(verify_sessionize):
    module, _run_dir = verify_sessionize
    r = module.normalize_event(_RAW_OPEN_EVENT, "devoxx-be-2026")
    assert r["name"] == "Devoxx Belgium 2026"
    assert r["cfp_open"] is True
    assert r["cfp_end_local"] == "2999-12-31"
    assert r["conf_start"] == "2026-10-05"
    assert r["city"] == "Antwerp"
    assert r["is_online"] is False
    assert module.normalize_event({"isUserGroup": True}, "group")["is_user_group"] is True
    assert r["cfp_url"] == "https://sessionize.com/devoxx-be-2026"


def test_normalize_event_closed_and_sparse(verify_sessionize):
    module, _run_dir = verify_sessionize
    closed = module.normalize_event({"cfpDates": {"endUtc": "2000-01-01T00:00:00Z"}}, "old")
    assert closed["cfp_open"] is False
    sparse = module.normalize_event({}, "sparse")
    assert sparse["cfp_open"] is False
    assert sparse["city"] is None
    assert sparse["cfp_url"] == "https://sessionize.com/sparse/"


# --- live fetch + apply ----------------------------------------------------


def test_live_response_verifies_and_records_evidence(verify_sessionize, monkeypatch):
    module, run_dir = verify_sessionize
    captured: list = []
    _patch_fetch(monkeypatch, by_slug={"conf-a": _RAW_OPEN_EVENT}, capture=captured)

    out = _drive(module, [_entry("s1", "conf-a")], "event-key", run_dir)

    url, api_key_header = captured[0]
    assert url == f"{_BASE}/event?slug=conf-a"
    assert api_key_header == "event-key"
    (decision,) = out["decisions"]
    assert decision["action"] == "verified"
    assert decision["deadline"] == "2999-12-31"
    assert out["evidence"]["live_call"] is True
    assert out["evidence"]["verified"] == 1
    assert _evidence(run_dir)["verified"] == 1


def test_conflicting_new_candidate_cannot_inherit_verified_edition(verify_sessionize, monkeypatch):
    module, run_dir = verify_sessionize

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2024, 10, 1, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr(module, "datetime", FrozenDateTime)
    deadline_a = "2024-12-31"
    deadline_b = "2024-11-30"

    def edition(slug, deadline):
        return {
            "name": f"Synthetic {slug}",
            "cfpLink": f"https://sessionize.com/{slug}/",
            "cfpDates": {"endUtc": f"{deadline}T23:59:59Z", "end": deadline},
        }

    captured: list = []
    _patch_fetch(
        monkeypatch,
        by_slug={
            "edition-a": edition("edition-a", deadline_a),
            "edition-b": edition("edition-b", deadline_b),
        },
        capture=captured,
    )
    entries = [
        {**_entry("mismatched", "edition-b", cohort="new"), "slug": "edition-a"},
        {
            "id": "slug-only",
            "cohort": "new",
            "source": "sessionize-speaker-api",
            "slug": "edition-a",
        },
        {**_entry("stored", "edition-b"), "slug": "edition-a"},
    ]

    out = _drive(module, entries, "event-key", run_dir)

    assert sorted(url for url, _ in captured) == [
        f"{_BASE}/event?slug=edition-a",
        f"{_BASE}/event?slug=edition-b",
    ]
    decisions = {d["id"]: d for d in out["decisions"]}
    assert decisions["mismatched"] == {
        "id": "mismatched",
        "cohort": "new",
        "action": "verify_failed",
    }
    assert decisions["slug-only"]["action"] == "verified"
    assert decisions["slug-only"]["deadline"] == deadline_a
    assert decisions["stored"]["action"] == "verified"
    assert decisions["stored"]["deadline"] == deadline_b


def test_invalid_new_candidate_urls_fail_without_fetching(verify_sessionize, monkeypatch):
    module, run_dir = verify_sessionize
    captured: list = []
    _patch_fetch(monkeypatch, capture=captured)
    entries = [
        {
            **_entry(entry_id, "edition-a", cohort="new"),
            "slug": "edition-a",
            "cfp_url": cfp_url,
        }
        for entry_id, cfp_url in [
            ("malformed", "sessionize.com/edition-b"),
            ("foreign", "https://other.example/edition-a/"),
        ]
    ]

    out = _drive(module, entries, "event-key", run_dir)

    assert captured == []
    assert out["decisions"] == [
        {"id": entry["id"], "cohort": "new", "action": "verify_failed"} for entry in entries
    ]
    evidence = _evidence(run_dir)
    assert evidence["sessionize_total"] == evidence["verify_failed"] == 2
    assert evidence["slugs_expected"] == evidence["verified"] == 0
    assert evidence["live_call"] is False


def test_per_slug_failure_isolated_not_cohort_wide(verify_sessionize, monkeypatch):
    module, run_dir = verify_sessionize
    # conf-a fails; conf-b succeeds. The failure must not sink conf-b.
    _patch_fetch(
        monkeypatch,
        by_slug={"conf-b": _RAW_OPEN_EVENT},
        raise_for={"conf-a": ConnectionError("boom")},
    )

    out = _drive(module, [_entry("s1", "conf-a"), _entry("s2", "conf-b")], "event-key", run_dir)

    actions = {d["id"]: d["action"] for d in out["decisions"]}
    assert actions == {"s1": "verify_failed", "s2": "verified"}
    assert out["evidence"]["verified"] == 1
    assert out["evidence"]["verify_failed"] == 1


def test_total_outage_marks_all_verify_failed_never_fabricates(verify_sessionize, monkeypatch):
    module, run_dir = verify_sessionize
    _patch_fetch(monkeypatch, raise_for={"conf-a": OSError("down"), "conf-b": OSError("down")})

    out = _drive(module, [_entry("s1", "conf-a"), _entry("s2", "conf-b")], "event-key", run_dir)

    assert [d["action"] for d in out["decisions"]] == ["verify_failed", "verify_failed"]
    # Nothing resolved from a live response -> the stamp gate will refuse.
    ev = out["evidence"]
    assert ev["verified"] == 0 and ev["dismissed"] == 0 and ev["dropped"] == 0
    assert ev["verify_failed"] == 2


def _http_error(slug: str, code: int, reason: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        f"{_BASE}/event?slug={slug}", code, reason, email.message.Message(), None
    )


def test_fetch_one_404_returns_removed_signal(verify_sessionize, monkeypatch):
    # A universal-API 404 means the event page was taken down: fetch surfaces a
    # distinct terminal `removed` signal, NOT a transient {slug, error}
    # (jbaruch/nanoclaw-conferences#66).
    module, _run_dir = verify_sessionize
    _patch_fetch(monkeypatch, raise_for={"gone": _http_error("gone", 404, "Not Found")})

    assert module.fetch_one(_BASE, "event-key", "gone") == {"slug": "gone", "removed": True}


def test_fetch_one_non_404_http_error_stays_transient_error(verify_sessionize, monkeypatch):
    # Any non-404 HTTP status is a transient failure (the event is not proven
    # gone) -> {slug, error}, never a `removed` dismissal.
    module, _run_dir = verify_sessionize
    _patch_fetch(monkeypatch, raise_for={"blip": _http_error("blip", 500, "Server Error")})

    result = module.fetch_one(_BASE, "event-key", "blip")
    assert result["slug"] == "blip"
    assert "error" in result and "removed" not in result


def test_removed_event_dismisses_stored_and_counts_as_resolved(verify_sessionize, monkeypatch):
    # End-to-end: a 404 stored row is dismissed "REMOVED" and leaves the verify
    # cohort. A dismissal is a live resolution, so evidence counts it under
    # `dismissed` (which the stamp gate reads as work resolved this run), never
    # `verify_failed`.
    module, run_dir = verify_sessionize
    _patch_fetch(monkeypatch, raise_for={"gone-conf": _http_error("gone-conf", 404, "Not Found")})

    out = _drive(module, [_entry("s1", "gone-conf")], "event-key", run_dir)

    (decision,) = out["decisions"]
    assert decision["action"] == "dismiss"
    assert "REMOVED" in decision["bot_notes"]
    ev = out["evidence"]
    assert ev["dismissed"] == 1 and ev["verify_failed"] == 0
    assert ev["live_call"] is True
    assert _evidence(run_dir)["dismissed"] == 1


def test_removed_event_404_drops_new_candidate(verify_sessionize, monkeypatch):
    module, run_dir = verify_sessionize
    _patch_fetch(monkeypatch, raise_for={"gone-conf": _http_error("gone-conf", 404, "Not Found")})

    out = _drive(module, [_entry("n1", "gone-conf", cohort="new")], "event-key", run_dir)

    assert out["decisions"][0]["action"] == "drop"
    assert out["evidence"]["dropped"] == 1


def test_non_404_http_error_end_to_end_is_verify_failed(verify_sessionize, monkeypatch):
    module, run_dir = verify_sessionize
    _patch_fetch(monkeypatch, raise_for={"blip": _http_error("blip", 503, "Service Unavailable")})

    out = _drive(module, [_entry("s1", "blip")], "event-key", run_dir)

    assert out["decisions"][0]["action"] == "verify_failed"
    assert out["evidence"]["verify_failed"] == 1 and out["evidence"]["dismissed"] == 0


def test_non_object_response_is_verify_failed(verify_sessionize, monkeypatch):
    module, run_dir = verify_sessionize
    _patch_fetch(monkeypatch, by_slug={"conf-a": ["not", "an", "object"]})

    out = _drive(module, [_entry("s1", "conf-a")], "event-key", run_dir)

    assert out["decisions"][0]["action"] == "verify_failed"


def test_empty_slug_set_makes_no_call(verify_sessionize, monkeypatch):
    module, run_dir = verify_sessionize

    def _boom(request, timeout=None):
        raise AssertionError("no events call should happen with an empty slug set")

    monkeypatch.setattr("urllib.request.urlopen", _boom)

    entry = {
        "id": "d1",
        "cohort": "stored",
        "cfp_url": "https://developers.events/x",
        "source": "developers.events",
    }
    out = _drive(module, [entry], "", run_dir)

    assert out["evidence"]["slugs_expected"] == 0
    assert out["evidence"]["sessionize_total"] == 0
    assert out["evidence"]["live_call"] is False
    assert out["non_sessionize"] == ["d1"]


def test_unverifiable_sessionize_entry_counts_in_cohort(verify_sessionize, monkeypatch):
    # A Sessionize-sourced entry whose cfp_url has no scheme/netloc yields no
    # derivable slug -> prep.unverifiable -> verify_failed, with slugs_expected
    # == 0. sessionize_total must still count it so the stamp gate does NOT read
    # the run as "nothing to verify" (jbaruch/nanoclaw-conferences#8, stateful-artifacts).
    module, run_dir = verify_sessionize

    def _boom(request, timeout=None):
        raise AssertionError("no events call: an unverifiable entry has no slug to fetch")

    monkeypatch.setattr("urllib.request.urlopen", _boom)

    entry = {
        "id": "u1",
        "cohort": "stored",
        "source": "sessionize-speaker-api",
        "cfp_url": "not-a-url",
    }
    out = _drive(module, [entry], "event-key", run_dir)

    assert out["decisions"][0]["action"] == "verify_failed"
    ev = out["evidence"]
    assert ev["slugs_expected"] == 0
    assert ev["sessionize_total"] == 1
    assert ev["verify_failed"] == 1
    assert _evidence(run_dir)["sessionize_total"] == 1


# --- main() I/O + config ---------------------------------------------------


def test_main_missing_key_with_slugs_exits_1(verify_sessionize, monkeypatch, capsys):
    module, _run_dir = verify_sessionize
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps([_entry("s1", "conf-a")])))

    code = module.main([])

    assert code == 1
    assert "SESSIONIZE_EVENT_API_KEY" in capsys.readouterr().err


def test_main_malformed_stdin_exits_1(verify_sessionize, monkeypatch, capsys):
    module, _run_dir = verify_sessionize
    monkeypatch.setattr("sys.stdin", io.StringIO("{not json"))

    code = module.main([])

    assert code == 1
    assert "not valid JSON" in capsys.readouterr().err


@pytest.mark.parametrize(
    "stdin,needle",
    [
        ('"a string"', "expected a JSON array"),
        ("[1]", "every entry must be an object"),
        ('[{"cohort": "stored"}]', "non-empty string `id`"),
        ('[{"id": "x", "cohort": "bogus"}]', '`cohort` of "new" or "stored"'),
    ],
)
def test_main_rejects_malformed_entries(verify_sessionize, monkeypatch, capsys, stdin, needle):
    module, _run_dir = verify_sessionize
    monkeypatch.setattr("sys.stdin", io.StringIO(stdin))

    code = module.main([])

    assert code == 1
    assert needle in capsys.readouterr().err


def test_main_happy_path_writes_evidence_and_stdout(verify_sessionize, monkeypatch, capsys):
    module, run_dir = verify_sessionize
    monkeypatch.setenv("SESSIONIZE_EVENT_API_KEY", "event-key")
    _patch_fetch(monkeypatch, by_slug={"conf-a": _RAW_OPEN_EVENT})
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps([_entry("s1", "conf-a")])))

    code = module.main([])
    out = json.loads(capsys.readouterr().out)

    assert code == 0
    assert out["evidence"]["verified"] == 1
    assert _evidence(run_dir)["verified"] == 1


@pytest.mark.parametrize("gap", ["missing local deadline", "conflicting city", "duplicate"])
def test_catalog_gap_keeps_detail_authoritative(verify_sessionize, monkeypatch, capsys, gap):
    verify, run_dir = verify_sessionize
    slug = "devoxx-be-2026"
    entry = _entry(slug, slug)
    raw = {
        **_RAW_OPEN_EVENT,
        "website": None,
        "organizer": None,
        "expensesCovered": {},
        "isUserGroup": False,
    }
    catalog_row = raw
    if gap == "missing local deadline":
        catalog_row = {**raw, "cfpDates": {"endUtc": _RAW_OPEN_EVENT["cfpDates"]["endUtc"]}}
    elif gap == "conflicting city":
        entry["city"] = "Other city"
    else:
        catalog_row = None
    run_dir.mkdir(exist_ok=True)
    (run_dir / "manifest.json").write_text(
        json.dumps({"run_date": "2026-12-21", "completed": ["catalog"]})
    )
    (run_dir / "catalog.json").write_text(
        json.dumps({"schema_version": 1, "events": {slug: catalog_row}})
    )
    monkeypatch.setattr(verify, "_today", lambda: "2026-12-21")
    monkeypatch.setattr(verify, "_cfp_open", lambda end: end == raw["cfpDates"]["endUtc"])
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps([entry])))
    monkeypatch.setenv("SESSIONIZE_EVENT_API_KEY", "fixture-key")
    calls = []
    _patch_fetch(monkeypatch, by_slug={slug: raw}, capture=calls)

    assert verify.main(["--run-dir", str(run_dir)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert [url for url, _ in calls] == [f"{_BASE}/event?slug={slug}"]
    assert out["decisions"][0]["action"] == "verified"
    assert out["decisions"][0]["event"]["city"] == "Antwerp"
