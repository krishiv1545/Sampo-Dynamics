from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, Response
from twilio.twiml.messaging_response import MessagingResponse

from app.config import Settings, get_settings
from app.activity_log import recent_logs, record, setup_logging
from app.demo import router as demo_router
from app.ingestion import InboundPdfQueue
from app.whatsapp.twilio import parse_whatsapp_message, validate_twilio_request


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    record("app.started")
    settings = get_settings()
    app.state.pdf_queue = InboundPdfQueue(settings.ingestion_queue_capacity)
    yield
    record("app.stopped")


app = FastAPI(title="Sampo Dynamics", version="0.1.0", lifespan=lifespan)
app.include_router(demo_router)


@app.get("/logs", response_class=HTMLResponse)
def logs_page():
    from pathlib import Path
    return HTMLResponse(Path(__file__).with_name("logs.html").read_text(encoding="utf-8"),
                        headers={"Cache-Control": "no-store"})


@app.get("/logs/events")
def logs_events():
    return {"events": recent_logs()}


def twiml(message: str) -> Response:
    response = MessagingResponse()
    response.message(message)
    return Response(content=str(response), media_type="application/xml")


@app.get("/healthz")
async def healthcheck() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/webhooks/twilio/whatsapp")
async def receive_twilio_whatsapp(request: Request, settings: Settings = Depends(get_settings)) -> Response:
    form = await validate_twilio_request(request, settings)
    inbound = parse_whatsapp_message(form, settings.max_media_per_message)
    if not inbound.has_media:
        return twiml("Send me a PDF and I will prepare it for questions.")
    if not inbound.pdfs:
        return twiml("I currently support PDF attachments only. Please send a PDF.")
    queue: InboundPdfQueue = request.app.state.pdf_queue
    accepted = False
    for pdf in inbound.pdfs:
        accepted = queue.admit(pdf) or accepted
    if not accepted:
        return twiml("I already received that document and am still preparing it.")
    return twiml("PDF received. I will let you know when it is ready for questions.")
