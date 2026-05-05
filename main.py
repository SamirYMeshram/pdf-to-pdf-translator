"""Command-line entry point for PDF Layout Translator.

Examples:
    python main.py input.pdf output_hi.pdf --target hi --provider deep-google
    python main.py input.pdf output_es.pdf --target es --provider libretranslate --libretranslate-url http://localhost:5000
    python main.py input.pdf test.pdf --provider pseudo --target fr --pages 1-2
"""

from __future__ import annotations

import argparse
from pathlib import Path

from pdf_translator.renderer import ProgressEvent, TranslationOptions, translate_pdf
from pdf_translator.translation import build_translator
from pdf_translator.utils import TranslationCache, setup_logging


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Translate a PDF while preserving layout as much as possible.")
    parser.add_argument("input_pdf", help="Path to source PDF")
    parser.add_argument("output_pdf", help="Path to translated PDF")
    parser.add_argument("--provider", default="deep-google", choices=["deep-google", "libretranslate", "openai", "pseudo", "noop"])
    parser.add_argument("--source", default="auto", help="Source language code, or auto")
    parser.add_argument("--target", required=True, help="Target language code, e.g. hi, es, fr")
    parser.add_argument("--granularity", default="block", choices=["block", "line", "span"], help="Text unit granularity")
    parser.add_argument("--mask-mode", default="sampled", choices=["sampled", "white", "none"], help="How to cover source text")
    parser.add_argument("--mask-padding", type=float, default=0.75)
    parser.add_argument("--min-font-size", type=float, default=5.0)
    parser.add_argument("--font", dest="font_path", default=None, help="Path to TTF/OTF font for target language")
    parser.add_argument("--pages", default=None, help="1-based page ranges, e.g. '1-3,8,10-'")
    parser.add_argument("--cache", default=".translation_cache.json", help="JSON cache path")
    parser.add_argument("--ocr", action="store_true", help="Use OCR mode for scanned PDFs")
    parser.add_argument("--ocr-lang", default="eng", help="Tesseract language code for OCR")
    parser.add_argument("--libretranslate-url", default=None)
    parser.add_argument("--libretranslate-api-key", default=None)
    parser.add_argument("--openai-model", default=None)
    parser.add_argument("--verbose", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    setup_logging(args.verbose)
    cache = TranslationCache(args.cache)
    translator = build_translator(
        provider=args.provider,
        source_lang=args.source,
        target_lang=args.target,
        cache=cache,
        libretranslate_url=args.libretranslate_url,
        libretranslate_api_key=args.libretranslate_api_key,
        openai_model=args.openai_model,
    )
    options = TranslationOptions(
        source_lang=args.source,
        target_lang=args.target,
        granularity=args.granularity,
        mask_mode=args.mask_mode,
        mask_padding=args.mask_padding,
        min_font_size=args.min_font_size,
        font_path=args.font_path,
        page_range=args.pages,
        use_ocr=args.ocr,
        ocr_lang=args.ocr_lang,
    )

    def progress(evt: ProgressEvent) -> None:
        print(f"Page {evt.current_page}/{evt.total_pages}: {evt.message} ({evt.units_on_page} units)")

    stats = translate_pdf(Path(args.input_pdf), Path(args.output_pdf), translator, options, progress)
    print("Done:")
    for key, value in stats.items():
        print(f"  {key}: {value}")


if __name__ == "__main__":
    main()
