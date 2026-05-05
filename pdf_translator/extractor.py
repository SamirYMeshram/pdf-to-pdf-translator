"""Extract positioned text units from PDF pages."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Iterable

import fitz

from .utils import int_color_to_rgb, is_probably_empty, normalize_whitespace, expand_rect

LOGGER = logging.getLogger("pdf_layout_translator")


@dataclass
class TextUnit:
    page_index: int
    rect: fitz.Rect
    text: str
    font_name: str = "helv"
    font_size: float = 10.0
    color: tuple[float, float, float] = (0.0, 0.0, 0.0)
    flags: int = 0
    unit_type: str = "block"

    @property
    def area(self) -> float:
        return max(0.0, self.rect.width) * max(0.0, self.rect.height)


def _span_style(line: dict) -> tuple[str, float, tuple[float, float, float], int]:
    spans = line.get("spans") or []
    if not spans:
        return "helv", 10.0, (0.0, 0.0, 0.0), 0
    # Prefer the longest text span as representative style.
    span = max(spans, key=lambda s: len(s.get("text") or ""))
    return (
        span.get("font") or "helv",
        float(span.get("size") or 10.0),
        int_color_to_rgb(span.get("color")),
        int(span.get("flags") or 0),
    )


def extract_text_units(page: fitz.Page, page_index: int, granularity: str = "block", min_area: float = 4.0) -> list[TextUnit]:
    """Extract text units as positioned rectangles.

    granularity='block' translates paragraphs/blocks for better language quality.
    granularity='line' preserves table/cell positions more strictly.
    granularity='span' is most faithful but translation quality is weaker.
    """
    raw = page.get_text("dict", sort=False)
    units: list[TextUnit] = []
    page_rect = page.rect

    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        if granularity == "block":
            lines_text: list[str] = []
            representative = None
            for line in block.get("lines", []):
                line_text = "".join(span.get("text", "") for span in line.get("spans", []))
                line_text = normalize_whitespace(line_text)
                if line_text:
                    lines_text.append(line_text)
                    if representative is None:
                        representative = _span_style(line)
            text = normalize_whitespace("\n".join(lines_text))
            if is_probably_empty(text):
                continue
            rect = fitz.Rect(block.get("bbox")) & page_rect
            if rect.is_empty or rect.get_area() < min_area:
                continue
            font, size, color, flags = representative or ("helv", 10.0, (0, 0, 0), 0)
            units.append(TextUnit(page_index, rect, text, font, size, color, flags, "block"))
        elif granularity == "line":
            for line in block.get("lines", []):
                text = normalize_whitespace("".join(span.get("text", "") for span in line.get("spans", [])))
                if is_probably_empty(text):
                    continue
                rect = fitz.Rect(line.get("bbox")) & page_rect
                if rect.is_empty or rect.get_area() < min_area:
                    continue
                font, size, color, flags = _span_style(line)
                units.append(TextUnit(page_index, rect, text, font, size, color, flags, "line"))
        elif granularity == "span":
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    text = normalize_whitespace(span.get("text", ""))
                    if is_probably_empty(text):
                        continue
                    rect = fitz.Rect(span.get("bbox")) & page_rect
                    if rect.is_empty or rect.get_area() < min_area:
                        continue
                    units.append(
                        TextUnit(
                            page_index,
                            rect,
                            text,
                            span.get("font") or "helv",
                            float(span.get("size") or 10.0),
                            int_color_to_rgb(span.get("color")),
                            int(span.get("flags") or 0),
                            "span",
                        )
                    )
        else:
            raise ValueError("granularity must be one of: block, line, span")

    return _dedupe_units(units)


def _dedupe_units(units: list[TextUnit]) -> list[TextUnit]:
    seen: set[tuple[int, int, int, int, str]] = set()
    out: list[TextUnit] = []
    for u in units:
        key = (round(u.rect.x0), round(u.rect.y0), round(u.rect.x1), round(u.rect.y1), u.text)
        if key in seen:
            continue
        seen.add(key)
        out.append(u)
    return out


def extract_ocr_units(page: fitz.Page, page_index: int, lang: str = "eng", dpi: int = 200) -> list[TextUnit]:
    """Optional OCR extraction for scanned PDFs.

    Requires the system Tesseract binary plus pytesseract. OCR results are grouped
    per line. This is a fallback for image-only PDFs and will not be as accurate as
    normal PDF text extraction.
    """
    try:
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore
    except Exception as exc:
        raise RuntimeError("OCR needs pytesseract and Pillow installed, plus the Tesseract system binary.") from exc

    zoom = dpi / 72.0
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
    image = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
    data = pytesseract.image_to_data(image, lang=lang, output_type=pytesseract.Output.DICT)

    grouped: dict[tuple[int, int, int], list[int]] = {}
    n = len(data.get("text", []))
    for i in range(n):
        txt = normalize_whitespace(data["text"][i])
        conf = float(data.get("conf", ["-1"])[i] or -1)
        if not txt or conf < 20:
            continue
        key = (int(data["block_num"][i]), int(data["par_num"][i]), int(data["line_num"][i]))
        grouped.setdefault(key, []).append(i)

    units: list[TextUnit] = []
    for ids in grouped.values():
        text = normalize_whitespace(" ".join(data["text"][i] for i in ids))
        if is_probably_empty(text):
            continue
        x0 = min(float(data["left"][i]) for i in ids) / zoom
        y0 = min(float(data["top"][i]) for i in ids) / zoom
        x1 = max(float(data["left"][i] + data["width"][i]) for i in ids) / zoom
        y1 = max(float(data["top"][i] + data["height"][i]) for i in ids) / zoom
        rect = fitz.Rect(x0, y0, x1, y1) & page.rect
        if rect.is_empty:
            continue
        units.append(TextUnit(page_index, rect, text, "helv", max(7.0, rect.height * 0.75), (0, 0, 0), 0, "ocr-line"))
    return _dedupe_units(units)
