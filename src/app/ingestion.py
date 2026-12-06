from dataclasses import dataclass

from fastapi import HTTPException


@dataclass(frozen=True, slots=True)
class InboundPdf:
    message_sid: str
    sender: str
    media_url: str
    content_type: str
    filename: str | None


class InboundPdfQueue:
    """Admission boundary for ingestion; replace with durable storage before production."""

    def __init__(self, capacity: int) -> None:
        self._capacity = capacity
        self._items: list[InboundPdf] = []
        self._seen_message_sids: set[str] = set()

    def admit(self, pdf: InboundPdf) -> bool:
        """Returns False for a duplicate; raises when a new job cannot be accepted."""
        if pdf.message_sid in self._seen_message_sids:
            return False
        if len(self._items) >= self._capacity:
            raise HTTPException(status_code=503, detail="Ingestion queue is full")
        self._seen_message_sids.add(pdf.message_sid)
        self._items.append(pdf)
        return True

    @property
    def size(self) -> int:
        return len(self._items)
