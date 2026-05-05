"""PDF reconstruction and translated text overlay."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Callable, Iterable

import fitz

from .extractor import TextUnit, extract_ocr_units, extract_text_units
from .languages import RTL_LANGS
from .translation import BaseTranslator
from .utils import apply_bidi_if_needed, estimate_font_style, expand_rect, normalize_whitespace, page_range_to_indices

LOGGER = logging.getLogger("pdf_layout_translator")


@dataclass
class TranslationOptions:
    source_lang: str = "auto"
    target_lang: str = "en"
    granularity: str = "block"  # block, line, span
    mask_mode: str = "sampled"  # sampled, white, none
    mask_padding: float = 0.75
    min_font_size: float = 5.0
    max_font_size: float = 72.0
    shrink_to_fit: bool = True
    font_path: str | None = None
    page_range: str | None = None
    use_ocr: bool = False
    ocr_lang: str = "eng"
    ocr_dpi: int = 200
    save_every_pages: int = 25


@dataclass
class ProgressEvent:
    current_page: int
    total_pages: int
    units_on_page: int
    message: str


class PageBackgroundSampler:
    def __init__(self, page: fitz.Page, scale: float = 1.0):
        self.page = page
        self.scale = scale
        self._image = None

    def _load(self):
        if self._image is not None:
            return self._image
        from PIL import Image  # type: ignore

        pix = self.page.get_pixmap(matrix=fitz.Matrix(self.scale, self.scale), alpha=False)
        self._image = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        return self._image

    def sample(self, rect: fitz.Rect) -> tuple[float, float, float]:
        """Sample a likely background color around a text rectangle.

        PDFs do not expose a single "background color" for arbitrary text. This
        function samples a small ring around the text rectangle and uses a median
        color, which works well for white/solid/light backgrounds and degrades
        gracefully for complex images.
        """
        try:
            image = self._load()
        except Exception:
            return (1.0, 1.0, 1.0)

        w, h = image.size
        s = self.scale
        x0 = max(0, int(rect.x0 * s))
        y0 = max(0, int(rect.y0 * s))
        x1 = min(w - 1, int(rect.x1 * s))
        y1 = min(h - 1, int(rect.y1 * s))
        pad = max(2, int(3 * s))
        points: list[tuple[int, int, int]] = []

        # Four corner/outside strips. Keep sample count bounded for speed.
        candidate_boxes = [
            (x0 - pad, y0 - pad, x0 + pad, y0 + pad),
            (x1 - pad, y0 - pad, x1 + pad, y0 + pad),
            (x0 - pad, y1 - pad, x0 + pad, y1 + pad),
            (x1 - pad, y1 - pad, x1 + pad, y1 + pad),
            (x0, y0 - pad, x1, y0),
            (x0, y1, x1, y1 + pad),
        ]
        for bx0, by0, bx1, by1 in candidate_boxes:
            bx0, by0 = max(0, bx0), max(0, by0)
            bx1, by1 = min(w - 1, bx1), min(h - 1, by1)
            if bx1 <= bx0 or by1 <= by0:
                continue
            step_x = max(1, (bx1 - bx0) // 12)
            step_y = max(1, (by1 - by0) // 4)
            for y in range(by0, by1 + 1, step_y):
                for x in range(bx0, bx1 + 1, step_x):
                    r, g, b = image.getpixel((x, y))[:3]
                    # Prefer non-text-like background pixels when possible.
                    if r + g + b > 60:
                        points.append((r, g, b))

        if not points:
            return (1.0, 1.0, 1.0)
        r = median(p[0] for p in points) / 255.0
        g = median(p[1] for p in points) / 255.0
        b = median(p[2] for p in points) / 255.0
        return (float(r), float(g), float(b))


class FontMeasurer:
    def __init__(self, font_path: str | None = None):
        self.font_path = font_path
        self._font_cache: dict[str, fitz.Font] = {}

    def get_font(self, fontname: str) -> fitz.Font | None:
        key = self.font_path or fontname
        if key in self._font_cache:
            return self._font_cache[key]
        try:
            if self.font_path:
                font = fitz.Font(fontfile=self.font_path)
            else:
                font = fitz.Font(fontname=fontname)
            self._font_cache[key] = font
            return font
        except Exception:
            return None

    def text_length(self, text: str, fontname: str, fontsize: float) -> float:
        font = self.get_font(fontname)
        if font is not None:
            try:
                return float(font.text_length(text, fontsize=fontsize))
            except Exception:
                pass
        # Conservative fallback for unmeasurable fonts/scripts.
        return len(text) * fontsize * 0.56


def _split_long_token(token: str, max_width: float, fontname: str, fontsize: float, measurer: FontMeasurer) -> list[str]:
    if measurer.text_length(token, fontname, fontsize) <= max_width:
        return [token]
    pieces: list[str] = []
    current = ""
    for ch in token:
        trial = current + ch
        if current and measurer.text_length(trial, fontname, fontsize) > max_width:
            pieces.append(current)
            current = ch
        else:
            current = trial
    if current:
        pieces.append(current)
    return pieces


def wrap_text(text: str, max_width: float, fontname: str, fontsize: float, measurer: FontMeasurer) -> list[str]:
    text = normalize_whitespace(text)
    if not text:
        return []
    paragraphs = text.split("\n")
    lines: list[str] = []
    for para in paragraphs:
        # For scripts without spaces, fall back to character wrapping.
        if " " not in para and measurer.text_length(para, fontname, fontsize) > max_width:
            lines.extend(_split_long_token(para, max_width, fontname, fontsize, measurer))
            continue
        current = ""
        for raw_token in para.split(" "):
            tokens = _split_long_token(raw_token, max_width, fontname, fontsize, measurer)
            for token in tokens:
                trial = token if not current else f"{current} {token}"
                if not current or measurer.text_length(trial, fontname, fontsize) <= max_width:
                    current = trial
                else:
                    lines.append(current)
                    current = token
        if current:
            lines.append(current)
    return lines


def fit_text_to_rect(
    text: str,
    rect: fitz.Rect,
    fontname: str,
    original_size: float,
    min_font_size: float,
    measurer: FontMeasurer,
) -> tuple[str, float]:
    width = max(1.0, rect.width - 1.0)
    height = max(1.0, rect.height - 1.0)
    start = max(min_font_size, min(float(original_size), 72.0))
    if height < start * 0.75:
        start = max(min_font_size, height * 0.9)

    size = start
    while size >= min_font_size:
        lines = wrap_text(text, width, fontname, size, measurer)
        needed = len(lines) * size * 1.16
        if needed <= height or size <= min_font_size:
            return "\n".join(lines), size
        size -= 0.5

    lines = wrap_text(text, width, fontname, min_font_size, measurer)
    max_lines = max(1, int(height // (min_font_size * 1.16)))
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        if lines:
            lines[-1] = lines[-1].rstrip() + "…"
    return "\n".join(lines), min_font_size


def draw_text_unit(
    page: fitz.Page,
    src_page: fitz.Page,
    unit: TextUnit,
    translated_text: str,
    options: TranslationOptions,
    sampler: PageBackgroundSampler | None,
    measurer: FontMeasurer,
) -> None:
    rect = unit.rect & page.rect
    if rect.is_empty:
        return

    mask_rect = expand_rect(rect, options.mask_padding, page.rect)
    if options.mask_mode != "none":
        if options.mask_mode == "sampled" and sampler is not None:
            fill = sampler.sample(mask_rect)
        else:
            fill = (1.0, 1.0, 1.0)
        page.draw_rect(mask_rect, color=fill, fill=fill, overlay=True, width=0)

    fontname = estimate_font_style(unit.flags, unit.font_name)
    fontfile = options.font_path if options.font_path else None
    insert_fontname = "customfont" if fontfile else fontname
    target_text = apply_bidi_if_needed(translated_text, options.target_lang)
    fontsize = max(options.min_font_size, min(unit.font_size, options.max_font_size))
    if options.shrink_to_fit:
        prepared_text, fontsize = fit_text_to_rect(target_text, rect, fontname, fontsize, options.min_font_size, measurer)
    else:
        prepared_text = target_text

    align = fitz.TEXT_ALIGN_RIGHT if options.target_lang in RTL_LANGS else fitz.TEXT_ALIGN_LEFT
    try:
        page.insert_textbox(
            rect,
            prepared_text,
            fontname=insert_fontname,
            fontfile=fontfile,
            fontsize=fontsize,
            color=unit.color,
            align=align,
            overlay=True,
        )
    except Exception as exc:
        LOGGER.debug("Custom/styled insert failed (%s); retrying with helv.", exc)
        page.insert_textbox(
            rect,
            prepared_text,
            fontname="helv",
            fontsize=fontsize,
            color=unit.color,
            align=align,
            overlay=True,
        )


def translate_pdf(
    input_pdf: str | Path,
    output_pdf: str | Path,
    translator: BaseTranslator,
    options: TranslationOptions,
    progress_callback: Callable[[ProgressEvent], None] | None = None,
) -> dict:
    """Create a translated PDF while preserving fixed PDF layout as much as possible."""
    input_pdf = Path(input_pdf)
    output_pdf = Path(output_pdf)
    output_pdf.parent.mkdir(parents=True, exist_ok=True)

    src = fitz.open(input_pdf)
    out = fitz.open()
    measurer = FontMeasurer(options.font_path)
    page_indices = set(page_range_to_indices(options.page_range, src.page_count))
    stats = {
        "input": str(input_pdf),
        "output": str(output_pdf),
        "pages": src.page_count,
        "processed_pages": 0,
        "translated_units": 0,
        "skipped_pages": 0,
        "ocr_pages": 0,
    }

    try:
        for page_index in range(src.page_count):
            src_page = src.load_page(page_index)
            out.insert_pdf(src, from_page=page_index, to_page=page_index)
            out_page = out[-1]

            if page_index not in page_indices:
                stats["skipped_pages"] += 1
                continue

            units = extract_ocr_units(src_page, page_index, options.ocr_lang, options.ocr_dpi) if options.use_ocr else extract_text_units(src_page, page_index, options.granularity)
            if options.use_ocr:
                stats["ocr_pages"] += 1
            units = [u for u in units if normalize_whitespace(u.text)]
            if progress_callback:
                progress_callback(ProgressEvent(page_index + 1, src.page_count, len(units), "translating"))

            translated = translator.translate_many([u.text for u in units])
            sampler = PageBackgroundSampler(src_page, scale=1.0) if options.mask_mode == "sampled" else None
            for unit, text in zip(units, translated):
                draw_text_unit(out_page, src_page, unit, text, options, sampler, measurer)
                stats["translated_units"] += 1

            stats["processed_pages"] += 1
            if progress_callback:
                progress_callback(ProgressEvent(page_index + 1, src.page_count, len(units), "rendered"))

        # garbage=4 and deflate keep output smaller; clean=True normalizes content streams.
        out.save(output_pdf, garbage=4, deflate=True, clean=True)
    finally:
        out.close()
        src.close()
        translator.cache.save()
    return stats
