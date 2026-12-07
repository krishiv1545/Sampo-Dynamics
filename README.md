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

## Local PDF QA

Run from the project folder:

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
docker compose up -d
$env:QA_DEMO_ENABLED = "true"
python -m uvicorn app.main:app --app-dir src --port 8001
```

Open [the QA chatbox](http://127.0.0.1:8001/qa). Send a PDF, then send a question. Keep the tunnel pointed at port 8000.

For local mode, start Ollama and install the model named by `OLLAMA_ANSWER_MODEL`.

- `pdf_extract.py` routes each page to native text or Docling. If Docling OCR misses a scanned page, RapidOCR reads the rendered page. Install the OCR tools with `python -m pip install -e ".[ocr]"`.
- `conversation.py` stores extracted pages in SQLite. Qdrant indexes document chunks and retrieves relevant passages for each question. Groq or Ollama receives those passages and recent conversation.
- `QA_MAX_QUESTIONS=0` allows unlimited questions. A positive value caps successful answers per PDF.

Set `ANSWER_BACKEND=api` and `GROQ_API_KEY` in `.env` for Groq, or set `ANSWER_BACKEND=local` for Ollama. Ollama also creates embeddings in either mode. Re-upload PDFs indexed by an older version of the app.

Open `/logs` on the running server to watch recent activity. Logs are stored in `logs/activity.log` and rotate at 5 MB. They include PDF filenames, routing decisions and timings.

The log viewer has no authentication. Anyone who can reach the server, including through a public tunnel, can view it.

## Test with Twilio WhatsApp Sandbox

1. Start the service using the command above.
2. Start an HTTPS tunnel to `http://127.0.0.1:8000`.
3. Set `PUBLIC_BASE_URL` in `.env` to the tunnel origin, for example `https://example.trycloudflare.com`.
4. In the Twilio WhatsApp Sandbox configuration, set **When a message comes in** to `https://your-tunnel-host/webhooks/twilio/whatsapp`.
5. Save the configuration, join the Sandbox from your phone, and send a PDF to its WhatsApp number.

The service should reply: `PDF received. I will let you know when it is ready for questions.`

The current version receives and queues the PDF reference only. It does not download, extract, or answer from the PDF yet.
