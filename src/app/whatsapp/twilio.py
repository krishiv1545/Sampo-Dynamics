from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import parse_qsl

from fastapi import HTTPException, Request
from twilio.request_validator import RequestValidator

from app.config import Settings
from app.ingestion import InboundPdf

PDF_CONTENT_TYPES = {"application/pdf", "application/x-pdf"}


@dataclass(frozen=True, slots=True)
class TwilioInboundMessage:
    message_sid: str
    sender: str
    pdfs: tuple[InboundPdf, ...]
    has_media: bool


def _form_value(form: Mapping[str, str], key: str) -> str:
    return str(form.get(key, "")).strip()


async def validate_twilio_request(request: Request, settings: Settings) -> Mapping[str, str]:
    body = await request.body()
    raw_form = dict(parse_qsl(body.decode("utf-8"), keep_blank_values=True))
    if not settings.verify_twilio_signature:
        return raw_form
    if settings.twilio_auth_token is None or settings.webhook_url(request.url.path) is None:
        raise HTTPException(status_code=503, detail="Twilio signature verification is not configured")
    signature = request.headers.get("X-Twilio-Signature", "")
    validator = RequestValidator(settings.twilio_auth_token.get_secret_value())
    if not validator.validate(settings.webhook_url(request.url.path), raw_form, signature):
        raise HTTPException(status_code=403, detail="Invalid Twilio signature")
    return raw_form


def parse_whatsapp_message(form: Mapping[str, str], max_media: int) -> TwilioInboundMessage:
    message_sid = _form_value(form, "MessageSid")
    sender = _form_value(form, "From")
    if not message_sid or not sender:
        raise HTTPException(status_code=400, detail="Missing Twilio message identity")
    try:
        media_count = int(_form_value(form, "NumMedia") or "0")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid NumMedia") from exc
    if not 0 <= media_count <= max_media:
        raise HTTPException(status_code=400, detail="Unsupported media count")
    pdfs = []
    for index in range(media_count):
        content_type = _form_value(form, f"MediaContentType{index}").lower()
        media_url = _form_value(form, f"MediaUrl{index}")
        if content_type in PDF_CONTENT_TYPES and media_url:
            pdfs.append(InboundPdf(message_sid, sender, media_url, content_type, _form_value(form, f"MediaFileName{index}") or None))
    return TwilioInboundMessage(message_sid, sender, tuple(pdfs), media_count > 0)
