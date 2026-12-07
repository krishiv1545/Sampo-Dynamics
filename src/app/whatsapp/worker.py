import asyncio
from collections import deque

import httpx
from starlette.concurrency import run_in_threadpool

from app.activity_log import record
from app.config import Settings
from app.conversation import Conversation, ConversationError, operation
from app.pdf_extract import ExtractionError
from app.whatsapp.formatting import whatsapp_parts
from app.whatsapp.twilio import TwilioInboundMessage, download_pdf


def process_message(message: TwilioInboundMessage, settings: Settings) -> None:
    auth = (settings.twilio_account_sid, settings.twilio_auth_token.get_secret_value())
    endpoint = f"https://api.twilio.com/2010-04-01/Accounts/{auth[0]}/Messages.json"
    chat = Conversation(settings)
    with httpx.Client(timeout=30) as client:
        try:
            if message.pdfs:
                pdf = message.pdfs[0]
                data = download_pdf(client, pdf.media_url, auth)
                with operation:
                    reply = chat.upload(message.sender, pdf.filename, data)["reply"]
            else:
                with operation:
                    reply = chat.ask(message.sender, message.body, whatsapp=True)["reply"]
        except (ConversationError, ExtractionError) as exc:
            record("request.failed", channel="whatsapp", message_sid=message.message_sid,
                   error_type=type(exc).__name__)
            reply = str(exc)
        except Exception as exc:
            record("request.failed", channel="whatsapp", message_sid=message.message_sid,
                   error_type=type(exc).__name__)
            reply = "I couldn't process that message. Please try again in a moment."

        parts = whatsapp_parts(reply)
        for part in parts:
            response = client.post(endpoint, auth=auth, data={
                "From": message.recipient, "To": message.sender, "Body": part,
            })
            response.raise_for_status()
        record("whatsapp.reply_accepted", message_sid=message.message_sid, parts=len(parts))


class WhatsAppWorker:
    def __init__(self, settings: Settings):
        self.queue: asyncio.Queue[tuple[TwilioInboundMessage, Settings]] = asyncio.Queue(
            maxsize=settings.ingestion_queue_capacity)
        self.pending: set[str] = set()
        self.completed: deque[str] = deque(maxlen=2048)

    def enqueue(self, message: TwilioInboundMessage, settings: Settings) -> bool:
        sid = message.message_sid
        if sid in self.pending or sid in self.completed:
            return False
        self.queue.put_nowait((message, settings))
        self.pending.add(sid)
        return True

    async def run(self) -> None:
        while True:
            message, settings = await self.queue.get()
            sid = message.message_sid
            try:
                await run_in_threadpool(process_message, message, settings)
            except Exception as exc:
                record("whatsapp.reply_failed", message_sid=sid, error_type=type(exc).__name__,
                       status_code=exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None)
            finally:
                self.pending.discard(sid)
                self.completed.append(sid)
                self.queue.task_done()
