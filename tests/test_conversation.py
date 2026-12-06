import httpx
import pytest

from app.config import Settings
from app.conversation import Conversation, ConversationError
from app.pdf_extract import PageText


def test_upload_conversation_and_replacement(tmp_path, monkeypatch):
    settings = Settings(qa_database=tmp_path / "test.sqlite", answer_backend="api",
                        groq_api_key="test")
    chat = Conversation(settings)
    monkeypatch.setattr("app.conversation.extract_pdf",
                        lambda data, **kwargs: [PageText(1, data.decode(), "text")])
    requests = []

    def post(client, url, **kwargs):
        requests.append(kwargs["json"])
        return httpx.Response(200, json={"choices": [{"message": {"content": "90 days, page 1."}}]},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.Client, "post", post)
    chat.upload("alice", "one.pdf", b"Warranty is 90 days.")
    assert chat.document("alice")["pages"][0]["text"] == "Warranty is 90 days."
    assert chat.ask("alice", "How long?")["reply"] == "90 days, page 1."
    chat.ask("alice", "What about that?")
    assert len(requests[1]["messages"]) == 4
    chat.upload("alice", "two.pdf", b"A different document.")
    chat.ask("alice", "What does it say?")
    assert len(requests[2]["messages"]) == 2
    assert chat.document("alice")["filename"] == "two.pdf"
    assert chat.document("bob") is None


def test_oversized_replacement_preserves_previous(tmp_path, monkeypatch):
    chat = Conversation(Settings(qa_database=tmp_path / "test.sqlite"))
    monkeypatch.setattr("app.conversation.extract_pdf",
                        lambda data, **kwargs: [PageText(1, data.decode(), "text")])
    chat.upload("alice", "good.pdf", b"small")
    with pytest.raises(ConversationError):
        chat.upload("alice", "large.pdf", b"x" * 40001)
    assert chat.document("alice")["filename"] == "good.pdf"
