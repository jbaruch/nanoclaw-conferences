"""Observable relevance routes and bounded metadata retrieval, without a network."""

import importlib.util
import io
import json
import socket
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from email.message import Message
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/check-cfps/scripts"


@pytest.fixture
def gate(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(
        "cfp_relevance_test", SCRIPTS / "relevance-gate.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def distribution(kind="core", chance=0.99):
    values = {key: 0.0 for key in ("core", "adjacent", "off_topic", "not_dev", "unknown")}
    values[kind] = chance
    values["adjacent" if kind == "core" else "core"] = 1 - chance
    return values


def answer(fit, kind="core", chance=0.99):
    return {
        "fit": {"type": "noul", "noul": fit},
        "kind": {
            "type": "choice",
            "choice": kind,
            "confidence": 0.0,
            "probabilities": distribution(kind, chance),
        },
    }


@pytest.mark.parametrize(
    "fit,kind,chance,verdict",
    [
        (0.95, "core", 0.99, "open"),
        (0.90, "adjacent", 0.8, "open"),
        (0.20, "core", 0.99, "dismiss"),
        (0.90, "off_topic", 0.99, "dismiss"),
        (0.90, "not_dev", 0.99, "dismiss"),
        (0.60, "core", 0.99, "model"),
        (0.90, "unknown", 0.99, "model"),
        (0.90, "off_topic", 0.50, "model"),
        (0.83, "core", 0.46, "model"),
    ],
)
def test_routes_use_fit_kind_and_uncertainty(gate, fit, kind, chance, verdict):
    assert gate.route(fit, distribution(kind, chance)) == verdict


def test_state_has_live_profile_and_evidence_without_prior_verdict_or_expenses(gate):
    asked = []

    def ask(state):
        asked.append(state)
        return answer(0.95)

    result = gate.score(
        {
            "slug": "conf",
            "name": "Conference",
            "description": "Java tracks",
            "tags": ["JVM"],
            "organizer": {"name": "Community"},
            "is_user_group": False,
            "expenses_covered": {"travel": False},
            "bot_notes": "Previously relevant",
        },
        "Current speaker topics",
        "Local criteria",
        ask=ask,
        fetch=lambda url: {"description": "Professional developer conference", "warning": ""},
    )
    state = asked[0]
    assert len(asked) == 1
    assert state["speaker_profile"] == "Current speaker topics"
    assert state["candidate"]["website_description"] == "Professional developer conference"
    assert state["candidate"]["description"] == "Java tracks"
    assert "expenses_covered" not in state["candidate"]
    assert "bot_notes" not in state["candidate"]
    assert result["verdict"] == "open"


@pytest.mark.parametrize(
    "record",
    [
        {"slug": "mine", "user_actioned": True},
        {"slug": "geo", "status": "dismissed", "bot_notes": "Auto-dismissed: Geo: Peru"},
    ],
)
def test_preserved_rows_never_fetch_or_classify(gate, record):
    def forbidden(*args, **kwargs):
        pytest.fail("preserved row reached the network")

    assert (
        gate.score(record, "profile", "criteria", ask=forbidden, fetch=forbidden)["verdict"]
        == "preserve"
    )


def test_one_rejected_candidate_does_not_stop_other_asks(gate):
    asked = []

    def ask(state, *args, **kwargs):
        asked.append(state["candidate"]["name"])
        if len(asked) == 2:
            raise gate.JevUnavailable("TypeSafe HTTP 400")
        return answer(0.95)

    results = [
        gate.score(
            {"slug": str(i), "name": str(i)},
            "profile",
            "criteria",
            ask=ask,
            fetch=lambda url: {"description": "", "warning": "no website"},
        )
        for i in range(4)
    ]
    assert asked == ["0", "1", "2", "3"]
    assert [row["verdict"] for row in results] == ["open", "model", "open", "open"]


def test_missing_profile_is_a_reported_failure(gate, tmp_path, capsys):
    assert gate.main(["--profile", str(tmp_path / "missing")]) == 1
    out = capsys.readouterr()
    assert out.out == "" and "use Sonnet" in out.err


def test_cli_processes_the_whole_cohort_in_order(gate, tmp_path, monkeypatch, capsys):
    profile = tmp_path / "profile.md"
    profile.write_text("Current profile")
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps([{"slug": str(i)} for i in range(51)])))
    monkeypatch.setattr(gate.relevance_shadow, "DIRECTORY", tmp_path / "shadow")
    monkeypatch.setattr(
        gate, "score", lambda row, *args, **kwargs: {"slug": row["slug"], "verdict": "model"}
    )
    assert gate.main(["--profile", str(profile), "--criteria", str(profile)]) == 0
    assert [row["slug"] for row in json.loads(capsys.readouterr().out)] == [
        str(i) for i in range(51)
    ]


