# PDF text extraction and page rendering with pypdfium2 (permissive licence).

import threading

import pypdfium2 as pdfium

# PDFium is not thread-safe, so every call in the process goes through this lock.
_pdfium_lock = threading.Lock()

MAX_PAGES = 300
MAX_CHARS = 1_000_000


class PDFProcessor:
    """Reads embedded text and recognises pages that have none."""

    def __init__(self, ocr=None, ocr_max_pages=10):
        self.ocr = ocr
        self.ocr_max_pages = ocr_max_pages

    def process(self, file_path):
        """Return (text, title). Raises ValueError for damaged or locked files."""
        try:
            with _pdfium_lock:
                doc = pdfium.PdfDocument(file_path)
        except Exception as e:
            raise ValueError(f"Cannot open PDF: {e}") from e
        try:
            with _pdfium_lock:
                title = (doc.get_metadata_dict() or {}).get("Title", "")
                count = min(len(doc), MAX_PAGES)
            parts, size, scanned = [], 0, 0
            for index in range(count):
                with _pdfium_lock:
                    page = doc[index]
                    textpage = page.get_textpage()
                    text = textpage.get_text_bounded().strip()
                    textpage.close()
                    image = None
                    if len(text) < 10 and self.ocr and scanned < self.ocr_max_pages:
                        scanned += 1
                        # Limit the pixel size: some PDFs declare poster-sized pages.
                        scale = min(200 / 72, 2600 / max(page.get_size()))
                        image = page.render(scale=scale).to_pil().copy()
                    page.close()
                if image is not None:
                    try:
                        text = self.ocr.extract_text_from_image(image) or text
                    except Exception:
                        pass  # One unreadable page must not lose the others.
                parts.append(text)
                size += len(text)
                if size > MAX_CHARS:
                    break
            return "\n".join(p for p in parts if p).strip(), title
        except Exception as e:
            raise ValueError(f"Cannot read PDF: {e}") from e
        finally:
            with _pdfium_lock:
                doc.close()
