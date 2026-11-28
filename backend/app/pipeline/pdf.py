"""PDF support: render pages to PNG and read the embedded text layer as OcrLines."""

from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium

from .ocr.base import OcrLine

MIN_TEXT_CHARS = 20


class PdfError(ValueError):
    pass


def _open(pdf_path: Path) -> pdfium.PdfDocument:
    try:
        return pdfium.PdfDocument(str(pdf_path))
    except pdfium.PdfiumError as exc:
        if "password" in str(exc).lower():
            raise PdfError("PDF is password-protected; remove the password and try again") from exc
        raise PdfError(f"Cannot read PDF: {exc}") from exc


def render_pages(pdf_path: Path, out_dir: Path, stem: str, dpi: int = 200, max_pages: int = 30) -> list[Path]:
    """Render every page to `<out_dir>/<stem>-p<n>.png` (n starts at 1)."""
    doc = _open(pdf_path)
    try:
        if len(doc) == 0:
            raise PdfError("PDF has no pages")
        if len(doc) > max_pages:
            raise PdfError(f"PDF has {len(doc)} pages; the limit is {max_pages}")
        paths = []
        for i, page in enumerate(doc, start=1):
            out = out_dir / f"{stem}-p{i}.png"
            page.render(scale=dpi / 72).to_pil().convert("RGB").save(out, "PNG")
            paths.append(out)
        return paths
    finally:
        doc.close()


def text_lines(pdf_path: Path, page_index: int) -> list[OcrLine]:
    """Embedded text of one page as cells with boxes normalised to 0..1 (top-left origin).

    Built from individual characters: PDF generators (browsers especially) often place every glyph
    separately, so pdfium's own text rectangles are too fragmented to use. Word breaks come from
    pdfium's text stream (which reconstructs spaces well), column breaks from the gap between glyphs.
    """
    doc = _open(pdf_path)
    try:
        page = doc[page_index]
        width, height = page.get_size()
        textpage = page.get_textpage()
        stream = textpage.get_text_range(0, -1)
        chars: list[_Char] = []
        space_before = False
        for i in range(textpage.count_chars()):
            ch = stream[i] if i < len(stream) else textpage.get_text_range(i, 1)
            if not ch or ch.isspace():
                space_before = True
                continue
            left, bottom, right, top = textpage.get_charbox(i, loose=True)
            if right <= left or top <= bottom:
                continue
            chars.append(_Char(ch, left, right, bottom, top, space_before))
            space_before = False
        return [
            OcrLine(
                id=i, text=text,
                x=left / width, y=1 - top / height,
                w=(right - left) / width, h=(top - bottom) / height,
                confidence=1.0,
            )
            for i, (text, left, bottom, right, top) in enumerate(_cells(chars))
        ]
    finally:
        doc.close()


@dataclass
class _Char:
    text: str
    left: float  # loose box: advance width and font height, consistent across glyphs
    right: float
    bottom: float
    top: float
    space_before: bool

    @property
    def centre(self) -> float:
        return (self.bottom + self.top) / 2

    @property
    def size(self) -> float:
        return self.top - self.bottom


def _cells(chars: list[_Char]) -> list[tuple]:
    """Group characters into visual lines, then split lines into cells at column-sized gaps."""
    lines: list[list[_Char]] = []
    for ch in sorted(chars, key=lambda c: -c.centre):
        if lines:
            line = lines[-1]
            line_centre = sum(c.centre for c in line) / len(line)
            if abs(ch.centre - line_centre) < 0.4 * max(ch.size, line[0].size):
                line.append(ch)
                continue
        lines.append([ch])

    cells = []
    for line in lines:
        line.sort(key=lambda c: c.left)
        size = sorted(c.size for c in line)[len(line) // 2]
        text, box = "", None
        for ch in line:
            if box is not None:
                gap = ch.left - box[2]
                if gap > 0.45 * size:  # column gap → new cell
                    cells.append((text, *box))
                    text, box = "", None
                elif ch.space_before:
                    text += " "
            text += ch.text
            box = (ch.left, ch.bottom, ch.right, ch.top) if box is None else (
                box[0], min(box[1], ch.bottom), max(box[2], ch.right), max(box[3], ch.top)
            )
        if box is not None:
            cells.append((text, *box))
    return cells


def has_text_layer(lines: list[OcrLine]) -> bool:
    return sum(len(l.text.replace(" ", "")) for l in lines) >= MIN_TEXT_CHARS