def test_metadata_child_has_an_absolute_deadline(gate, monkeypatch):
    calls = []

    def timeout(*args, **kwargs):
        calls.append(kwargs)
        raise subprocess.TimeoutExpired("metadata child", kwargs["timeout"])

    monkeypatch.setattr(gate.subprocess, "run", timeout)
    assert gate.metadata("https://conference.example")["warning"] == "website metadata unavailable"
    assert calls[0]["timeout"] == 15


def test_meta_parser_uses_description_then_open_graph_and_decodes_entities(gate):
    parser = gate.website_meta.DescriptionParser()
    parser.feed(
        '<script>irrelevant</script><meta property="og:description" content="Fallback">'
        '<META NAME="DESCRIPTION" content="Java &amp; AI   conference">'
    )
    assert parser.description() == "Java & AI conference"
    fallback = gate.website_meta.DescriptionParser()
    fallback.feed('<meta property="og:description" content="Only description">')
    assert fallback.description() == "Only description"


@pytest.mark.parametrize(
    "url", ["file:///etc/passwd", "https://a:b@example.org", "http://example.org:10256"]
)
def test_meta_rejects_credentials_schemes_and_internal_ports_before_dns(gate, monkeypatch, url):
    monkeypatch.setattr(
        gate.website_meta.socket, "getaddrinfo", lambda *a, **k: pytest.fail("DNS called")
    )
    with pytest.raises(ValueError):
        gate.website_meta.public_target(url)


@pytest.mark.parametrize(
    "address", ["127.0.0.1", "192.168.1.2", "169.254.169.254", "::1", "fc00::1"]
)
def test_meta_rejects_nonpublic_dns_results(gate, monkeypatch, address):
    monkeypatch.setattr(
        gate.website_meta.socket,
        "getaddrinfo",
        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))],
    )
    with pytest.raises(ValueError, match="nonpublic"):
        gate.website_meta.public_target("https://conference.example")


def fake_website(gate, monkeypatch, replies):
    connections, pins = [], []
    monkeypatch.setattr(
        gate.website_meta.socket,
        "getaddrinfo",
        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 80))],
    )
    monkeypatch.setattr(
        gate.website_meta.socket, "create_connection", lambda target, **kwargs: pins.append(target)
    )

    class Response:
        def __init__(self, status, body, location=None):
            self.status, self.body, self.location = status, body, location
            self.headers = Message()
            self.headers["Content-Type"] = "text/html; charset=utf-8"

        def getheader(self, name):
            return self.location

        def read(self, count):
            assert count == gate.website_meta.MAX_BYTES + 1
            return self.body[:count]

    class Connection:
        def __init__(self, host, port, **kwargs):
            connections.append(self)
            self.closed = False

        def request(self, *args, **kwargs):
            pass

        def getresponse(self):
            return Response(*replies.pop(0))

        def close(self):
            self.closed = True

    monkeypatch.setattr(gate.website_meta.http.client, "HTTPConnection", Connection)
    return connections, pins


def test_website_uses_pinned_public_address_and_reads_a_bounded_preview(gate, monkeypatch):
    body = b'<meta name="description" content="Java conference">' + b" " * 300_000
    connections, pins = fake_website(gate, monkeypatch, [(200, body)])
    result = gate.website_meta.fetch_description("http://conference.example")
    assert result["description"] == "Java conference"
    assert result["warning"] == "website preview limited to 256 KiB"
    assert pins == [("93.184.215.14", 80)]
    assert all(conn.closed for conn in connections)


def test_website_returns_topics_without_a_meta_description(gate, monkeypatch):
    body = b"""
    <title>Event CFP</title>
    <nav><p>Navigation noise</p></nav>
    <main><h1>Topics</h1><ul><li>Data pipelines and <strong>stream processing</strong></li>
    </ul></main>
    <script>scriptNoise()</script>
    """
    fake_website(gate, monkeypatch, [(200, body)])
    result = gate.website_meta.fetch_description("http://conference.example")
    assert "Data pipelines and stream processing" in result["description"]
    assert "Navigation noise" not in result["description"]
    assert "scriptNoise" not in result["description"]


