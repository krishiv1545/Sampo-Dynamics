import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, Response
from twilio.twiml.messaging_response import MessagingResponse

from app.config import Settings, get_settings
from app.activity_log import recent_logs, record, setup_logging
from app.demo import router as demo_router
from app.whatsapp.twilio import parse_whatsapp_message, validate_twilio_request
from app.whatsapp.worker import WhatsAppWorker


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    record("app.started")
    settings = get_settings()
    worker = WhatsAppWorker(settings)
    app.state.whatsapp = worker
    task = asyncio.create_task(worker.run())
    try:
        yield
    finally:
        await worker.queue.join()
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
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


def twiml(message: str | None = None) -> Response:
    response = MessagingResponse()
    if message:
        response.message(message)
    return Response(content=str(response), media_type="application/xml")


@app.get("/healthz")
async def healthcheck() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/webhooks/twilio/whatsapp")
async def receive_twilio_whatsapp(request: Request, settings: Settings = Depends(get_settings)) -> Response:
    form = await validate_twilio_request(request, settings)
    inbound = parse_whatsapp_message(form, settings.max_media_per_message)
    if inbound.has_media and not inbound.pdfs:
        return twiml("I currently support PDF attachments only. Please send a PDF.")
    if len(inbound.pdfs) > 1:
        return twiml("Please send one PDF at a time.")
    if not inbound.pdfs and not 1 <= len(inbound.body) <= 2000:
        return twiml("Send a PDF or enter a question of 1 to 2,000 characters.")
    if not settings.twilio_account_sid or not settings.twilio_auth_token:
        record("whatsapp.configuration_missing")
        return twiml("WhatsApp replies are temporarily unavailable.")
    if not inbound.sender.startswith("whatsapp:+") or not inbound.recipient.startswith("whatsapp:+"):
        return twiml()
    try:
        accepted = request.app.state.whatsapp.enqueue(inbound, settings)
    except asyncio.QueueFull:
        return twiml("The assistant is busy. Please try again in a moment.")
    if accepted:
        record("whatsapp.queued", message_sid=inbound.message_sid, pdf=bool(inbound.pdfs))
    return twiml()


webhook_app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
webhook_app.add_api_route("/webhooks/twilio/whatsapp", receive_twilio_whatsapp, methods=["POST"])
webhook_app.add_api_route("/healthz", healthcheck, methods=["GET"])
