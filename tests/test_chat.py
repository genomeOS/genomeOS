"""Scientific refusal, admission and database immutability acceptance for design §16."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from genomeos.chat.api import create_app
from genomeos.chat.catalog import PublishedCatalog
from genomeos.chat.contracts import ChatRequest, Proposal
from genomeos.chat.provider import Decision
from genomeos.chat.service import respond

ROOT = Path(__file__).resolve().parents[1]
TEST_SESSION_SECRET = b"test-only-session-signing-key-not-for-deployment"


@pytest.fixture
def catalog():
    return PublishedCatalog.load(
        ROOT / "website/public/data/atlas/catalog.json", ROOT / "website/src/atlas/public-artifacts.json"
    )


def request(catalog, **changes):
    return ChatRequest(
        message=changes.pop("message", "Show HbS observations in West Africa"),
        catalog_revision=catalog.revision,
        state_token="immutable-browser-state",
        current_id="hbs-rs334",
        current_version="v3/map-2026-08",
        **changes,
    )


def proposal(**changes):
    return Proposal(
        **{
            "operation": "view",
            "artifact_ids": ["hbs-rs334"],
            "topic": "measurement",
            "metric": "post_mean",
            "layers": ["observations"],
            "region": "west-africa",
            **changes,
        }
    )


def test_exact_published_identity_and_mandatory_support(catalog):
    response = respond(request(catalog), proposal(), catalog)
    assert response.action.selections[0].version == "v3/map-2026-08"
    assert response.action.layers == ["observations", "support"]
    assert response.action.state_token == "immutable-browser-state"
    assert "not yet been confirmed" in response.answer
    assert response.sources


def test_comparison_preserves_different_denominators(catalog):
    response = respond(
        request(catalog),
        proposal(operation="compare", artifact_ids=["hbs-rs334", "g6pd-deficiency"]),
        catalog,
    )
    assert "HbS allele" in response.answer
    assert "hemizygous males" in response.answer
    assert len(response.action.selections) == 2


@pytest.mark.parametrize("identifier", ["alphaearth", "iq", "height", "nonexistent", "../../genomeos.db"])
def test_unadmitted_datasets_cannot_become_actions(catalog, identifier):
    with pytest.raises(ValueError):
        respond(request(catalog), proposal(artifact_ids=[identifier]), catalog)


def test_scope_cannot_express_writes_sql_urls_or_generated_claims():
    for value in ["delete", "insert", "sql", "fetch", "fit", "burden", "correlation"]:
        with pytest.raises(ValidationError):
            proposal(operation=value)
    with pytest.raises(ValidationError):
        Proposal(**{**proposal().model_dump(), "answer": "invented scientific result"})


def test_uncertainty_refusal_and_versions(catalog):
    response = respond(request(catalog), proposal(operation="explain", topic="uncertainty"), catalog)
    assert response.action is None
    assert "Unknown and prior-dominated" in response.answer
    assert "correlation or pleiotropy" in response.answer
    refused = respond(request(catalog), proposal(operation="refuse"), catalog)
    assert refused.action is None
    with pytest.raises(ValueError):
        respond(
            request(catalog).model_copy(update={"current_version": "v99/unpublished"}), proposal(), catalog
        )
    with pytest.raises(ValueError):
        respond(request(catalog).model_copy(update={"catalog_revision": "0" * 64}), proposal(), catalog)


def test_publication_allowlist_is_required():
    raw = json.loads((ROOT / "website/public/data/atlas/catalog.json").read_text())
    allowed = json.loads((ROOT / "website/src/atlas/public-artifacts.json").read_text())
    changed = copy.deepcopy(raw)
    changed["artifacts"][0]["model_version"] = "unreviewed"
    with pytest.raises(ValueError):
        PublishedCatalog(changed, allowed)
    changed = copy.deepcopy(raw)
    changed["artifacts"][0]["id"] = "candidate-only"
    with pytest.raises(ValueError):
        PublishedCatalog(changed, allowed)


class FakeSelector:
    model = "fake-selector"

    def __init__(self, result=None):
        self.calls = 0
        self.metadata = []
        self.result = result or proposal()

    async def select(self, body, metadata, *, safety_identifier=None):
        self.calls += 1
        self.metadata.append(metadata)
        return Decision(self.result)


def test_http_boundary_no_database_writes_and_budgets(catalog, tmp_path, monkeypatch):
    sentinel = tmp_path / "science.db"
    sentinel.write_bytes(b"scientific database must remain untouched")
    before = hashlib.sha256(sentinel.read_bytes()).digest()
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{sentinel}")
    fake = FakeSelector()
    app = create_app(catalog, fake, ["https://genome-os.org"], session_secret=TEST_SESSION_SECRET)

    async def check():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="https://genome-os.org",
            headers={"Origin": "https://genome-os.org"},
        ) as client:
            assert (await client.get("/health")).json()["database_access"] is False
            assert (await client.get("/v1/atlas/chat/catalog")).json()["revision"] == catalog.revision
            body = request(catalog).model_dump()
            session = (await client.get("/v1/atlas/chat/session")).json()
            client.headers["X-CSRF-Token"] = session["csrf_token"]
            assert (
                await client.post("/v1/atlas/chat", json={**body, "sql": "DELETE FROM associations"})
            ).status_code == 422
            assert (
                await client.post("/v1/atlas/chat", json={**body, "catalog_revision": "0" * 64})
            ).status_code == 409
            assert fake.calls == 0
            assert (await client.post("/v1/atlas/chat", content=b"x" * 24_001)).status_code == 413
            # Design §7.2: three calls a minute for one session, then the limiter refuses.
            for _ in range(3):
                assert (await client.post("/v1/atlas/chat", json=body)).status_code == 200
            assert (await client.post("/v1/atlas/chat", json=body)).status_code == 429
            for method in ["put", "patch", "delete"]:
                assert (await getattr(client, method)("/v1/atlas/chat")).status_code == 405

    asyncio.run(check())
    assert hashlib.sha256(sentinel.read_bytes()).digest() == before
    assert sorted(item.name for item in tmp_path.iterdir()) == ["science.db"]


def test_chat_import_has_no_database_or_science_dependency():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; import genomeos.chat.api; "
                "assert not any(name in sys.modules for name in "
                "['sqlalchemy', 'genomeos.db', 'genomeos.api', 'pymc', 'duckdb'])"
            ),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_invalid_provider_action_and_provider_failure_are_bounded(catalog):
    class BrokenSelector:
        async def select(self, *args, **kwargs):
            raise RuntimeError("secret-token-provider-error")

    async def check():
        for selector, expected in [
            (FakeSelector(proposal(artifact_ids=["alphaearth"])), 422),
            (BrokenSelector(), 503),
        ]:
            app = create_app(catalog, selector, ["https://genome-os.org"], session_secret=TEST_SESSION_SECRET)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="https://genome-os.org",
                headers={"Origin": "https://genome-os.org"},
            ) as client:
                session = (await client.get("/v1/atlas/chat/session")).json()
                client.headers["X-CSRF-Token"] = session["csrf_token"]
                result = await client.post("/v1/atlas/chat", json=request(catalog).model_dump())
                assert result.status_code == expected
                assert "secret-token" not in result.text

    asyncio.run(check())


def test_only_ids_labels_and_aliases_reach_the_model_under_8_kb(catalog):
    sent = catalog.prompt_metadata()
    assert len(sent) == len(catalog.entries)
    assert {key for entry in sent for key in entry} == {"id", "label", "aliases"}
    assert len(json.dumps(sent, ensure_ascii=False, separators=(",", ":")).encode()) <= 8192
    raw = json.loads((ROOT / "website/public/data/atlas/catalog.json").read_text())
    allowed = json.loads((ROOT / "website/src/atlas/public-artifacts.json").read_text())
    swollen = copy.deepcopy(raw)
    swollen["artifacts"][0]["discovery"]["aliases"] = ["alias-" + "x" * 60] * 200
    with pytest.raises(ValueError, match="8 KB|too large"):
        PublishedCatalog(swollen, allowed)


def test_the_question_and_its_history_are_capped_at_4000_utf8_bytes(catalog):
    body = request(catalog, previous_questions=["é" * 1000])  # 2,000 bytes of history
    assert len(body.message.encode()) + 2000 <= 4000
    request(catalog, message="é" * 2000)  # exactly 4,000 bytes, and 2,000 characters
    with pytest.raises(ValidationError, match="4,000 bytes"):
        request(catalog, message="é" * 2000, previous_questions=["x"])
    with pytest.raises(ValidationError, match="4,000 bytes"):
        request(catalog, previous_questions=["é" * 1000, "é" * 1000, "x" * 100])

    fake = FakeSelector()
    app = create_app(catalog, fake, ["https://genome-os.org"], session_secret=TEST_SESSION_SECRET)

    async def check():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="https://genome-os.org",
            headers={"Origin": "https://genome-os.org"},
        ) as client:
            session = (await client.get("/v1/atlas/chat/session")).json()
            client.headers["X-CSRF-Token"] = session["csrf_token"]
            oversize = {**request(catalog).model_dump(), "previous_questions": ["é" * 1000] * 3}
            assert (await client.post("/v1/atlas/chat", json=oversize)).status_code == 422
            assert fake.calls == 0

    asyncio.run(check())


def chat_client(app):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="https://genome-os.org",
        headers={"Origin": "https://genome-os.org"},
    )


def test_the_limiter_reads_the_rightmost_forwarded_hop_not_the_clients_own(catalog):
    """Cloud Run appends its own hop on the right; everything left of it is visitor-supplied."""
    from genomeos.chat.limits import CallLimits

    fake = FakeSelector()
    app = create_app(
        catalog,
        fake,
        ["https://genome-os.org"],
        session_secret=TEST_SESSION_SECRET,
        limits=CallLimits(per_day_address=1, per_minute_session=100, per_minute=100),
    )

    async def check():
        async with chat_client(app) as client:
            session = (await client.get("/v1/atlas/chat/session")).json()
            client.headers["X-CSRF-Token"] = session["csrf_token"]
            body = request(catalog).model_dump()
            spoofed = {"X-Forwarded-For": "10.1.1.1, 203.0.113.9"}
            assert (await client.post("/v1/atlas/chat", json=body, headers=spoofed)).status_code == 200
            # A different forged leftmost entry does not buy another address's budget.
            other = {"X-Forwarded-For": "10.2.2.2, 203.0.113.9"}
            assert (await client.post("/v1/atlas/chat", json=body, headers=other)).status_code == 429
            # A genuinely different front-end hop does.
            fresh = {"X-Forwarded-For": "10.1.1.1, 198.51.100.5"}
            assert (await client.post("/v1/atlas/chat", json=body, headers=fresh)).status_code == 200

    asyncio.run(check())


def test_one_json_log_line_a_request_carries_counts_and_no_content(catalog, caplog):
    from genomeos.chat.provider import Decision, TokenUsage

    class CountingSelector:
        model = "gemini-3.1-flash-lite"

        def __init__(self):
            self.labels = []

        async def select(self, body, metadata, *, safety_identifier=None):
            self.labels.append(safety_identifier)
            return Decision(proposal(), TokenUsage(prompt=2840, output=120, thinking=180))

    selector = CountingSelector()
    app = create_app(catalog, selector, ["https://genome-os.org"], session_secret=TEST_SESSION_SECRET)

    async def check():
        async with chat_client(app) as client:
            session = (await client.get("/v1/atlas/chat/session")).json()
            client.headers["X-CSRF-Token"] = session["csrf_token"]
            body = {**request(catalog).model_dump(), "message": "Show HbS in West Africa please"}
            assert (await client.post("/v1/atlas/chat", json=body)).status_code == 200
            return session

    with caplog.at_level("INFO", logger="genomeos.chat"):
        session = asyncio.run(check())
    lines = [json.loads(record.getMessage()) for record in caplog.records]
    assert len(lines) == 1
    line = lines[0]
    assert line["event"] == "chat_request"
    assert (line["status"], line["model"], line["decision"]) == (200, "gemini-3.1-flash-lite", "served")
    assert (line["prompt_tokens"], line["output_tokens"], line["thinking_tokens"]) == (2840, 120, 180)
    assert isinstance(line["latency_ms"], int)
    assert set(line) == {
        "event",
        "status",
        "latency_ms",
        "model",
        "decision",
        "prompt_tokens",
        "output_tokens",
        "thinking_tokens",
        "spent_today",
    }
    rendered = json.dumps(lines)
    assert "West Africa" not in rendered and "hbs-rs334" not in rendered
    assert session["session_id"] not in rendered and "testclient" not in rendered
    # The safety label is a truncated hash: the session id cannot be read back out of it.
    assert selector.labels and session["session_id"] not in selector.labels[0]
    assert len(selector.labels[0]) == 16
