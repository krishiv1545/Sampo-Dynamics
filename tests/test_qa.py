from io import BytesIO

import httpx
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

from app.config import Settings, get_settings
from app.main import app
from app.pdf_extract import extract_pdf
from app.qa import DocumentQA


def sample_pdf():
    writer = PdfWriter()
    page = writer.add_blank_page(width=400, height=400)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
    })
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 20 300 Td (Warranty lasts 90 days.) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_mixed_pdf_routes_scanned_page_to_ocr():
    writer = PdfWriter()
    writer.append(BytesIO(sample_pdf()))
    page = writer.add_blank_page(width=400, height=400)
    image = DecodedStreamObject()
    image.set_data(b"\xff")
    image.update({
        NameObject("/Type"): NameObject("/XObject"),
        NameObject("/Subtype"): NameObject("/Image"),
        NameObject("/Width"): NumberObject(1),
        NameObject("/Height"): NumberObject(1),
        NameObject("/ColorSpace"): NameObject("/DeviceGray"),
        NameObject("/BitsPerComponent"): NumberObject(8),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/XObject"): DictionaryObject({
            NameObject("/Scan"): writer._add_object(image),
        }),
    })
    buffer = BytesIO()
    writer.write(buffer)

    def ocr(data, enabled):
        assert enabled and len(PdfReader(BytesIO(data)).pages) == 1
        return "Scanned text from this image-based PDF page."

    pages = extract_pdf(buffer.getvalue(), structured=ocr)
    assert [(p.number, p.extractor) for p in pages] == [(1, "text"), (2, "docling-ocr")]
    assert pages[1].text == "Scanned text from this image-based PDF page."


async def test_latest_document_and_question_limit(tmp_path, monkeypatch):
    settings = Settings(qa_demo_enabled=True, qa_database=tmp_path / "qa.sqlite",
                        qa_max_questions=1)
    points = []
    queries = []

    def backend(client, method, url, payload=None):
        if url.endswith("/api/embed"):
            return {"embeddings": [[1.0, 0.0] for _ in payload["input"]]}
        if "/points?wait" in url:
            points.extend(point["payload"] for point in payload["points"])
        if "/points/delete?" in url:
            doc = payload["filter"]["must"][0]["match"]["value"]
            points[:] = [point for point in points if point["document_id"] != doc]
        if url.endswith("/points/query"):
            doc = payload["filter"]["must"][0]["match"]["value"]
            queries.append(doc)
            return {"result": {"points": [
                {"payload": point} for point in points if point["document_id"] == doc
            ]}}
        if url.endswith("/api/chat"):
            assert "Warranty lasts 90 days" in payload["messages"][1]["content"]
            return {"message": {"content": "90 days (page 1)."}}
        return {}

    monkeypatch.setattr(DocumentQA, "request", staticmethod(backend))
    monkeypatch.setattr(httpx.Client, "get", lambda *a, **kw: httpx.Response(
        200, request=httpx.Request("GET", "http://qdrant.example")
    ))
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        assert (await client.get("/qa")).status_code == 200
        assert (await client.get("http://public.example/qa")).status_code == 404
        headers = {"X-Local-QA": "1"}

        async def upload(name, data):
            return await client.post("/qa/messages", headers=headers,
                                     files={"pdf": (name, data, "application/pdf")})

        async def ask():
            return await client.post("/qa/messages", headers=headers,
                                     data={"question": "How long is the warranty?"})

        first = await upload("first.pdf", sample_pdf())
        assert first.status_code == 200, first.text
        assert first.json()["pages"][0]["extractor"] == "text"
        assert (await upload("broken.pdf", b"bad")).status_code == 422
        assert (await ask()).json()["document"] == "first.pdf"
        assert (await ask()).status_code == 429
        assert (await upload("latest.pdf", sample_pdf())).status_code == 200
        assert (await ask()).json()["document"] == "latest.pdf"
        assert queries[0] != queries[1]
        assert len(points) == 1
        settings.qa_max_questions = 0
        assert (await ask()).status_code == 200
        assert (await ask()).status_code == 200
