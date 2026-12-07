import json
import logging
from io import BytesIO

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject
import pytest

from app.activity_log import logger
from app.pdf_extract import ExtractionError, extract_pdf


def image_pdf():
    writer = PdfWriter()
    page = writer.add_blank_page(width=100, height=100)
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
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_page_routing_logs_show_actual_checks():
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    output = BytesIO()
    writer.write(output)
    records = []

    class Capture(logging.Handler):
        def emit(self, record):
            records.append(json.loads(record.getMessage()))

    capture = Capture()
    logger.addHandler(capture)
    try:
        try:
            extract_pdf(output.getvalue(), filename="blank.pdf", operation_id="test")
        except ValueError:
            pass
    finally:
        logger.removeHandler(capture)
    route = next(event for event in records if event["event"] == "pdf.route")
    assert route["filename"] == "blank.pdf"
    assert route["selected_extractor"] == "text"
    assert route["image_check_performed"] is True
    assert route["images_found"] is False
    assert route["native_characters"] == 0


def test_image_marker_triggers_ocr_fallback():
    pages = extract_pdf(image_pdf(), structured=lambda *_: "<!-- image -->",
                        ocr_fallback=lambda _: "Recovered text from this scanned page.")
    assert pages[0].extractor == "rapidocr-page"
    assert pages[0].text == "Recovered text from this scanned page."


def test_unreadable_scanned_page_rejects_upload():
    with pytest.raises(ExtractionError, match="Page 1"):
        extract_pdf(image_pdf(), structured=lambda *_: "<!-- image -->",
                    ocr_fallback=lambda _: "")
