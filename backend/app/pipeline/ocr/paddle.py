from pathlib import Path

from PIL import Image

from .base import OcrLine


class PaddleEngine:
    """PaddleOCR (PP-OCRv5, latin script). Install with `uv sync --extra paddle`."""

    name = "paddle"

    def __init__(self):
        from paddleocr import PaddleOCR

        self._ocr = PaddleOCR(lang="german", use_textline_orientation=False)

    def recognize(self, image_path: Path) -> list[OcrLine]:
        width, height = Image.open(image_path).size
        lines = []
        for page in self._ocr.predict(str(image_path)):
            for text, score, poly in zip(page["rec_texts"], page["rec_scores"], page["rec_polys"]):
                xs = [p[0] for p in poly]
                ys = [p[1] for p in poly]
                x0, y0 = min(xs) / width, min(ys) / height
                lines.append(
                    OcrLine(
                        len(lines), text, x0, y0,
                        max(xs) / width - x0, max(ys) / height - y0, float(score),
                    )
                )
        return lines
