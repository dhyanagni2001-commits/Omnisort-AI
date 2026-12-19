# Text extraction for Word, PowerPoint and Excel files.

import itertools
import os
import subprocess
import sys
import zipfile

MAX_CHARS = 1_000_000
MAX_UNPACKED = 500_000_000
MAX_ROWS = 2000


def check_zip(file_path):
    """Reject files that are not valid archives or would unpack to an unreasonable size."""
    with zipfile.ZipFile(file_path) as z:
        if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
            raise ValueError("File is too large when unpacked")


def run_textutil(file_path):
    """Convert old .doc and .rtf files with the converter built into macOS."""
    if sys.platform != "darwin":
        return ""
    result = subprocess.run(
        ["/usr/bin/textutil", "-convert", "txt", "-stdout", "--", file_path],
        capture_output=True, timeout=60)
    if result.returncode != 0:
        raise ValueError("Cannot read this document")
    return result.stdout[:MAX_CHARS * 4].decode("utf-8", "replace").strip()


class DocxProcessor:
    """Each method returns (text, title) and raises on damaged files."""

    def process(self, file_path):
        ext = os.path.splitext(file_path)[1].lower()
        try:
            if ext in (".doc", ".rtf"):
                return run_textutil(file_path), ""
            check_zip(file_path)
            reader = {".docx": self._docx, ".pptx": self._pptx, ".xlsx": self._xlsx}[ext]
            text, title = reader(file_path)
            return text[:MAX_CHARS].strip(), title or ""
        except Exception as e:
            raise ValueError(f"Cannot read document: {e}") from e

    @staticmethod
    def _docx(file_path):
        import docx
        doc = docx.Document(file_path)
        parts = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            for row in table.rows:
                parts.append(" | ".join(cell.text for cell in row.cells))
        for section in doc.sections:
            # Reading a header that does not exist makes python-docx create one from a template.
            if not section.header.is_linked_to_previous:
                parts.extend(p.text for p in section.header.paragraphs)
        return "\n".join(p for p in parts if p.strip()), doc.core_properties.title

    @staticmethod
    def _pptx(file_path):
        from pptx import Presentation
        deck = Presentation(file_path)
        parts = []

        def read(shapes):
            for shape in shapes:
                if hasattr(shape, "shapes"):
                    read(shape.shapes)
                elif shape.has_text_frame:
                    parts.append(shape.text_frame.text)
                elif getattr(shape, "has_table", False) and shape.has_table:
                    for row in shape.table.rows:
                        parts.append(" | ".join(cell.text for cell in row.cells))

        for slide in deck.slides:
            read(slide.shapes)
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                parts.append(slide.notes_slide.notes_text_frame.text)
        return "\n".join(p for p in parts if p.strip()), deck.core_properties.title

    @staticmethod
    def _xlsx(file_path):
        import openpyxl
        book = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        try:
            parts, size = [], 0
            for sheet in book.worksheets:
                parts.append(f"Sheet: {sheet.title}")
                for row in itertools.islice(sheet.iter_rows(values_only=True), MAX_ROWS):
                    line = " | ".join(str(v) for v in row if v is not None)
                    if line:
                        parts.append(line)
                        size += len(line)
                    if size > MAX_CHARS:
                        break
            return "\n".join(parts), book.properties.title
        finally:
            book.close()
