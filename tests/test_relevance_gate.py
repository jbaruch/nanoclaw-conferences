"""Observable relevance routes and bounded metadata retrieval, without a network."""

import importlib.util
import io
import json
import os
import socket
import subprocess
from datetime import UTC, datetime, timedelta
from email.message import Message
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/check-cfps/scripts"


@pytest.fixture
def gate(monkeypatch):
    provider_home = os.environ.get("CFP_JEV_TEST_HOME")
    if provider_home:
        monkeypatch.setattr(Path, "home", lambda: Path(provider_home))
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
            "confidence": 1.0,
            "probabilities": distribution(kind, chance),
        },
    }


def transport_for(respond):
    def transport(_url, body, _headers, _timeout):
        request = json.loads(body)
        answers = respond(request["state"])
        return 200, json.dumps({"model": request["model"], "answers": answers}).encode()

    return transport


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
    result = gate.score(
        {"slug": "edition"},
        "p",
        "c",
        transport=transport_for(lambda _: answer(fit, kind, chance)),
    )
    assert result["verdict"] == verdict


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
        transport=transport_for(ask),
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
        gate.score(record, "profile", "criteria", transport=forbidden, fetch=forbidden)["verdict"]
        == "preserve"
    )


def test_one_rejected_candidate_does_not_stop_other_asks(gate):
    asked = []

    def ask(state, *args, **kwargs):
        asked.append(state["candidate"]["name"])
        if len(asked) == 2:
            raise OSError("provider unavailable")
        return answer(0.95)

    results = [
        gate.score(
            {"slug": str(i), "name": str(i)},
            "profile",
            "criteria",
            transport=transport_for(ask),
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


@pytest.mark.parametrize("status,body", [(429, b"private"), (500, b"private"), (200, b"bad JSON")])
def test_unavailable_provider_response_routes_to_sonnet(gate, status, body):
    def transport(*_):
        return status, body

    result = gate.score({"slug": "edition"}, "p", "c", transport=transport)
    assert result["verdict"] == "model"
    assert "Jev unavailable" in result["reason"]
    assert "private" not in result["reason"]


def test_lookup_missing_and_pinned_symlinks_fail_closed(gate, monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    link = tmp_path / "jev-client.py"
    stale = tmp_path / ".tessl/plugins/jbaruch/coding-policy/skills/jev/jev-client.py"
    stale.parent.mkdir(parents=True)
    stale.write_text('raise AssertionError("undeclared client imported")')
    link.symlink_to(stale)

    def never_send(*_):
        pytest.fail("lookup failure reached the network")

    for pin, reason in (
        (None, "missing"),
        (link, "nonsymlink"),
        (Path("jev-client.py"), "must be absolute"),
    ):
        result = gate.score({"slug": "edition"}, "p", "c", client_path=pin, transport=never_send)
        assert result["verdict"] == "model"
        assert reason in result["reason"]


def test_launcher_pin_is_the_only_lookup_when_supplied(gate, monkeypatch, tmp_path):
    pinned = Path(gate.load_jev().__file__)
    row = {"slug": "edition"}
    transport = transport_for(lambda _: answer(0.95))
    missing = gate.score(row, "p", "c", client_path=tmp_path / "missing.py", transport=transport)
    assert missing["verdict"] == "model"
    assert "client is missing" in missing["reason"]

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    result = gate.score(row, "p", "c", client_path=pinned, transport=transport)
    assert result["verdict"] == "open"


def test_audience_probability_mass_decides_route_after_confidence_check(gate):
    response = answer(0.95)
    response["kind"].update(choice="not_dev", confidence=1.0)
    result = gate.score(
        {"slug": "conf"},
        "profile",
        "criteria",
        transport=transport_for(lambda state: response),
        fetch=lambda url: {"description": "", "warning": ""},
    )
    assert result["verdict"] == "open" and result["kind"] == "core"
    assert result["probabilities"] == distribution()


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"core": 1},
        {"core": 0.9, "adjacent": 0.8, "off_topic": 0.7, "not_dev": 0.7, "unknown": 0},
        distribution(chance=0.9) | {"adjacent": 0},
    ],
)
def test_incomplete_or_unnormalized_distributions_go_to_the_model(gate, values):
    response = answer(0.95)
    response["kind"]["probabilities"] = values
    result = gate.score(
        {"slug": "conf"},
        "profile",
        "criteria",
        transport=transport_for(lambda state: response),
        fetch=lambda url: {"description": "", "warning": ""},
    )
    assert result["verdict"] == "model"
    assert "Jev unavailable" in result["reason"]
    if values.keys() == distribution().keys():
        assert "invalid audience distribution" in result["reason"]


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
        transport=transport_for(lambda state: answer(fit, kind, chance)),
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
    client = gate.load_jev()
    monkeypatch.setattr(
        client,
        "urllib_transport",
        transport_for(lambda state: answer(0.2, state["candidate"]["name"])),
    )
    monkeypatch.setattr(gate, "load_jev", lambda _: client)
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
            transport=transport_for(lambda state: answer(0.2)),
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

    result = gate.score(
        candidate, "Full profile", "Full criteria", fetch=fetch, transport=transport_for(ask)
    )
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
        transport=transport_for(lambda _: answer(0.6, "off_topic", 0.95)),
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
    "fit,kind,confidence,verdict,reason",
    [
        (0.85, "core", 0.80, "open", "routing band met"),
        (0.35, "adjacent", 0.80, "dismiss", "routing band met"),
        (0.95, "core", 0.79, "model", "audience confidence below routing threshold"),
        (0.20, "core", 0.79, "model", "audience confidence below routing threshold"),
        (0.95, "off_topic", 0.79, "model", "audience confidence below routing threshold"),
        (0.20, "unknown", 1.0, "model", "audience unsure or tied"),
    ],
)
def test_live_requests_use_deployed_questions_and_record_uncertainty(
    gate, fit, kind, confidence, verdict, reason
):
    response = answer(fit, kind)
    response["kind"]["confidence"] = confidence

    def transport(url, body, headers, timeout):
        questions = json.loads(body)["questions"]
        assert questions["fit"]["type"] == "noul"
        assert questions["fit"]["instructions"].startswith("Is this conference a good place")
        assert questions["kind"]["instructions"] == (
            "How does the conference's audience relate to this speaker's topics?"
        )
        return transport_for(lambda _: response)(url, body, headers, timeout)

    result = gate.score({"slug": "edition"}, "p", "c", transport=transport, shadow_batch=None)
    assert result["verdict"] == verdict
    assert result["decision_reason"] == reason
    assert "shadow" not in result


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

    result = gate.score(
        candidate, "p", "c", transport=transport_for(ask), fetch=fetch, shadow_batch="a" * 32
    )
    assert result["evidence"][field] == "In-person JVM track"
    assert result["evidence_status"]["truncated"] == [field]
    assert result["verdict"] == "model"
    assert "truncated evidence" in result["reason"]
    assert "shadow" not in result


