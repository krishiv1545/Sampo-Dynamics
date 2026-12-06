import json
import logging
from io import BytesIO

from pypdf import PdfWriter

from app.activity_log import logger
from app.pdf_extract import extract_pdf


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
