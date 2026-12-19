"""Text extraction for every supported format, including damaged files."""
import subprocess
import sys
import zipfile

import pytest
from PIL import Image, ImageDraw, ImageFont

from backend.ocr.ocr_extractor import OCRExtractor
from backend.processor.doc_process import DocxProcessor
from backend.processor.pdf_process import PDFProcessor
from backend.processor.text_process import TextProcessor

mac_only = pytest.mark.skipif(sys.platform != "darwin", reason="uses macOS tools")


def text_image(text, size=(1200, 500)):
    image = Image.new("RGB", size, "white")
    ImageDraw.Draw(image).text((40, 40), text, fill="black", font=ImageFont.load_default(48))
    return image


@pytest.fixture(scope="module")
def ocr():
    extractor = OCRExtractor()
    if not extractor.available:
        pytest.skip("no OCR engine")
    return extractor


def test_docx(tmp_path):
    import docx
    doc = docx.Document()
    doc.add_paragraph("Hello lease")
    doc.add_table(1, 2).rows[0].cells[1].text = "in a table"
    doc.save(tmp_path / "a.docx")
    text, _ = DocxProcessor().process(str(tmp_path / "a.docx"))
    assert "Hello lease" in text and "in a table" in text


def test_docx_without_header_needs_no_template(tmp_path, monkeypatch):
    # The template file is not at the path python-docx expects inside the packaged app.
    import docx
    from docx.parts.hdrftr import HeaderPart
    doc = docx.Document()
    doc.add_paragraph("Body")
    doc.save(tmp_path / "a.docx")
    monkeypatch.setattr(HeaderPart, "_default_header_xml", lambda *a: pytest.fail("template was loaded"))
    assert DocxProcessor().process(str(tmp_path / "a.docx"))[0] == "Body"


def test_pptx_with_notes(tmp_path):
    from pptx import Presentation
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[0])
    slide.shapes.title.text = "Backpropagation"
    slide.notes_slide.notes_text_frame.text = "speaker hint"
    deck.save(tmp_path / "a.pptx")
    text, _ = DocxProcessor().process(str(tmp_path / "a.pptx"))
    assert "Backpropagation" in text and "speaker hint" in text


def test_xlsx(tmp_path):
    import openpyxl
    book = openpyxl.Workbook()
    book.active.title = "Budget"
    book.active.append(["Rent", 1200])
    book.save(tmp_path / "a.xlsx")
    text, _ = DocxProcessor().process(str(tmp_path / "a.xlsx"))
    assert "Budget" in text and "Rent | 1200" in text


@mac_only
def test_rtf(tmp_path):
    (tmp_path / "a.rtf").write_text(r"{\rtf1\ansi Hello rich text}")
    assert "Hello rich text" in DocxProcessor().process(str(tmp_path / "a.rtf"))[0]


def test_html_and_epub(tmp_path):
    page = "<html><title>T</title><script>bad()</script><p>Visible</p></html>"
    (tmp_path / "a.html").write_text(page)
    assert TextProcessor().process(str(tmp_path / "a.html")) == ("Visible", "T")
    with zipfile.ZipFile(tmp_path / "a.epub", "w") as z:
        z.writestr("c.opf", "<dc:title>My Book</dc:title>")
        z.writestr("1.xhtml", page)
    assert TextProcessor().process(str(tmp_path / "a.epub")) == ("Visible", "My Book")


@pytest.mark.parametrize("raw,expected", [
    ("café".encode(), "café"), ("café".encode("latin-1"), "café"), ("café".encode("utf-16"), "café")])
def test_text_encodings(tmp_path, raw, expected):
    (tmp_path / "a.txt").write_bytes(raw)
    assert TextProcessor().process(str(tmp_path / "a.txt"))[0] == expected


def test_pdf_text_and_scanned_pages(tmp_path, ocr):
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(tmp_path / "a.pdf"), pagesize=(600, 400))
    c.drawString(50, 300, "First page has embedded text")
    c.showPage()
    c.drawImage(ImageReader(text_image("SCANNED PREMIUM")), 0, 0, 600, 250)
    c.save()
    text, _ = PDFProcessor(ocr).process(str(tmp_path / "a.pdf"))
    assert "First page" in text and "PREMIUM" in text.upper()


@pytest.mark.parametrize("ext", ["png", "jpg", "heic"])
def test_image_ocr(tmp_path, ocr, ext):
    path = tmp_path / f"a.{ext}"
    if ext == "heic":
        if sys.platform != "darwin":
            pytest.skip("uses macOS tools")
        text_image("RECEIPT TOTAL 42").save(tmp_path / "source.png")
        subprocess.run(["sips", "-s", "format", "heic", str(tmp_path / "source.png"), "--out", str(path)],
                       check=True, capture_output=True)
    else:
        text_image("RECEIPT TOTAL 42").save(path)
    assert "RECEIPT" in ocr.extract_text(str(path)).upper()


@pytest.mark.parametrize("name,reader", [
    ("a.pdf", PDFProcessor()), ("a.docx", DocxProcessor()), ("a.pptx", DocxProcessor()),
    ("a.xlsx", DocxProcessor()), ("a.epub", TextProcessor())])
def test_damaged_files_raise_value_error(tmp_path, name, reader):
    (tmp_path / name).write_bytes(b"this is not a real file")
    with pytest.raises(ValueError):
        reader.process(str(tmp_path / name))
