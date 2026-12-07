import pytest
import httpx

from app.config import Settings, get_settings
from app.main import app
from app.retrieval import Retrieval
from app.whatsapp import worker
from app.whatsapp.twilio import parse_whatsapp_message
from test_qa import sample_pdf


@pytest.fixture
async def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("VERIFY_TWILIO_SIGNATURE", "false")
    monkeypatch.setenv("INGESTION_QUEUE_CAPACITY", "2")
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC-test")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "secret")
    calls = []
    monkeypatch.setattr(worker, "process_message", lambda message, settings: calls.append(message))
    get_settings.cache_clear()
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as test_client:
        test_client.processed = calls
        yield test_client
    get_settings.cache_clear()


async def webhook(client: httpx.AsyncClient, **overrides: str):
    data = {"MessageSid": "SM-1", "From": "whatsapp:+15551234567", "To": "whatsapp:+15551239876", "NumMedia": "1", "MediaUrl0": "https://api.twilio.com/media/ME-1", "MediaContentType0": "application/pdf", "MediaFileName0": "contract.pdf"}
    data.update(overrides)
    return await client.post("/webhooks/twilio/whatsapp", data=data)


async def test_accepts_pdf_and_returns_twiml(client: httpx.AsyncClient):
    response = await webhook(client)
    assert response.status_code == 200
    assert "<Message>" not in response.text
    await app.state.whatsapp.queue.join()
    assert client.processed[0].pdfs[0].filename == "contract.pdf"


async def test_deduplicates_a_retried_webhook(client: httpx.AsyncClient):
    assert (await webhook(client)).status_code == 200
    response = await webhook(client)
    assert response.status_code == 200
    await app.state.whatsapp.queue.join()
    assert len(client.processed) == 1


async def test_rejects_non_pdf_media_without_enqueueing(client: httpx.AsyncClient):
    response = await webhook(client, MediaContentType0="image/jpeg")
    assert response.status_code == 200
    assert "PDF attachments only" in response.text
    assert not client.processed


async def test_queues_question_after_pdf_for_same_sender(client: httpx.AsyncClient):
    await webhook(client)
    response = await webhook(client, MessageSid="SM-2", NumMedia="0", Body="What is the term?")
    assert response.status_code == 200
    await app.state.whatsapp.queue.join()
    upload, question = client.processed
    assert upload.sender == question.sender
    assert not question.pdfs
    assert question.body == "What is the term?"


async def test_rejects_unsigned_request_when_verification_enabled(
    monkeypatch: pytest.MonkeyPatch, client: httpx.AsyncClient
):
    monkeypatch.setenv("VERIFY_TWILIO_SIGNATURE", "true")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "secret")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://example.test")
    get_settings.cache_clear()
    response = await webhook(client)
    assert response.status_code == 403
    get_settings.cache_clear()


def test_whatsapp_downloads_indexes_and_answers(tmp_path, monkeypatch):
    settings = Settings(qa_database=tmp_path / "qa.sqlite", twilio_account_sid="AC-test",
                        twilio_auth_token="secret", answer_backend="api", groq_api_key="test")
    sent, indexed = [], {}

    def request(req):
        if req.url.host == "mms.twiliocdn.com":
            assert "authorization" not in req.headers
            return httpx.Response(200, content=sample_pdf())
        if req.url.host == "api.groq.com":
            assert b"Warranty lasts 90 days" in req.content
            assert b"For WhatsApp" in req.content
            return httpx.Response(200, json={"choices": [{"finish_reason": "stop",
                "message": {"content": "**90 days** (page 1)."}}]})
        assert req.headers["authorization"].startswith("Basic ")
        if req.method == "GET":
            return httpx.Response(302, headers={"Location": "https://mms.twiliocdn.com/file"})
        sent.append(req.content)
        return httpx.Response(201)

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(request), **kw))
    monkeypatch.setattr(Retrieval, "index", lambda self, client, doc, chunks: indexed.update({doc: chunks}))
    monkeypatch.setattr(Retrieval, "search", lambda self, client, doc, question: [
        {**chunk, "score": 0.9} for chunk in indexed[doc]])
    base = {"From": "whatsapp:+15551234567", "To": "whatsapp:+15551239876"}
    upload = parse_whatsapp_message({**base, "MessageSid": "SM-1", "NumMedia": "1",
        "MediaContentType0": "application/pdf", "MediaUrl0": "https://api.twilio.com/media/file"}, 1)
    question = parse_whatsapp_message({**base, "MessageSid": "SM-2", "Body": "How long?"}, 1)
    worker.process_message(upload, settings)
    worker.process_message(question, settings)
    assert b"Ready+to+answer" in sent[0]
    assert b"%2A90+days%2A+" in sent[1]
    assert b"To=whatsapp%3A%2B15551234567" in sent[1]


