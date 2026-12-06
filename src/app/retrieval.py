import hashlib
from uuid import uuid4

import httpx

from app.activity_log import record
from app.config import Settings


def chunks_from_pages(pages):
    chunks = []
    for page in pages:
        words = page["text"].split()
        for start in range(0, len(words), 250):
            chunks.append({"page": page["page"], "text": " ".join(words[start:start + 300])})
            if start + 300 >= len(words):
                break
    return chunks


class Retrieval:
    def __init__(self, settings: Settings):
        self.settings = settings
        digest = hashlib.sha256(settings.embedding_model.encode()).hexdigest()[:16]
        self.collection = str(settings.qdrant_url).rstrip("/") + "/collections/pdf_" + digest

    @staticmethod
    def request(client, method, url, payload):
        response = client.request(method, url, json=payload)
        response.raise_for_status()
        return response.json()

    def embed(self, client, texts, query=False):
        prefix = "search_query: " if query else "search_document: "
        inputs = [prefix + text for text in texts] if self.settings.embedding_model.startswith("nomic-embed-text") else texts
        result = self.request(client, "POST", str(self.settings.ollama_url).rstrip("/") + "/api/embed",
                              {"model": self.settings.embedding_model, "input": inputs, "truncate": False})
        return result["embeddings"]

    @staticmethod
    def document_filter(document_id):
        return {"must": [{"key": "document_id", "match": {"value": document_id}}]}

    def index(self, client, document_id, chunks):
        collection = client.get(self.collection)
        collection.raise_for_status() if collection.status_code != 404 else None
        for offset in range(0, len(chunks), 24):
            batch = chunks[offset:offset + 24]
            vectors = self.embed(client, [chunk["text"] for chunk in batch])
            if len(vectors) != len(batch) or any(not vector for vector in vectors):
                raise ValueError("Embedding response did not match the PDF chunks.")
            if collection.status_code == 404:
                self.request(client, "PUT", self.collection,
                             {"vectors": {"size": len(vectors[0]), "distance": "Cosine"}})
                collection = client.get(self.collection)
                collection.raise_for_status()
            self.request(client, "PUT", self.collection + "/points?wait=true",
                         {"points": [{"id": str(uuid4()), "vector": vector,
                                      "payload": {**chunk, "document_id": document_id}}
                                     for chunk, vector in zip(batch, vectors, strict=True)]})

    def search(self, client, document_id, question):
        vector = self.embed(client, [question], query=True)[0]
        result = self.request(client, "POST", self.collection + "/points/query",
                              {"query": vector, "filter": self.document_filter(document_id),
                               "limit": 5, "with_payload": True})
        matches = [{"page": point["payload"]["page"], "text": point["payload"]["text"],
                    "score": point["score"]} for point in result["result"]["points"]]
        record("retrieval.search", document_id=document_id, pages=[m["page"] for m in matches],
               scores=[round(m["score"], 3) for m in matches])
        return matches

    def delete(self, client, document_id):
        self.request(client, "POST", self.collection + "/points/delete?wait=true",
                     {"filter": self.document_filter(document_id)})
