from pdf_translator.renderer import fit_text_to_rect, FontMeasurer
from pdf_translator.utils import page_range_to_indices, normalize_whitespace
import fitz


def test_page_range_to_indices():
    assert page_range_to_indices("1-3,5,7-", 10) == [0, 1, 2, 4, 6, 7, 8, 9]
    assert page_range_to_indices(None, 3) == [0, 1, 2]


def test_normalize_whitespace():
    assert normalize_whitespace(" hello   world\n\n\nagain ") == "hello world\n\nagain"


def test_fit_text_to_rect():
    rect = fitz.Rect(0, 0, 120, 40)
    text, size = fit_text_to_rect("This is a long sentence for a small PDF rectangle.", rect, "helv", 12, 5, FontMeasurer())
    assert text
    assert 5 <= size <= 12
