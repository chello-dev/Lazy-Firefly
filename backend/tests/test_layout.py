from app.pipeline.layout import group_rows, line_ids_for_rows, render
from app.pipeline.ocr.base import OcrLine


def line(id, text, x, y, h=0.02):
    return OcrLine(id, text, x, y, 0.2, h, 0.99)


def test_groups_lines_on_same_visual_row_and_sorts_left_to_right():
    lines = [
        line(0, "-12,34 €", 0.8, 0.101),
        line(1, "EDEKA", 0.1, 0.100),
        line(2, "Kartenzahlung", 0.1, 0.130),
        line(3, "12.11.", 0.0, 0.099),
    ]
    rows = group_rows(lines)
    assert [r.text for r in rows] == ["12.11. | EDEKA | -12,34 €", "Kartenzahlung"]
    assert render(rows) == "R0: 12.11. | EDEKA | -12,34 €\nR1: Kartenzahlung"
    assert line_ids_for_rows(rows, [0, 1, 99]) == [3, 1, 0, 2]


def test_empty():
    assert group_rows([]) == []
