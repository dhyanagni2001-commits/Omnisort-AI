# Readers for plain text, code, HTML and EPUB files.

import os
import re
import zipfile
from html.parser import HTMLParser

from backend.processor.doc_process import check_zip

MAX_BYTES = 5_000_000


class _HTMLText(HTMLParser):
    """Collects visible text and the page title."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.title, self._hidden, self._in_title = [], "", 0, False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._hidden += 1
        self._in_title = tag == "title"

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._hidden:
            self._hidden -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data.strip()
        elif not self._hidden and data.strip():
            self.parts.append(data.strip())


def _decode(raw):
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", "replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        # A size-limited read can cut the last character in half; that is still UTF-8.
        if len(raw) >= MAX_BYTES and e.start >= len(raw) - 4:
            return raw[:e.start].decode("utf-8-sig")
        return raw.decode("latin-1")


def _html(markup):
    parser = _HTMLText()
    parser.feed(markup)
    return "\n".join(parser.parts), parser.title


class TextProcessor:
    """Returns (text, title), reading at most MAX_BYTES."""

    def process(self, file_path):
        ext = os.path.splitext(file_path)[1].lower()
        try:
            if ext == ".epub":
                return self._epub(file_path)
            with open(file_path, "rb") as f:
                text = _decode(f.read(MAX_BYTES))
            if ext in (".html", ".htm"):
                return _html(text)
            return text.replace("\x00", "").strip(), ""
        except Exception as e:
            raise ValueError(f"Cannot read text: {e}") from e

    @staticmethod
    def _epub(file_path):
        check_zip(file_path)
        parts, title, size = [], "", 0
        with zipfile.ZipFile(file_path) as z:
            for name in z.namelist():
                if name.endswith(".opf"):
                    match = re.search(r"<dc:title[^>]*>([^<]+)<", _decode(z.read(name)))
                    title = match.group(1).strip() if match else ""
                elif name.endswith((".xhtml", ".html", ".htm")) and size < MAX_BYTES:
                    text, _ = _html(_decode(z.read(name)))
                    parts.append(text)
                    size += len(text)
        return "\n".join(parts).strip(), title