def test_redirects_are_revalidated_and_stop_before_private_connections(gate, monkeypatch):
    connections, pins = fake_website(gate, monkeypatch, [(302, b"", "http://127.0.0.1")])
    original = gate.website_meta.public_target

    def target(url):
        if "127.0.0.1" in url:
            raise ValueError("nonpublic destination")
        return original(url)

    monkeypatch.setattr(gate.website_meta, "public_target", target)
    assert gate.website_meta.fetch_description("http://conference.example")["description"] == ""
    assert len(pins) == 1 and connections[0].closed


def fake_jev(gate, monkeypatch, body):
    calls = []
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")

    class Response(io.BytesIO):
        pass

    class Opener:
        def open(self, request, timeout):
            calls.append((request, timeout))
            return Response(body)

    monkeypatch.setattr(gate.urllib.request, "build_opener", lambda *args: Opener())
    return calls


def test_one_http_request_asks_both_questions_and_reads_the_environment(gate, monkeypatch):
    raw = json.dumps({"model": gate.MODEL, "answers": answer(0.95)}).encode()
    calls = fake_jev(gate, monkeypatch, raw)
    assert gate.ask_jev({"candidate": {"name": "Conference"}})["fit"]["noul"] == 0.95
    assert len(calls) == 1
    request, timeout = calls[0]
    assert request.get_header("Authorization") == "Bearer test-key"
    questions = json.loads(request.data)["questions"]
    assert questions["fit"]["type"] == "noul"
    assert questions["kind"]["type"] == "choice"
    assert b"test-key" not in request.data
    assert timeout == 30


@pytest.mark.parametrize("body", [b"not JSON", b"[" * 2000, b'{"model":"other"}'])
def test_malformed_or_deep_json_becomes_a_safe_fallback(gate, monkeypatch, body):
    fake_jev(gate, monkeypatch, body)
    with pytest.raises(gate.JevUnavailable) as exc:
        gate.ask_jev({})
    assert "test-key" not in str(exc.value)


def test_missing_environment_key_never_starts_a_request(gate, monkeypatch):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    monkeypatch.setattr(gate.urllib.request, "build_opener", lambda *a: pytest.fail("network"))
    with pytest.raises(gate.JevUnavailable, match="set TYPESAFE_API_KEY"):
        gate.ask_jev({})


def test_truncated_network_response_becomes_a_model_fallback(gate, monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")

    class Opener:
        def open(self, *args, **kwargs):
            raise gate.http.client.IncompleteRead(b"private truncated response")

    monkeypatch.setattr(gate.urllib.request, "build_opener", lambda *args: Opener())
    with pytest.raises(gate.JevUnavailable, match="cannot reach TypeSafe"):
        gate.ask_jev({})


@pytest.mark.parametrize("status", [302, 400, 401, 413, 422, 429, 500])
def test_http_errors_never_read_or_echo_the_body_or_retry(gate, monkeypatch, status):
    calls = []
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")

    class PrivateBody(io.BytesIO):
        def read(self, *args):
            pytest.fail("read provider error body")

    class Opener:
        def open(self, *args, **kwargs):
            calls.append(1)
            raise gate.urllib.error.HTTPError(
                gate.ENDPOINT, status, "private text", {}, PrivateBody()
            )

    monkeypatch.setattr(gate.urllib.request, "build_opener", lambda *args: Opener())
    with pytest.raises(gate.JevUnavailable) as error:
        gate.ask_jev({})
    assert str(error.value) == f"TypeSafe HTTP {status}" and len(calls) == 1


def test_provider_label_and_confidence_do_not_decide_the_route(gate):
    response = answer(0.95)
    response["kind"].update(choice="not_dev", confidence=1.0)
    result = gate.score(
        {"slug": "conf"},
        "profile",
        "criteria",
        ask=lambda state: response,
        fetch=lambda url: {"description": "", "warning": ""},
    )
    assert result["verdict"] == "open" and result["kind"] == "core"
    assert result["probabilities"] == distribution()


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"core": 1},
        {"core": 0.4, "adjacent": 0.1, "off_topic": 0.1, "not_dev": 0.1, "unknown": 0.1},
    ],
)
def test_incomplete_or_indeterminate_distributions_go_to_the_model(gate, values):
    response = answer(0.95)
    response["kind"]["probabilities"] = values
    result = gate.score(
        {"slug": "conf"},
        "profile",
        "criteria",
        ask=lambda state: response,
        fetch=lambda url: {"description": "", "warning": ""},
    )
    assert result["verdict"] == "model"


