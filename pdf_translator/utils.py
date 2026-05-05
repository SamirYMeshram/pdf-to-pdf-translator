"""Utility helpers for layout-preserving PDF translation."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Iterable

import fitz  # PyMuPDF

LOGGER = logging.getLogger("pdf_layout_translator")


def setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(level=level, format="%(asctime)s | %(levelname)s | %(message)s")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()


def normalize_whitespace(text: str) -> str:
    text = text.replace("\x00", "")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def is_probably_empty(text: str) -> bool:
    stripped = re.sub(r"[\W_]+", "", text or "", flags=re.UNICODE)
    return not stripped


def int_color_to_rgb(color: int | None) -> tuple[float, float, float]:
    if color is None:
        return (0.0, 0.0, 0.0)
    try:
        r = ((int(color) >> 16) & 255) / 255.0
        g = ((int(color) >> 8) & 255) / 255.0
        b = (int(color) & 255) / 255.0
        return (r, g, b)
    except Exception:
        return (0.0, 0.0, 0.0)


def expand_rect(rect: fitz.Rect, amount: float, page_rect: fitz.Rect) -> fitz.Rect:
    out = fitz.Rect(rect.x0 - amount, rect.y0 - amount, rect.x1 + amount, rect.y1 + amount)
    return out & page_rect


def safe_filename(name: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return name or "translated"


class TranslationCache:
    """Small JSON cache to support resume/retry and avoid repeated API calls."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else None
        self.data: dict[str, str] = {}
        if self.path and self.path.exists():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception as exc:
                LOGGER.warning("Could not read cache %s: %s", self.path, exc)
                self.data = {}

    def make_key(self, provider: str, source_lang: str, target_lang: str, text: str) -> str:
        return f"{provider}:{source_lang}:{target_lang}:{sha256_text(text)}"

    def get(self, provider: str, source_lang: str, target_lang: str, text: str) -> str | None:
        return self.data.get(self.make_key(provider, source_lang, target_lang, text))

    def set(self, provider: str, source_lang: str, target_lang: str, text: str, translated: str) -> None:
        self.data[self.make_key(provider, source_lang, target_lang, text)] = translated

    def save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)


def chunk_iterable(items: list[Any], size: int) -> Iterable[list[Any]]:
    if size <= 0:
        yield items
        return
    for i in range(0, len(items), size):
        yield items[i : i + size]


def page_range_to_indices(spec: str | None, page_count: int) -> list[int]:
    """Parse 1-based page range specs like '1-3,7,10-' into 0-based indices."""
    if not spec:
        return list(range(page_count))
    result: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            left, right = part.split("-", 1)
            start = int(left) if left.strip() else 1
            end = int(right) if right.strip() else page_count
        else:
            start = end = int(part)
        start = max(1, start)
        end = min(page_count, end)
        if start <= end:
            result.update(range(start - 1, end))
    return sorted(result)


def estimate_font_style(flags: int = 0, font_name: str = "") -> str:
    """Map source font hints to a built-in PDF font family when no TTF is supplied."""
    lower = (font_name or "").lower()
    is_mono = "mono" in lower or "cour" in lower or bool(flags & 8)
    is_serif = "times" in lower or "serif" in lower or "roman" in lower
    bold = bool(flags & 16) or "bold" in lower
    italic = bool(flags & 2) or "italic" in lower or "oblique" in lower
    if is_mono:
        if bold and italic:
            return "cobo"
        if bold:
            return "cob"
        if italic:
            return "coi"
        return "cour"
    if is_serif:
        if bold and italic:
            return "tibi"
        if bold:
            return "tib"
        if italic:
            return "tii"
        return "tiro"
    if bold and italic:
        return "hebi"
    if bold:
        return "hebo"
    if italic:
        return "heit"
    return "helv"


def apply_bidi_if_needed(text: str, target_lang: str) -> str:
    """Best-effort shaping for Arabic/Persian/Urdu/Hebrew if optional packages exist."""
    if target_lang not in {"ar", "fa", "ur", "he"}:
        return text
    try:
        if target_lang in {"ar", "fa", "ur"}:
            import arabic_reshaper  # type: ignore
            text = arabic_reshaper.reshape(text)
        from bidi.algorithm import get_display  # type: ignore
        return get_display(text)
    except Exception:
        return text


def describe_pdf(path: str | Path) -> dict[str, Any]:
    doc = fitz.open(path)
    try:
        return {
            "page_count": doc.page_count,
            "metadata": doc.metadata,
            "is_encrypted": doc.is_encrypted,
            "needs_pass": doc.needs_pass,
        }
    finally:
        doc.close()
