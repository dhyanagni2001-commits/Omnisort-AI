# Text recognition for images. Uses Apple's Vision framework on macOS and Tesseract elsewhere.

import os
import shutil
import subprocess
import sys
import tempfile
import threading

from PIL import Image, ImageOps

# Refuse absurd images instead of exhausting memory (about 180 megapixels).
Image.MAX_IMAGE_PIXELS = 90_000_000
MAX_SIDE = 2600

TESSERACT_CANDIDATES = [
    "/opt/homebrew/bin/tesseract",
    "/usr/local/bin/tesseract",
    "/usr/bin/tesseract",
]


def _find_tesseract(config_path=None):
    for path in [config_path, *TESSERACT_CANDIDATES, "tesseract"]:
        if path and shutil.which(path):
            return shutil.which(path)
    return None


class OCRExtractor:
    """Reads text from images, one at a time to keep memory flat."""

    def __init__(self, tesseract_path=None):
        self._lock = threading.Lock()
        self._tesseract = _find_tesseract(tesseract_path)
        self._vision = None
        if sys.platform == "darwin":
            try:
                from ocrmac import ocrmac
                self._vision = ocrmac
            except ImportError:
                pass

    @property
    def available(self):
        return bool(self._vision or self._tesseract)

    def extract_text(self, image_path):
        """Text in an image file. Raises if the image is unreadable or no engine works."""
        if image_path.lower().endswith((".heic", ".heif")):
            return self._extract_heic(image_path)
        with Image.open(image_path) as image:
            # draft() decodes large JPEGs at reduced size, which saves most of the memory.
            image.draft("RGB", (MAX_SIDE, MAX_SIDE))
            return self.extract_text_from_image(ImageOps.exif_transpose(image))

    def _extract_heic(self, image_path):
        # macOS converts iPhone photos itself. The usual Python library ships a GPL encoder.
        if sys.platform != "darwin":
            raise RuntimeError("HEIC images can only be read on macOS")
        with tempfile.TemporaryDirectory() as temp:
            converted = os.path.join(temp, "image.jpg")
            subprocess.run(["/usr/bin/sips", "-s", "format", "jpeg", "-Z", str(MAX_SIDE), image_path,
                            "--out", converted], check=True, capture_output=True, timeout=60)
            return self.extract_text(converted)

    def extract_text_from_image(self, image):
        image = image.convert("RGB")
        image.thumbnail((MAX_SIDE, MAX_SIDE))
        with self._lock:
            if self._vision:
                try:
                    return self._read_with_vision(image)
                except Exception:
                    if not self._tesseract:
                        raise
            if self._tesseract:
                import pytesseract
                pytesseract.pytesseract.tesseract_cmd = self._tesseract
                return pytesseract.image_to_string(image, timeout=60).strip()
        raise RuntimeError("No text recognition engine is available")

    def _read_with_vision(self, image):
        # Worker threads have no autorelease pool, so Vision objects would pile up without one.
        import objc
        with objc.autorelease_pool():
            found = self._vision.OCR(image, recognition_level="accurate").recognize()
            # Boxes are (x, y, w, h) from the bottom left. Sort into reading order.
            lines = sorted(found, key=lambda item: (-round(item[2][1] + item[2][3], 2), item[2][0]))
            return "\n".join(str(text) for text, _, _ in lines).strip()