def test_documented_rounded_distribution_is_usable(gate):
    values = {"core": 0.9, "adjacent": 0.06, "off_topic": 0.03, "not_dev": 0.01, "unknown": 0.01}
    assert gate.route(0.95, values) == "open"


@pytest.mark.parametrize(
    "fit,kind,chance,active,verdict,marked",
    [
        (0.35, "core", 0.99, True, "model", True),
        (0.20, "off_topic", 0.79, True, "model", True),
        (0.20, "off_topic", 0.80, True, "dismiss", False),
        (0.20, "core", 0.99, False, "dismiss", False),
        (0.36, "core", 0.99, True, "model", False),
        (0.20, "unknown", 0.99, True, "model", False),
        (0.20, "off_topic", 0.50, True, "model", False),
        (0.95, "core", 0.99, True, "open", False),
        (float("nan"), "core", 0.99, True, "model", False),
    ],
)
def test_shadow_only_changes_low_fit_only_dismissals(
    gate, fit, kind, chance, active, verdict, marked
):
    result = gate.score(
        {"slug": "cfp"},
        "profile",
        "criteria",
        shadow_batch="a" * 32 if active else None,
        ask=lambda state: answer(fit, kind, chance),
    )
    assert result["verdict"] == verdict
    assert ("shadow" in result) == marked
    if marked:
        assert result["shadow"]["jev"] == "dismiss"
        assert not result["reason"].startswith("Dismissed:")


def test_window_persists_and_expires_at_seven_days(gate, tmp_path):
    shadow = gate.relevance_shadow
    start = datetime(2025, 12, 15, tzinfo=UTC)
    assert shadow.active(tmp_path, start)
    assert shadow.active(tmp_path, start + timedelta(days=7, microseconds=-1))
    assert not shadow.active(tmp_path, start + timedelta(days=7))
    assert json.loads((tmp_path / "start.json").read_text()) == {
        "schema_version": 1,
        "started_at": start.isoformat(),
    }


def test_legacy_window_migrates_without_restarting(gate, tmp_path):
    start = datetime(2025, 12, 15, tzinfo=UTC)
    path = tmp_path / "start.json"
    path.write_text(json.dumps(start.isoformat()))
    assert not gate.relevance_shadow.active(tmp_path, start + timedelta(days=8))
    assert json.loads(path.read_text()) == {"schema_version": 1, "started_at": start.isoformat()}


def test_broken_window_preserves_sonnet_and_other_routes(gate, tmp_path, monkeypatch, capsys):
    shadow_dir = tmp_path / "shadow"
    shadow_dir.mkdir()
    (shadow_dir / "start.json").write_text("{}")
    profile = tmp_path / "profile"
    profile.write_text("Profile and criteria")
    monkeypatch.setattr(gate.relevance_shadow, "DIRECTORY", shadow_dir)
    monkeypatch.setattr(gate, "ask_jev", lambda state: answer(0.2, state["candidate"]["name"]))
    candidates = [{"slug": name, "name": name} for name in ("core", "off_topic")]
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(candidates)))
    assert gate.main(["--profile", str(profile), "--criteria", str(profile)]) == 0
    result = capsys.readouterr()
    assert [row["verdict"] for row in json.loads(result.out)] == ["model", "dismiss"]
    assert "repair the shadow directory" in result.err


