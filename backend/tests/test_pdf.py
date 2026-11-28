from pathlib import Path

import pypdfium2 as pdfium
import pytest
from PIL import Image

from app.pipeline import pdf

STATEMENT = Path(__file__).parent / "fixtures" / "screenshots" / "synthetic_statement.pdf"


def image_pdf(path: Path, pages: int) -> Path:
    imgs = [Image.new("RGB", (600, 800), "white") for _ in range(pages)]
    imgs[0].save(path, "PDF", save_all=True, append_images=imgs[1:])
    return path


def test_render_pages(tmp_path):
    pages = pdf.render_pages(STATEMENT, tmp_path, "s", dpi=100)
    assert [p.name for p in pages] == ["s-p1.png", "s-p2.png"]
    with Image.open(pages[0]) as img:
        assert 800 < img.width < 900  # A4 (827) or Letter (850) at 100 dpi


def test_text_lines_reads_cells_with_normalised_boxes():
    lines = pdf.text_lines(STATEMENT, 0)
    texts = [l.text for l in lines]
    assert "Coop Pronto Zürich" in texts
    assert "-1'234.50" in texts
    assert "03.11.2026" in texts
    assert pdf.has_text_layer(lines)
    for l in lines:
        assert 0 <= l.x <= 1 and 0 <= l.y <= 1 and 0 < l.w <= 1 and 0 < l.h <= 1
        assert l.confidence == 1.0
    # Top-left origin: the title is above the footer
    title = next(l for l in lines if l.text.startswith("Beispielbank"))
    footer = next(l for l in lines if l.text.startswith("Seite 1"))
    assert title.y < footer.y


def test_second_page_has_its_own_text():
    texts = [l.text for l in pdf.text_lines(STATEMENT, 1)]
    assert "Galaxus.ch" in texts and "-50.–" in texts
    assert "Coop Pronto Zürich" not in texts


def test_scanned_pdf_has_no_text_layer(tmp_path):
    scanned = image_pdf(tmp_path / "scan.pdf", 1)
    assert not pdf.has_text_layer(pdf.text_lines(scanned, 0))


def test_page_limit(tmp_path):
    big = image_pdf(tmp_path / "big.pdf", 3)
    with pytest.raises(pdf.PdfError, match="limit is 2"):
        pdf.render_pages(big, tmp_path, "b", max_pages=2)


def test_password_protected(monkeypatch, tmp_path):
    def locked(*args, **kwargs):
        raise pdfium.PdfiumError("Failed to load document (PDFium: Incorrect password error).")

    monkeypatch.setattr(pdfium, "PdfDocument", locked)
    with pytest.raises(pdf.PdfError, match="password"):
        pdf.render_pages(tmp_path / "x.pdf", tmp_path, "x")


def test_not_a_pdf(tmp_path):
    bogus = tmp_path / "bogus.pdf"
    bogus.write_text("hello")
    with pytest.raises(pdf.PdfError):
        pdf.render_pages(bogus, tmp_path, "x")
