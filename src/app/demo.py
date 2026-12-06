from pathlib import Path
from threading import Lock
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse

from app.config import Settings, get_settings
from app.activity_log import record
from app.pdf_extract import MAX_PDF_BYTES, ExtractionError, ExtractorUnavailable
from app.qa import DocumentQA, QAError
from app.conversation import Conversation, ConversationError

router = APIRouter(prefix="/qa")
operation = Lock()


def local_demo(request: Request, settings: Settings = Depends(get_settings)) -> Settings:
    if (
        not settings.qa_demo_enabled
        or request.url.hostname not in {"localhost", "127.0.0.1", "::1"}
        or request.client is None
        or request.client.host not in {"127.0.0.1", "::1"}
    ):
        raise HTTPException(404)
    return settings


def sender_cookie(request: Request) -> str:
    try:
        return str(UUID(request.cookies.get("qa_sender", "")))
    except ValueError as exc:
        raise HTTPException(400, "Open the QA page first.") from exc


@router.get("", response_class=HTMLResponse)
def page(request: Request, settings: Settings = Depends(local_demo)) -> HTMLResponse:
    response = HTMLResponse(Path(__file__).with_name("demo.html").read_text(encoding="utf-8"))
    response.headers["Cache-Control"] = "no-store"
    try:
        sender_cookie(request)
    except HTTPException:
        response.set_cookie("qa_sender", str(uuid4()), httponly=True, samesite="strict",
                            max_age=365 * 24 * 60 * 60, path="/qa")
    return response


@router.post("/messages")
def message(
    request: Request,
    question: str = Form(default=""),
    pdf: UploadFile | None = File(default=None),
    settings: Settings = Depends(local_demo),
):
    if request.headers.get("X-Local-QA") != "1":
        raise HTTPException(403, "Send messages from the QA page.")
    sender = sender_cookie(request)
    qa = Conversation(settings)
    try:
        with operation:
            if pdf is not None:
                name = (pdf.filename or "document.pdf").replace("\\", "/").rsplit("/", 1)[-1]
                return qa.upload(sender, name[:255], pdf.file.read(MAX_PDF_BYTES + 1))
            if not 1 <= len(question.strip()) <= 2000:
                raise HTTPException(400, "Enter a question of 1 to 2,000 characters.")
            return qa.ask(sender, question.strip())
    except QAError as exc:
        record("request.failed", error_type=type(exc).__name__)
        raise HTTPException(exc.status, str(exc)) from exc
    except ConversationError as exc:
        record("request.failed", error_type=type(exc).__name__)
        raise HTTPException(400, str(exc)) from exc
    except ExtractionError as exc:
        record("request.failed", error_type=type(exc).__name__)
        raise HTTPException(422, str(exc)) from exc
    except ExtractorUnavailable as exc:
        record("request.failed", error_type=type(exc).__name__)
        raise HTTPException(503, str(exc)) from exc
    except httpx.TimeoutException as exc:
        service = "Qdrant" if (exc.request.url.host == settings.qdrant_url.host
                               and exc.request.url.port == settings.qdrant_url.port) else (
            "Ollama" if exc.request.url.host == settings.ollama_url.host
            and exc.request.url.port == settings.ollama_url.port else "Model API"
        )
        record("request.failed", error_type=type(exc).__name__, backend=settings.answer_backend)
        raise HTTPException(
            504, f"{service} timed out. Check that the service is running."
        ) from exc
    except httpx.HTTPError as exc:
        url = exc.request.url
        if url.host == settings.qdrant_url.host and url.port == settings.qdrant_url.port:
            service = "Qdrant"
        elif url.host == settings.ollama_url.host and url.port == settings.ollama_url.port:
            service = "Ollama"
        else:
            service = "Model API"
        record("request.failed", error_type=type(exc).__name__, backend=settings.answer_backend,
               service=service,
               status_code=exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None)
        raise HTTPException(
            503, f"{service} could not process the request. Check its status and configuration."
        ) from exc


@router.get("/document")
def document(request: Request, settings: Settings = Depends(local_demo)):
    return Conversation(settings).document(sender_cookie(request))
