from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
import re
from time import perf_counter

from app.activity_log import record

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError

MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 50


class ExtractionError(ValueError):
    pass


class ExtractorUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class PageText:
    number: int
    text: str
    extractor: str


@lru_cache(maxsize=2)
def docling_converter(ocr: bool):
    try:
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions, RapidOcrOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption
    except ImportError as exc:
        raise ExtractorUnavailable('Install the OCR extra with pip install -e ".[ocr]".') from exc

    options = PdfPipelineOptions(do_ocr=ocr)
    if ocr:
        options.ocr_options = RapidOcrOptions(force_full_page_ocr=True)
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )


def docling_text(pdf: bytes, ocr: bool) -> str:
    converter = docling_converter(ocr)
    from docling.datamodel.base_models import DocumentStream

    stream = DocumentStream(name="page.pdf", stream=BytesIO(pdf))
    return converter.convert(stream).document.export_to_markdown()


def usable_text(text: str) -> str:
    return re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL).strip()


@lru_cache(maxsize=1)
def rapidocr_engine():
    try:
        from rapidocr import RapidOCR
    except ImportError as exc:
        raise ExtractorUnavailable('Install the OCR extra with pip install -e ".[ocr]".') from exc
    return RapidOCR()


def rapidocr_page(pdf: bytes) -> str:
    try:
        import pypdfium2
    except ImportError as exc:
        raise ExtractorUnavailable('Install the OCR extra with pip install -e ".[ocr]".') from exc
    with pypdfium2.PdfDocument(pdf) as document:
        image = document[0].render(scale=2).to_pil()
    result = rapidocr_engine()(image)
    return "\n".join(result.txts or [])


def extract_pdf(
    pdf: bytes, structured: Callable[[bytes, bool], str] = docling_text,
    filename: str = "unknown", operation_id: str = "unknown",
    ocr_fallback: Callable[[bytes], str] = rapidocr_page,
) -> list[PageText]:
    started = perf_counter()
    record("pdf.validation", operation_id=operation_id, filename=filename,
           bytes=len(pdf), valid_header=pdf.startswith(b"%PDF-"), max_bytes=MAX_PDF_BYTES)
    if len(pdf) > MAX_PDF_BYTES or not pdf.startswith(b"%PDF-"):
        raise ExtractionError("Attach a valid PDF of at most 10 MiB.")
    try:
        reader = PdfReader(BytesIO(pdf))
        record("pdf.inspected", operation_id=operation_id, filename=filename,
               encrypted=reader.is_encrypted)
        if reader.is_encrypted:
            raise ExtractionError("Attach a PDF without password protection.")
        if not 1 <= len(reader.pages) <= MAX_PDF_PAGES:
            raise ExtractionError("Attach a PDF with 1 to 50 pages.")

        pages = []
        record("pdf.pages", operation_id=operation_id, filename=filename,
               page_count=len(reader.pages), max_pages=MAX_PDF_PAGES)
        for number, page in enumerate(reader.pages, 1):
            page_started = perf_counter()
            native = page.extract_text(extraction_mode="layout").strip()
            has_images = len(page.images) > 0 if len(native) < 40 else False
            needs_ocr = has_images and sum(char.isalnum() for char in native) < 25
            layout_lines = sum("   " in line.strip() for line in native.splitlines())
            needs_layout = layout_lines >= 3
            route = "text"
            selected = "docling-ocr" if needs_ocr else "docling-layout" if needs_layout else "text"
            record("pdf.route", operation_id=operation_id, filename=filename, page=number,
                   native_characters=len(native), alphanumeric_characters=sum(c.isalnum() for c in native),
                   image_check_performed=len(native) < 40,
                   images_found=has_images if len(native) < 40 else None,
                   layout_lines=layout_lines, selected_extractor=selected,
                   ocr_selected=needs_ocr, layout_selected=needs_layout)
            if needs_ocr or needs_layout:
                writer = PdfWriter()
                writer.add_page(page)
                buffer = BytesIO()
                writer.write(buffer)
                page_pdf = buffer.getvalue()
                native = usable_text(structured(page_pdf, needs_ocr))
                route = "docling-ocr" if needs_ocr else "docling-layout"
                if needs_ocr and sum(char.isalnum() for char in native) < 25:
                    docling_characters = len(native)
                    try:
                        native = usable_text(ocr_fallback(page_pdf))
                    except ExtractorUnavailable:
                        raise
                    except Exception as exc:
                        record("pdf.page_unreadable", operation_id=operation_id,
                               filename=filename, page=number, extractor="rapidocr-page",
                               error_type=type(exc).__name__)
                        raise ExtractionError(f"Page {number} could not be read by OCR.") from exc
                    record("pdf.ocr_fallback", operation_id=operation_id, filename=filename,
                           page=number, docling_characters=docling_characters,
                           fallback_characters=len(native))
                    route = "rapidocr-page"
                    if sum(char.isalnum() for char in native) < 25:
                        record("pdf.page_unreadable", operation_id=operation_id,
                               filename=filename, page=number, extractor=route)
                        raise ExtractionError(f"Page {number} has too little readable text after OCR.")
            pages.append(PageText(number, native, route))
            record("pdf.page_extracted", operation_id=operation_id, filename=filename,
                   page=number, extractor=route, characters=len(native),
                   elapsed_ms=round((perf_counter() - page_started) * 1000))
    except PdfReadError as exc:
        raise ExtractionError("This PDF could not be read.") from exc
    if not any(page.text for page in pages):
        raise ExtractionError("No readable text was found in this PDF.")
    record("pdf.extraction_complete", operation_id=operation_id, filename=filename,
           page_count=len(pages), characters=sum(len(page.text) for page in pages),
           elapsed_ms=round((perf_counter() - started) * 1000))
    return pages
