import pytest
import httpx

from app.config import get_settings
from app.main import app


@pytest.fixture
async def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("VERIFY_TWILIO_SIGNATURE", "false")
    monkeypatch.setenv("INGESTION_QUEUE_CAPACITY", "2")
    get_settings.cache_clear()
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as test_client:
        yield test_client
    get_settings.cache_clear()


async def webhook(client: httpx.AsyncClient, **overrides: str):
    data = {"MessageSid": "SM-1", "From": "whatsapp:+15551234567", "NumMedia": "1", "MediaUrl0": "https://api.twilio.com/media/ME-1", "MediaContentType0": "application/pdf", "MediaFileName0": "contract.pdf"}
    data.update(overrides)
    return await client.post("/webhooks/twilio/whatsapp", data=data)


async def test_accepts_pdf_and_returns_twiml(client: httpx.AsyncClient):
    response = await webhook(client)
    assert response.status_code == 200
    assert "PDF received" in response.text
    assert app.state.pdf_queue.size == 1


async def test_deduplicates_a_retried_webhook(client: httpx.AsyncClient):
    assert (await webhook(client)).status_code == 200
    response = await webhook(client)
    assert response.status_code == 200
    assert "already received" in response.text
    assert app.state.pdf_queue.size == 1


async def test_rejects_non_pdf_media_without_enqueueing(client: httpx.AsyncClient):
    response = await webhook(client, MediaContentType0="image/jpeg")
    assert response.status_code == 200
    assert "PDF attachments only" in response.text
    assert app.state.pdf_queue.size == 0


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


