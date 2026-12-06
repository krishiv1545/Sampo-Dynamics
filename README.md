# Sampo Dynamics

Receives WhatsApp messages through Twilio and accepts PDF attachments for later document processing.

## What each part does

- `src/app/main.py` — starts the FastAPI service and exposes the webhook.
- `src/app/whatsapp/twilio.py` — verifies and parses Twilio WhatsApp requests.
- `src/app/ingestion.py` — admits PDF messages to the temporary queue and removes duplicate webhook retries.
- `.env` — local Twilio credentials and tunnel URL; never commit it.
- `docs/progress.md` — current implementation status.
- `docs/decisions.md` — project design decisions.

## Run

```powershell
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --app-dir src --reload
```

Check the service is running: `http://127.0.0.1:8000/healthz`

## Test with Twilio WhatsApp Sandbox

1. Start the service using the command above.
2. Start an HTTPS tunnel to `http://127.0.0.1:8000`.
3. Set `PUBLIC_BASE_URL` in `.env` to the tunnel origin, for example `https://example.trycloudflare.com`.
4. In the Twilio WhatsApp Sandbox configuration, set **When a message comes in** to `https://your-tunnel-host/webhooks/twilio/whatsapp`.
5. Save the configuration, join the Sandbox from your phone, and send a PDF to its WhatsApp number.

The service should reply: `PDF received. I will let you know when it is ready for questions.`

The current version receives and queues the PDF reference only. It does not download, extract, or answer from the PDF yet.
