# Sampo Dynamics

Upload a PDF and ask questions about it through the local test chat or Twilio WhatsApp.

## What each part does

- `src/app/main.py` — starts the FastAPI service and exposes the webhook.
- `src/app/whatsapp/twilio.py` — verifies and parses Twilio WhatsApp requests.
- `src/app/whatsapp/worker.py` — processes WhatsApp uploads and questions in order and sends replies through Twilio.
- `.env` — local Twilio credentials and tunnel URL; never commit it.
- `docs/progress.md` — current implementation status.
- `docs/decisions.md` — project design decisions.

## Run on Windows

Have Python 3.11+, Docker Desktop running, and Ollama installed. For WhatsApp, also install `cloudflared`. Use `.env.example` as a reference for `.env`.

```powershell
.\local.bat
```

Open [the QA chatbox](http://127.0.0.1:8001/qa) and [the logs](http://127.0.0.1:8001/logs). The script starts Qdrant, checks Ollama, and pulls missing Ollama models. Port 8001 is required.

For local mode, start Ollama and install the model named by `OLLAMA_ANSWER_MODEL`.

- `pdf_extract.py` routes each page to native text or Docling. If Docling OCR misses a scanned page, RapidOCR reads the rendered page. Install the OCR tools with `python -m pip install -e ".[ocr]"`.
- `conversation.py` stores extracted pages in SQLite. Qdrant indexes document chunks and retrieves relevant passages for each question. Groq or Ollama receives those passages and recent conversation.
- `QA_MAX_QUESTIONS=0` allows unlimited questions. A positive value caps successful answers per PDF.

Set `ANSWER_BACKEND=api` and `GROQ_API_KEY` in `.env` for Groq, or set `ANSWER_BACKEND=local` for Ollama. Ollama also creates embeddings in either mode. Re-upload PDFs indexed by an older version of the app.

Open `/logs` on the running server to watch recent activity. Logs are stored in `logs/activity.log` and rotate at 5 MB. They include PDF filenames, routing decisions and timings.

The log viewer is served on localhost in both startup modes. The tunnel forwards to a separate listener with only the webhook and health check.

## Test with Twilio WhatsApp Sandbox

1. Set `TWILIO_ACCOUNT_SID` and `TWILIO_AUTH_TOKEN` in `.env`. Stop `local.bat` if it is running, then run `.\prod.bat`. It starts the local chat on port 8001 and the WhatsApp webhook on port 8002.
2. In Twilio’s WhatsApp testing interface, select the custom inbound webhook. In the legacy Sandbox settings, the field is **When a message comes in**. Paste the full URL printed by the script, select **POST**, and save.
3. In WhatsApp, send a PDF to the joined test number. Wait for the reply that the PDF is ready, then send a question in the same chat. Upload once on each channel you want to test. The browser session and WhatsApp number have separate document histories.

`prod.bat` uses a temporary Cloudflare Quick Tunnel and configures signature verification with its current URL. Update Twilio whenever the URL changes. The app holds pending WhatsApp messages in memory while it runs.

WhatsApp replies use native message formatting and readable math notation. A formula missing from the extracted PDF text still needs to be recovered at extraction time.
