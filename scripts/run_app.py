import os
import re
import subprocess
import sys
from queue import Empty, Queue
from threading import Thread
from time import monotonic, sleep

import httpx

from app.config import Settings

LOCAL = "http://127.0.0.1:8001"
WEBHOOK = "http://127.0.0.1:8002"
PATH = "/webhooks/twilio/whatsapp"


def reachable(url):
    try:
        return httpx.get(url, timeout=3).is_success
    except httpx.RequestError:
        return False


def wait_for(url, process=None, timeout=45):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        if process is not None and process.poll() is not None:
            break
        if reachable(url):
            return
        sleep(0.5)
    raise RuntimeError(f"Service did not become ready at {url}.")


def run(prod, children):
    def start(args, **kwargs):
        child = subprocess.Popen(args, **kwargs)
        children.append(child)
        return child

    settings = Settings()
    if prod and not (settings.twilio_account_sid and settings.twilio_auth_token):
        raise RuntimeError("Set TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN in .env.")
    if settings.answer_backend == "api" and not settings.groq_api_key:
        raise RuntimeError("Set GROQ_API_KEY in .env, or select ANSWER_BACKEND=local.")
    for origin in (LOCAL, WEBHOOK) if prod else (LOCAL,):
        if reachable(origin + "/healthz"):
            raise RuntimeError(f"An app is already running at {origin}. Stop it before starting this script.")

    print("Starting Qdrant with Docker Compose...")
    subprocess.run(["docker", "compose", "up", "-d"], check=True)
    wait_for(str(settings.qdrant_url).rstrip("/") + "/readyz")
    ollama = str(settings.ollama_url).rstrip("/")
    if not reachable(ollama + "/api/tags"):
        if ollama != "http://127.0.0.1:11434":
            raise RuntimeError(f"Start the configured Ollama service at {ollama}.")
        start(["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wait_for(ollama + "/api/tags")
    models = {settings.embedding_model}
    if settings.answer_backend == "local":
        models.add(settings.ollama_answer_model)
    for model in sorted(models):
        response = httpx.post(ollama + "/api/show", json={"model": model}, timeout=10)
        if response.status_code == 404:
            print(f"Downloading Ollama model {model}...")
            subprocess.run(["ollama", "pull", model], check=True,
                           env={**os.environ, "OLLAMA_HOST": ollama})
        else:
            response.raise_for_status()

    def server(target, port, **env):
        return start([sys.executable, "-m", "uvicorn", f"app.main:{target}", "--app-dir", "src",
                      "--host", "127.0.0.1", "--port", str(port), "--no-access-log"],
                     env={**os.environ, **env})

    local = server("app", 8001, QA_DEMO_ENABLED="true")
    wait_for(LOCAL + "/qa", local)
    print(f"Test chat: {LOCAL}/qa\nLogs:      {LOCAL}/logs")
    watched = [local]
    if prod:
        tunnel = start(["cloudflared", "tunnel", "--url", WEBHOOK], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        urls = Queue()

        def read_tunnel():
            for line in tunnel.stdout:
                match = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
                if match:
                    urls.put(match.group())
                elif " ERR " in line:
                    print(line.rstrip())
            urls.put(None)

        Thread(target=read_tunnel, daemon=True).start()
        try:
            public = urls.get(timeout=45)
        except Empty:
            public = None
        if not public:
            raise RuntimeError("Cloudflare did not return a tunnel URL.")
        webhook = server("webhook_app", 8002, PUBLIC_BASE_URL=public, VERIFY_TWILIO_SIGNATURE="true")
        wait_for(WEBHOOK + "/healthz", webhook)
        wait_for(public + "/healthz", tunnel)
        print(f"Twilio inbound webhook (POST): {public}{PATH}")
        print("Paste this URL into the WhatsApp Sandbox webhook field and save.")
        watched.extend((tunnel, webhook))
    print("Press Ctrl+C to stop.")
    while all(process.poll() is None for process in watched):
        sleep(0.5)
    raise RuntimeError("An app or tunnel process exited.")


if __name__ == "__main__":
    processes = []
    code = 0
    try:
        run(sys.argv[1] == "prod", processes)
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError, subprocess.SubprocessError, httpx.HTTPError) as exc:
        print(f"Startup stopped: {exc}", file=sys.stderr)
        code = 1
    finally:
        for child in reversed(processes):
            if child.poll() is None:
                child.terminate()
    sys.exit(code)
