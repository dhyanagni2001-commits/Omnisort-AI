# Tells screenshots from other images using the filename and pixel size.

import os
import re

from PIL import Image

SCREENSHOT_PATTERNS = [r"screenshot", r"screen.shot", r"screen_", r"capture", r"snip"]

# If both dimensions match known screen sizes, the image is treated as a screenshot.
SCREENSHOT_WIDTHS = {1280, 1366, 1440, 1920, 2560, 3840, 2732, 2388}
SCREENSHOT_HEIGHTS = {720, 768, 800, 900, 1024, 1080, 1440, 2160, 2048, 2732}


class ImageClassifier:
    """Classifies image files as Screenshots or Photos without any model."""

    def predict(self, image_path):
        filename = os.path.basename(image_path).lower()
        if any(re.search(pattern, filename) for pattern in SCREENSHOT_PATTERNS):
            return "Screenshots"
        try:
            with Image.open(image_path) as image:
                w, h = image.size
                # Photos carry camera details; a 4:3 camera frame can match a screen size.
                has_camera = bool(image.getexif().get(0x0110))
        except Exception:
            return "Photos"
        matches = (w in SCREENSHOT_WIDTHS and h in SCREENSHOT_HEIGHTS) or \
                  (h in SCREENSHOT_WIDTHS and w in SCREENSHOT_HEIGHTS)
        return "Screenshots" if matches and not has_camera else "Photos"
