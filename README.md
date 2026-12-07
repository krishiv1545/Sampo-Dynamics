# Sampo Dynamics

Upload a PDF and ask questions about it in a local browser chat or through the Twilio WhatsApp Sandbox.

## Tech stack

- **FastAPI + Uvicorn** serve the browser chat and receive WhatsApp webhooks.
- **pypdf, Docling, and RapidOCR** extract native text, handle page layout, and read scanned pages.
- **Ollama** creates embeddings for PDF passages and questions. **Qdrant**, run through Docker Compose, stores the vectors and finds relevant passages.
- **SQLite** keeps the current document and recent conversation for each chat.
- **Groq or Ollama** generates answers from the retrieved PDF passages.
- **Twilio** receives PDFs and questions and sends replies through WhatsApp. **Cloudflare Tunnel** gives Twilio an HTTPS URL for the app running on your PC.

## Run on Windows

1. Install Python 3.11+, Docker Desktop, and Ollama. Start Docker Desktop.
2. From the project folder, copy `.env.example` to `.env` if you don’t already have one. Set `GROQ_API_KEY` for the default Groq mode, or set `ANSWER_BACKEND=local` to use Ollama for answers.
3. Run:

   ```powershell
   .\local.bat
   ```

4. Open the [test chat](http://127.0.0.1:8001/qa). Upload a PDF, wait for it to be ready, then ask a question. View activity in [the logs](http://127.0.0.1:8001/logs).

The launcher sets up the Python environment, starts Qdrant, and downloads missing Ollama models.

## Test on WhatsApp

1. Install `cloudflared` and add `TWILIO_ACCOUNT_SID` and `TWILIO_AUTH_TOKEN` to `.env`.
2. Stop `local.bat` if it’s running, then run `.\prod.bat`. Keep it running during the demo. The test chat and logs remain available at the same local URLs.
3. In Twilio’s **Sandbox settings**, paste the full webhook URL printed by the script into **When a message comes in**. Choose **POST** and save. The tunnel URL can change each time you restart, so use the latest one printed.
4. Join with the code shown in Twilio. In that WhatsApp chat, send a PDF as a document, wait for the ready reply, then ask a question.

Keep `.env` out of Git.
