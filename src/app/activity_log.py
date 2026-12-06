import json
import logging
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import Lock

LOG_PATH = Path("logs/activity.log")
logger = logging.getLogger("app.activity")
logger.setLevel(logging.INFO)
logger.propagate = False
_setup_lock = Lock()


def setup_logging():
    with _setup_lock:
        if logger.handlers:
            return
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(LOG_PATH, maxBytes=5_000_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)


def record(event, **fields):
    setup_logging()
    logger.info(json.dumps({"time": datetime.now(timezone.utc).isoformat(), "event": event,
                            **fields}, ensure_ascii=False, default=str))


def recent_logs(limit=300):
    if not LOG_PATH.exists():
        return []
    from collections import deque
    with LOG_PATH.open(encoding="utf-8") as source:
        lines = deque(source, maxlen=limit)
    result = []
    for line in lines:
        try:
            result.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return result