def test_cfp_url_used_once_when_it_is_the_only_page(gate):
    calls = []

    def fetch(url):
        calls.append(url)
        return {"description": "In-person JVM track", "warning": ""}

    url = "https://example.org/cfp"
    result = gate.score(
        {"slug": "edition", "cfp_url": url},
        "p",
        "c",
        transport=transport_for(lambda _: answer(0.9)),
        fetch=fetch,
    )
    assert calls == [url]
    assert result["evidence"]["website_description"] == "In-person JVM track"


def test_large_page_reaches_standard_client_in_long_context(gate):
    page_text = "JVM topics " + "a" * 200_000

    def transport(_url, body, headers, _timeout):
        assert headers["TypeSafe-Danger-Zone-Long-Context"] == "true"
        state = json.loads(body)["state"]
        assert state["candidate"]["website_description"] == page_text
        return transport_for(lambda _: answer(0.2, "off_topic"))(_url, body, headers, _timeout)

    result = gate.score(
        {"slug": "edition"},
        "p",
        "c",
        fetch=lambda _: {"description": page_text},
        transport=transport,
    )
    assert result["verdict"] == "dismiss"
    assert result["evidence_status"]["truncated"] == []


def test_budget_applies_to_the_total_utf8_request(gate):
    bound = importlib.import_module("relevance_evidence").LONG_CONTEXT_REQUEST_BYTES

    sizes = []

    def transport(url, body, headers, timeout):
        sizes.append(len(body))
        return transport_for(lambda _: answer(0.9))(url, body, headers, timeout)

    candidate = {"slug": "edition", "description": "a", "audience": "🤖" * 30_000}
    assert gate.score(candidate, "p", "c", transport=transport)["verdict"] == "open"
    candidate["description"] = "a" * (bound - sizes[0] + 1)
    assert gate.score(candidate, "p", "c", transport=transport)["verdict"] == "open"
    assert sizes[-1] == bound

    candidate["description"] += "a"
    result = gate.score(candidate, "p", "c", transport=transport)
    assert result["verdict"] == "model"
    assert "long-context byte budget" in result["reason"]
    assert result["evidence"]["description"] == candidate["description"]
    assert len(sizes) == 2
