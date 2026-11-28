from pathlib import Path

from .base import OcrLine


class AppleVisionEngine:
    """macOS Vision framework text recognition (runs on the Neural Engine)."""

    name = "apple_vision"

    def __init__(self, languages: list[str]):
        self.languages = languages

    def recognize(self, image_path: Path) -> list[OcrLine]:
        from ocrmac import ocrmac

        results = ocrmac.OCR(
            str(image_path),
            recognition_level="accurate",
            language_preference=self.languages,
        ).recognize()
        lines = []
        for i, (text, conf, (x, y, w, h)) in enumerate(results):
            # Vision uses a bottom-left origin; flip to top-left.
            lines.append(OcrLine(i, text, x, 1 - y - h, w, h, float(conf)))
        return lines
