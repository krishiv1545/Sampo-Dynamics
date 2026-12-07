from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import parse_qsl

import httpx
from fastapi import HTTPException, Request
from starlette.datastructures import FormData
from twilio.request_validator import RequestValidator

from app.config import Settings
from app.pdf_extract import MAX_PDF_BYTES, ExtractionError

PDF_CONTENT_TYPES = {"application/pdf", "application/x-pdf"}


@dataclass(frozen=True, slots=True)
class InboundPdf:
    media_url: str
    filename: str


@dataclass(frozen=True, slots=True)
class TwilioInboundMessage:
    message_sid: str
    sender: str
    recipient: str
    body: str
    pdfs: tuple[InboundPdf, ...]
    has_media: bool


def _form_value(form: Mapping[str, str], key: str) -> str:
    return str(form.get(key, "")).strip()


async def validate_twilio_request(request: Request, settings: Settings) -> Mapping[str, str]:
    body = await request.body()
    raw_form = FormData(parse_qsl(body.decode("utf-8"), keep_blank_values=True))
    if not settings.verify_twilio_signature:
        return raw_form
    if settings.twilio_auth_token is None or settings.webhook_url(request.url.path) is None:
        raise HTTPException(status_code=503, detail="Twilio signature verification is not configured")
    signature = request.headers.get("X-Twilio-Signature", "")
    validator = RequestValidator(settings.twilio_auth_token.get_secret_value())
    url = settings.webhook_url(request.url.path)
    if request.url.query:
        url += "?" + request.url.query
    if not validator.validate(url, raw_form, signature):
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
            name = _form_value(form, f"MediaFileName{index}") or f"WhatsApp-{message_sid}-{index + 1}.pdf"
            pdfs.append(InboundPdf(media_url, name.replace("\\", "/").rsplit("/", 1)[-1][:255]))
    return TwilioInboundMessage(message_sid, sender, _form_value(form, "To"),
                                _form_value(form, "Body"), tuple(pdfs), media_count > 0)


def download_pdf(client: httpx.Client, media_url: str, auth: tuple[str, str]) -> bytes:
    url = httpx.URL(media_url)
    hosts = {"api.twilio.com"}
    for _ in range(4):
        if (url.scheme != "https" or url.host not in hosts or url.port not in (None, 443)
                or url.userinfo):
            raise ExtractionError("Twilio supplied an unsupported PDF download URL.")
        with client.stream("GET", url, auth=auth if url.host == "api.twilio.com" else None) as response:
            if response.has_redirect_location:
                url = url.join(response.headers["location"])
                hosts = {"api.twilio.com", "mms.twiliocdn.com", "s3-external-1.amazonaws.com"}
                continue
            response.raise_for_status()
            data = bytearray()
            for chunk in response.iter_bytes(chunk_size=65536):
                data.extend(chunk)
                if len(data) > MAX_PDF_BYTES:
                    raise ExtractionError("Attach a valid PDF of at most 10 MiB.")
            return bytes(data)
    raise ExtractionError("Twilio could not provide a PDF download link.")
