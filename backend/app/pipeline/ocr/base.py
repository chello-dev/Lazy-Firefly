from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol


@dataclass
class OcrLine:
    """One recognised text line. Box coordinates are normalised to 0..1, origin top-left."""

    id: int
    text: str
    x: float
    y: float
    w: float
    h: float
    confidence: float

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    def to_dict(self) -> dict:
        return asdict(self)


class OcrEngine(Protocol):
    name: str

    def recognize(self, image_path: Path) -> list[OcrLine]: ...


def get_engine(name: str, languages: list[str]) -> OcrEngine:
    if name == "apple_vision":
        from .apple_vision import AppleVisionEngine

        return AppleVisionEngine(languages)
    if name == "paddle":
        from .paddle import PaddleEngine

        return PaddleEngine()
    raise ValueError(f"Unknown OCR engine: {name}")
