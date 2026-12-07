import httpx
import pytest

from app.config import Settings
from app.conversation import Conversation, ConversationError
from app.pdf_extract import PageText
from app.retrieval import Retrieval


def test_upload_conversation_and_replacement(tmp_path, monkeypatch):
    settings = Settings(qa_database=tmp_path / "test.sqlite", answer_backend="api",
                        groq_api_key="test")
    chat = Conversation(settings)
    monkeypatch.setattr("app.conversation.extract_pdf",
                        lambda data, **kwargs: [PageText(1, data.decode(), "text")])
    requests = []
    indexed = {}
    monkeypatch.setattr(Retrieval, "index", lambda self, client, doc, chunks: indexed.__setitem__(doc, chunks))
    monkeypatch.setattr(Retrieval, "delete", lambda self, client, doc: indexed.pop(doc, None))
    monkeypatch.setattr(Retrieval, "search", lambda self, client, doc, query: [
        {**chunk, "score": 0.9} for chunk in indexed[doc]
    ])

    def post(client, url, **kwargs):
        requests.append(kwargs["json"])
        return httpx.Response(200, json={"choices": [{"message": {"content": "90 days, page 1."}}]},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.Client, "post", post)
    chat.upload("alice", "one.pdf", b"Warranty is 90 days.")
    assert chat.document("alice")["pages"][0]["text"] == "Warranty is 90 days."
    assert chat.ask("alice", "How long?")["reply"] == "90 days, page 1."
    assert "Warranty is 90 days." in requests[0]["messages"][0]["content"]
    chat.ask("alice", "What about that?")
    assert len(requests[1]["messages"]) == 4
    chat.upload("alice", "two.pdf", b"A different document.")
    chat.ask("alice", "What does it say?")
    assert len(requests[2]["messages"]) == 2
    assert chat.document("alice")["filename"] == "two.pdf"
    assert chat.document("bob") is None


def test_oversized_replacement_preserves_previous(tmp_path, monkeypatch):
    chat = Conversation(Settings(qa_database=tmp_path / "test.sqlite"))
    monkeypatch.setattr(Retrieval, "index", lambda self, client, doc, chunks: None)
    monkeypatch.setattr(Retrieval, "delete", lambda self, client, doc: None)
    monkeypatch.setattr("app.conversation.extract_pdf",
                        lambda data, **kwargs: [PageText(1, data.decode(), "text")])
    chat.upload("alice", "good.pdf", b"small")
    with pytest.raises(ConversationError):
        chat.upload("alice", "large.pdf", b"x " * 150000)
    assert chat.document("alice")["filename"] == "good.pdf"


def test_truncated_answer_is_retried_without_saving_partial(tmp_path, monkeypatch):
    chat = Conversation(Settings(qa_database=tmp_path / "test.sqlite", answer_backend="api", groq_api_key="test"))
    monkeypatch.setattr("app.conversation.extract_pdf", lambda *a, **k: [PageText(1, "Seven items", "text")])
    monkeypatch.setattr(Retrieval, "index", lambda *a: None)
    monkeypatch.setattr(Retrieval, "search", lambda *a: [{"page": 1, "text": "Seven items", "score": 0.9}])
    limits = []
    def post(client, url, **kwargs):
        limits.append(kwargs["json"]["max_completion_tokens"])
        choice = {"finish_reason": "length" if len(limits) == 1 else "stop",
                  "message": {"content": "partial" if len(limits) == 1 else "complete"}}
        return httpx.Response(200, json={"choices": [choice]}, request=httpx.Request("POST", url))
    monkeypatch.setattr(httpx.Client, "post", post)
    chat.upload("alice", "list.pdf", b"pdf")
    assert chat.ask("alice", "List the items")['reply'] == "complete"
    assert limits == [2048, 4096]
