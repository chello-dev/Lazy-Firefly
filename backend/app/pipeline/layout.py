"""Rebuild the visual table structure from loose OCR lines."""

from dataclasses import dataclass
from statistics import median

from .ocr.base import OcrLine


@dataclass
class Row:
    id: int
    lines: list[OcrLine]

    @property
    def line_ids(self) -> list[int]:
        return [line.id for line in self.lines]

    @property
    def text(self) -> str:
        return " | ".join(line.text for line in self.lines)


def group_rows(lines: list[OcrLine], tolerance: float = 0.5) -> list[Row]:
    """Cluster lines whose vertical centres are close into rows, sorted top-to-bottom, left-to-right.

    `tolerance` is a fraction of the median line height.
    """
    if not lines:
        return []
    limit = median(line.h for line in lines) * tolerance
    rows: list[list[OcrLine]] = []
    for line in sorted(lines, key=lambda l: l.cy):
        if rows:
            current = rows[-1]
            centre = sum(l.cy for l in current) / len(current)
            if abs(line.cy - centre) <= limit:
                current.append(line)
                continue
        rows.append([line])
    return [Row(i, sorted(r, key=lambda l: l.x)) for i, r in enumerate(rows)]


def render(rows: list[Row]) -> str:
    """Plain-text table for the LLM: one visual row per line, prefixed with its row id."""
    return "\n".join(f"R{row.id}: {row.text}" for row in rows)


def line_ids_for_rows(rows: list[Row], row_ids: list[int]) -> list[int]:
    by_id = {row.id: row for row in rows}
    return [lid for rid in row_ids if rid in by_id for lid in by_id[rid].line_ids]