def test_record_and_read_only_report(gate, tmp_path, monkeypatch, capsys):
    shadow = gate.relevance_shadow
    directory = tmp_path / "shadow"
    args = ["--directory", str(directory)]
    assert shadow.main(["report", *args]) == 0
    assert json.loads(capsys.readouterr().out)["calibration"] == "confounded"
    assert not directory.exists()

    scores = [
        gate.score(
            {"slug": slug},
            "profile",
            "criteria",
            shadow_batch="a" * 32,
            ask=lambda state: answer(0.2),
        )
        for slug in ("one", "two", "three", "four", "five")
    ]
    scores.append({"slug": "other", "verdict": "open"})
    payload = {
        "scores": scores,
        "sonnet": {"one": "dismiss", "two": "open", "three": "uncertain", "five": "dismiss"},
    }
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    assert shadow.main(["record", *args]) == 0
    assert json.loads(capsys.readouterr().out) == {"recorded": 5}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    assert shadow.main(["record", *args]) == 0
    assert json.loads(capsys.readouterr().out) == {"recorded": 5}
    before = {path.name: path.read_bytes() for path in directory.iterdir()}
    assert len(before) == 1
    rows = json.loads(next(iter(before.values())))
    assert rows[0] == {
        "event": shadow.EVENT,
        "schema_version": 1,
        "slug": "one",
        "model": gate.MODEL,
        "jev": "dismiss",
        "sonnet": "dismiss",
    }
    assert shadow.main(["report", *args]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["sonnet_dispositions"] == {"dismiss": 2, "open": 1, "uncertain": 1, "missing": 1}
    assert result["calibration"] == "confounded"
    assert "Interactive Sonnet" in result["calibration_reason"]
    assert "agreement_rate" not in result
    assert {path.name: path.read_bytes() for path in directory.iterdir()} == before


def test_shadow_cli_reports_invalid_inputs_and_storage_failure(gate, tmp_path, monkeypatch, capsys):
    shadow = gate.relevance_shadow
    monkeypatch.setattr("sys.stdin", io.StringIO('{"scores":[],"sonnet":{"extra":"open"}}'))
    assert shadow.main(["record", "--directory", str(tmp_path)]) == 2
    assert not list(tmp_path.iterdir())
    batch = tmp_path / "batch-invalid.json"
    batch.write_text("[{}]")
    assert shadow.main(["report", "--directory", str(tmp_path)]) == 2
    assert shadow.main(["report", "--directory", str(batch)]) == 1
    result = capsys.readouterr()
    assert not result.out
    assert "invalid record data" in result.err
    assert "invalid report data" in result.err
    assert "check the shadow directory" in result.err


def test_complete_evidence_reaches_jev_and_sonnet(gate):
    calls = []
    candidate = {
        "slug": "edition",
        "name": "Conference",
        "website": "https://example.org",
        "cfp_url": "https://example.org/cfp",
        "description": "Official event description",
        "cfp_tracks": ["Java", "Developer tooling"],
        "audience": "Professional software engineers",
        "delivery_format": "Hybrid with on-site talks",
        "tags": ["JVM"],
        "organizer": {"name": "Association"},
        "source": "sessionize-speaker-api",
    }

    def fetch(url):
        calls.append(url)
        return {"description": f"Current edition text from {url}", "warning": ""}

    def ask(state):
        assert state["candidate"]["cfp_text"].endswith("/cfp")
        for key in ("cfp_tracks", "audience", "delivery_format", "source", "cfp_url"):
            assert state["candidate"][key] == candidate[key]
        assert state["evidence_status"]["truncated"] == []
        return answer(0.6)

    result = gate.score(candidate, "Full profile", "Full criteria", fetch=fetch, ask=ask)
    assert calls == [candidate["website"], candidate["cfp_url"]]
    assert result["verdict"] == "model"
    assert result["evidence"]["cfp_tracks"] == ["Java", "Developer tooling"]


def test_missing_evidence_is_reported_without_inferring_a_negative(gate):
    unavailable = {"description": "", "warning": "website metadata unavailable"}
    state = gate.build_evidence({"name": "Edition", "is_online": False}, "p", "c", unavailable, {})
    assert state["candidate"] == {"name": "Edition", "is_online": False}
    assert set(
        ("cfp_tracks", "audience", "delivery_format", "website_description", "cfp_text")
    ) <= (set(state["evidence_status"]["missing"]))
    assert state["evidence_status"]["website_warning"] == unavailable["warning"]


@pytest.mark.parametrize("shadow_batch", [None, "a" * 32])
@pytest.mark.parametrize(
    "failed_page,missing_field",
    [("website", "website_description"), ("cfp", "cfp_text")],
)
def test_failed_page_fetch_routes_a_jev_dismissal_to_sonnet(
    gate, shadow_batch, failed_page, missing_field
):
    pages = {"website": "https://example.org", "cfp": "https://example.org/cfp"}
    warning = "website HTTP 503"

    def fetch(url):
        if url == pages[failed_page]:
            return {"description": "", "warning": warning}
        return {"description": "Current edition preview", "warning": ""}

    result = gate.score(
        {"slug": "edition", "website": pages["website"], "cfp_url": pages["cfp"]},
        "profile",
        "criteria",
        ask=lambda _: answer(0.6, "off_topic", 0.95),
        fetch=fetch,
        shadow_batch=shadow_batch,
    )
    assert result["verdict"] == "model"
    assert result["decision_reason"] == "page metadata unavailable; review required"
    assert result["metadata_warning"] == warning
    assert result["evidence_status"][f"{failed_page}_warning"] == warning
    assert missing_field in result["evidence_status"]["missing"]
    available_field = "cfp_text" if failed_page == "website" else "website_description"
    assert result["evidence"][available_field] == "Current edition preview"
    assert "shadow" not in result


def test_evidence_preserves_required_fields_and_reports_incomplete_pages(gate):
    long_text = "🤖" * 10_000
    candidate = {"description": long_text, "cfp_tracks": [long_text]}
    state = gate.build_evidence(
        candidate,
        long_text,
        long_text,
        {"description": long_text},
        {"description": long_text, "truncated": True},
    )
    assert state["candidate"] == {
        **candidate,
        "website_description": long_text,
        "cfp_text": long_text,
    }
    assert state["speaker_profile"] == state["relevance_criteria"] == long_text
    assert state["evidence_status"]["truncated"] == ["cfp_text"]


@pytest.mark.parametrize(
    "values,kind,verdict,reason",
    [
        ((0.85, 0.05, 0.1), "core", "open", "routing band met"),
        ((0.35, 0.65, 0.0), "adjacent", "dismiss", "routing band met"),
        ((0.05, 0.15, 0.80), "off_topic", "model", "fit unsure or tied"),
        ((0.1, 0.45, 0.45), "core", "model", "fit unsure or tied"),
        ((0.1, 0.5, 0.4), "core", "model", "insufficient poor-fit confidence"),
        ((0.85, 0.1, 0.05), "unknown", "model", "audience unsure or tied"),
        ((0.35, 0.55, 0.1), "not_dev", "dismiss", "routing band met"),
        ((0.35, 0.35, 0.35), "core", "model", "invalid fit distribution"),
    ],
)
def test_proposed_choice_fit_routes_for_replay(gate, values, kind, verdict, reason):
    response = answer(values[0], kind)
    response["fit"] = {
        "type": "choice",
        "probabilities": dict(zip(("fit", "poor_fit", "unsure"), values, strict=True)),
    }
    if reason == "invalid fit distribution":
        with pytest.raises(gate.JevUnavailable, match=reason):
            gate.evaluate_answers(response, legacy=False)
    else:
        result = gate.evaluate_answers(response, legacy=False)
        assert result["verdict"] == verdict
        assert result["decision_reason"] == reason


@pytest.mark.parametrize("same_url", [False, True])
@pytest.mark.parametrize("kind", ["core", "off_topic"])
def test_truncated_official_preview_routes_to_sonnet(gate, same_url, kind):
    cfp_url = "https://example.org/cfp"
    candidate = {
        "slug": "edition",
        "website": cfp_url if same_url else "https://example.org",
        "cfp_url": cfp_url,
        "tags": ["j" * 4090],
        "organizer": "o" * 4090,
        "description": "d" * 4090,
    }
    field = "website_description" if same_url else "cfp_text"

    def fetch(url):
        return {
            "description": "In-person JVM track" if url == cfp_url else "Home page",
            "truncated": url == cfp_url,
        }

    def ask(state):
        assert state["candidate"][field] == "In-person JVM track"
        return answer(0.2, kind)

    result = gate.score(candidate, "p", "c", ask=ask, fetch=fetch, shadow_batch="a" * 32)
    assert result["evidence"][field] == "In-person JVM track"
    assert result["evidence_status"]["truncated"] == [field]
    assert result["verdict"] == "model"
    assert "truncated evidence" in result["reason"]
    assert "shadow" not in result


def test_live_gate_falls_back_on_unapproved_choice_answer(gate):
    response = answer(0.2)
    response["fit"] = {
        "type": "choice",
        "probabilities": {"fit": 0.2, "poor_fit": 0.8, "unsure": 0},
    }
    result = gate.score({"slug": "edition"}, "p", "c", ask=lambda _: response)
    assert result["verdict"] == "model"
    assert "wrong question types" in result["reason"]


def test_cfp_url_used_once_when_it_is_the_only_page(gate):
    calls = []

    def fetch(url):
        calls.append(url)
        return {"description": "In-person JVM track", "warning": ""}

    url = "https://example.org/cfp"
    result = gate.score(
        {"slug": "edition", "cfp_url": url}, "p", "c", ask=lambda _: answer(0.9), fetch=fetch
    )
    assert calls == [url]
    assert result["evidence"]["website_description"] == "In-person JVM track"


@pytest.mark.parametrize("length", [5_487, 200_000])
def test_large_page_reaches_jev_and_keeps_dismissal(gate, monkeypatch, length):
    page_text = "JVM topics " + "a" * length
    body = f"<p>{page_text}</p>".encode()
    fake_website(gate, monkeypatch, [(200, body)])
    preview = gate.website_meta.fetch_description("http://conference.example")
    raw = json.dumps({"model": gate.MODEL, "answers": answer(0.2, "off_topic")}).encode()
    calls = fake_jev(gate, monkeypatch, raw)
    result = gate.score({"slug": "edition"}, "p", "c", fetch=lambda _: preview)
    assert result["verdict"] == "dismiss"
    assert result["evidence_status"]["truncated"] == []
    [(request, _)] = calls
    assert request.get_header("Typesafe-danger-zone-long-context") == "true"
    assert json.loads(request.data)["state"]["candidate"]["website_description"] == page_text


def test_budget_applies_to_the_total_utf8_request(gate, monkeypatch):
    raw = json.dumps({"model": gate.MODEL, "answers": answer(0.9)}).encode()
    calls = fake_jev(gate, monkeypatch, raw)
    candidate = {"slug": "edition", "description": "a", "audience": "🤖" * 30_000}
    assert gate.score(candidate, "p", "c")["verdict"] == "open"
    [(request, _)] = calls
    candidate["description"] = "a" * (gate.LONG_CONTEXT_REQUEST_BYTES - len(request.data) + 1)
    assert gate.score(candidate, "p", "c")["verdict"] == "open"
    assert len(calls[-1][0].data) == gate.LONG_CONTEXT_REQUEST_BYTES

    candidate["description"] += "a"
    result = gate.score(candidate, "p", "c")
    assert result["verdict"] == "model"
    assert "long-context byte budget" in result["reason"]
    assert result["evidence"]["description"] == candidate["description"]
    assert len(calls) == 2


def test_replay_collection_uses_long_context_for_both_questions(
    gate, monkeypatch, tmp_path, capsys
):
    replay = importlib.import_module("replay-relevance")
    raw = json.dumps({"model": gate.MODEL, "answers": answer(0.2)}).encode()
    calls = fake_jev(gate, monkeypatch, raw)
    state = {"candidate": {"description": "a" * 140_000}}
    path = tmp_path / "frozen.jsonl"
    path.write_text(json.dumps({"slug": "edition", "state": state}), encoding="utf-8")

    assert replay.main(["--collect", str(path)]) == 0
    for (request, _), questions in zip(
        calls, (gate.QUESTIONS, gate.PROPOSED_QUESTIONS), strict=True
    ):
        assert request.get_header("Typesafe-danger-zone-long-context") == "true"
        assert json.loads(request.data)["questions"] == questions
        assert json.loads(request.data)["state"] == state
    row = json.loads(capsys.readouterr().out)
    assert row["old_answers"] == row["new_answers"] == answer(0.2)


def test_replay_compares_recorded_responses_without_writes(tmp_path):
    path = tmp_path / "cases.jsonl"
    old = answer(0.2)
    new = answer(0.2)
    new["fit"] = {
        "type": "choice",
        "probabilities": {"fit": 0.2, "poor_fit": 0.1, "unsure": 0.7},
    }
    records = [
        {"slug": "flip", "old_answers": old, "new_answers": new},
        {"slug": "shadow", "old_answers": old, "new_answers": new, "shadow_active": True},
        {"slug": "errors", "old_answers": None, "new_answers": {}},
    ]
    original = "".join(json.dumps(record) + "\n" for record in records)
    path.write_text(original)
    result = subprocess.run(
        [sys.executable, "-B", str(SCRIPTS / "replay-relevance.py"), str(path)],
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    flip, shadowed, errors = map(json.loads, result.stdout.splitlines())
    assert flip["flipped"] and flip["old"]["verdict"] == "dismiss"
    assert flip["new"]["verdict"] == "model"
    assert flip["new"]["confidence"]["fit"] == 0.7
    assert not shadowed["flipped"]
    assert errors["old"]["reason"] == "unavailable" and errors["new"]["reason"] == "invalid"
    assert errors["old"]["confidence"] is None
    assert list(tmp_path.iterdir()) == [path] and path.read_text() == original


@pytest.mark.parametrize("invalid_side", ["old", "new"])
def test_replay_rejects_extra_answer_keys(gate, monkeypatch, tmp_path, invalid_side):
    old = answer(0.2)
    new = answer(0.2)
    new["fit"] = {
        "type": "choice",
        "probabilities": {"fit": 0.2, "poor_fit": 0.8, "unsure": 0.0},
    }
    answers = {"old": old, "new": new}
    answers[invalid_side]["unexpected"] = {"type": "noul", "noul": 0.5}

    calls = fake_jev(gate, monkeypatch, json.dumps({"model": gate.MODEL, "answers": old}).encode())
    live = gate.score({"slug": "edition"}, "p", "c")
    assert len(calls) == 1
    assert live["verdict"] == ("model" if invalid_side == "old" else "dismiss")

    path = tmp_path / "cases.jsonl"
    path.write_text(json.dumps({"slug": "edition", "old_answers": old, "new_answers": new}) + "\n")
    result = subprocess.run(
        [sys.executable, "-B", str(SCRIPTS / "replay-relevance.py"), str(path)],
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    replay = json.loads(result.stdout)
    assert replay["old"]["verdict"] == live["verdict"]
    assert replay[invalid_side] == {"verdict": "model", "confidence": None, "reason": "invalid"}
    assert replay["flipped"] is True


@pytest.mark.parametrize("shadow_active", [False, True])
@pytest.mark.parametrize(
    "evidence_truncated,page_unavailable", [(False, False), (True, False), (False, True)]
)
@pytest.mark.parametrize("proposed_abstains", [False, True])
def test_replay_matches_live_evidence_overrides(
    gate, tmp_path, shadow_active, evidence_truncated, page_unavailable, proposed_abstains
):
    old = answer(0.2, "off_topic", 0.95)
    new = answer(0.2, "off_topic", 0.95)
    new["fit"] = {
        "type": "choice",
        "probabilities": {
            "fit": 0.2,
            "poor_fit": 0.1 if proposed_abstains else 0.7,
            "unsure": 0.7 if proposed_abstains else 0.1,
        },
    }
    website = "https://example.org"
    cfp_url = f"{website}/cfp"

    def fetch(url):
        if url == cfp_url and page_unavailable:
            return {"description": "", "warning": "website HTTP 503"}
        return {"description": "CFP", "truncated": evidence_truncated}

    live = gate.score(
        {"slug": "edition", "website": website, "cfp_url": cfp_url},
        "p",
        "c",
        ask=lambda _: old,
        fetch=fetch,
        shadow_batch="a" * 32 if shadow_active else None,
    )
    path = tmp_path / "cases.jsonl"
    path.write_text(
        json.dumps(
            {
                "slug": "edition",
                "old_answers": old,
                "new_answers": new,
                "shadow_active": shadow_active,
                "evidence_truncated": evidence_truncated,
                "page_unavailable": page_unavailable,
            }
        )
        + "\n"
    )
    result = subprocess.run(
        [sys.executable, "-B", str(SCRIPTS / "replay-relevance.py"), str(path)],
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    replay = json.loads(result.stdout)
    expected_live = "model" if evidence_truncated or page_unavailable else "dismiss"
    expected_proposed = "model" if expected_live == "model" or proposed_abstains else "dismiss"
    assert replay["old"]["verdict"] == live["verdict"] == expected_live
    assert replay["new"]["verdict"] == expected_proposed
    assert replay["flipped"] == (expected_live != expected_proposed)


@pytest.mark.parametrize(
    "content,exit_code",
    [
        (None, 1),
        ('{"slug":"bad"}\n', 2),
        ('{"slug":"bad","old_answers":null,"new_answers":null,"evidence_truncated":1}\n', 2),
        ('{"slug":"bad","old_answers":null,"new_answers":null,"page_unavailable":1}\n', 2),
    ],
)
def test_replay_input_failures(tmp_path, content, exit_code):
    path = tmp_path / "cases.jsonl"
    if content is not None:
        path.write_text(content)
    result = subprocess.run(
        [sys.executable, "-B", str(SCRIPTS / "replay-relevance.py"), str(path)],
        text=True,
        capture_output=True,
    )
    assert result.returncode == exit_code
    assert result.stderr.startswith("replay-relevance:") and not result.stdout
