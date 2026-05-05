"""Streamlit UI for layout-preserving PDF translation.

Run:
    streamlit run app.py
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import streamlit as st

from pdf_translator.languages import LANGUAGES
from pdf_translator.renderer import TranslationOptions, translate_pdf
from pdf_translator.translation import build_translator
from pdf_translator.utils import TranslationCache, describe_pdf, safe_filename

st.set_page_config(page_title="PDF Layout Translator", page_icon="📄", layout="wide")
st.title("📄 PDF Layout Translator")
st.caption("Translate a PDF while preserving page size, images, tables, and fixed-position design as closely as possible.")

with st.sidebar:
    st.header("Translation")
    provider = st.selectbox(
        "Provider",
        ["deep-google", "libretranslate", "openai", "pseudo", "noop"],
        index=0,
        help="Use pseudo/noop for testing without network/API calls.",
    )
    source_lang = st.selectbox("Source language", list(LANGUAGES.keys()), format_func=lambda x: f"{LANGUAGES[x]} ({x})", index=0)
    target_lang = st.selectbox("Target language", [k for k in LANGUAGES.keys() if k != "auto"], format_func=lambda x: f"{LANGUAGES[x]} ({x})", index=1)

    st.header("Layout")
    granularity = st.selectbox(
        "Translation unit",
        ["block", "line", "span"],
        index=0,
        help="Block = better translation. Line/span = more faithful table/cell positions.",
    )
    mask_mode = st.selectbox("Text cover mode", ["sampled", "white", "none"], index=0)
    min_font_size = st.slider("Minimum font size", min_value=3.0, max_value=12.0, value=5.0, step=0.5)
    mask_padding = st.slider("Text cover padding", min_value=0.0, max_value=3.0, value=0.75, step=0.25)
    page_range = st.text_input("Pages to process", value="", placeholder="Example: 1-5,8,10-")

    st.header("Optional font / OCR")
    font_file = st.file_uploader("Upload a TTF/OTF font for non-Latin output", type=["ttf", "otf"], accept_multiple_files=False)
    use_ocr = st.checkbox("OCR mode for scanned PDFs", value=False)
    ocr_lang = st.text_input("Tesseract OCR language", value="eng", disabled=not use_ocr)

    st.header("Provider settings")
    libre_url = st.text_input("LibreTranslate URL", value=os.getenv("LIBRETRANSLATE_URL", "http://localhost:5000"))
    libre_key = st.text_input("LibreTranslate API key", value=os.getenv("LIBRETRANSLATE_API_KEY", ""), type="password")
    openai_model = st.text_input("OpenAI model", value=os.getenv("OPENAI_TRANSLATION_MODEL", "gpt-4.1-mini"))

uploaded = st.file_uploader("Upload PDF", type=["pdf"], accept_multiple_files=False)

if uploaded:
    st.success(f"Loaded: {uploaded.name}")
    col1, col2 = st.columns([1, 1])

    with tempfile.TemporaryDirectory(prefix="pdf_layout_translator_") as tmpdir:
        tmpdir_path = Path(tmpdir)
        input_path = tmpdir_path / safe_filename(uploaded.name)
        input_path.write_bytes(uploaded.getvalue())

        font_path = None
        if font_file is not None:
            font_path = str(tmpdir_path / safe_filename(font_file.name))
            Path(font_path).write_bytes(font_file.getvalue())

        try:
            info = describe_pdf(input_path)
            with col1:
                st.subheader("PDF info")
                st.write(f"Pages: **{info['page_count']}**")
                st.write(f"Encrypted: **{info['is_encrypted']}**")
                st.write(f"Needs password: **{info['needs_pass']}**")
            if info.get("needs_pass"):
                st.error("This PDF is encrypted and needs a password. Decrypt it first, then upload again.")
                st.stop()
        except Exception as exc:
            st.error(f"Could not read PDF: {exc}")
            st.stop()

        with col2:
            st.subheader("Important limitation")
            st.info(
                "PDFs are fixed-layout drawing instructions, not editable Word files. "
                "This app preserves the original page as the base layer, covers detected text, "
                "and writes translated text into the same boxes. Complex backgrounds, protected fonts, "
                "rotated text, and long translations may need manual review."
            )

        if st.button("Translate PDF", type="primary"):
            output_name = Path(uploaded.name).with_suffix("").name + f"_{target_lang}_translated.pdf"
            output_path = tmpdir_path / safe_filename(output_name)
            cache_path = tmpdir_path / "translation_cache.json"
            progress = st.progress(0)
            status = st.empty()

            def update(evt):
                progress.progress(evt.current_page / max(1, evt.total_pages))
                status.write(f"Page {evt.current_page}/{evt.total_pages}: {evt.message} ({evt.units_on_page} text units)")

            try:
                cache = TranslationCache(cache_path)
                translator = build_translator(
                    provider=provider,
                    source_lang=source_lang,
                    target_lang=target_lang,
                    cache=cache,
                    libretranslate_url=libre_url,
                    libretranslate_api_key=libre_key,
                    openai_model=openai_model,
                )
                options = TranslationOptions(
                    source_lang=source_lang,
                    target_lang=target_lang,
                    granularity=granularity,
                    mask_mode=mask_mode,
                    mask_padding=mask_padding,
                    min_font_size=min_font_size,
                    font_path=font_path,
                    page_range=page_range.strip() or None,
                    use_ocr=use_ocr,
                    ocr_lang=ocr_lang,
                )
                stats = translate_pdf(input_path, output_path, translator, options, progress_callback=update)
                progress.progress(1.0)
                st.success("Done. Download your translated PDF below.")
                st.json(stats)
                st.download_button(
                    "Download translated PDF",
                    data=output_path.read_bytes(),
                    file_name=output_path.name,
                    mime="application/pdf",
                )
            except Exception as exc:
                st.exception(exc)
else:
    st.warning("Upload a PDF to begin.")

with st.expander("Tips for best results"):
    st.markdown(
        """
- For Hindi, Arabic, Chinese, Japanese, Korean, and other non-Latin scripts, upload a TTF/OTF font that supports the target language.
- Use **line** mode for invoices, forms, and tables. Use **block** mode for reports and paragraphs.
- Use **OCR mode** only for scanned/image-only PDFs and install the Tesseract system binary first.
- Very large PDFs should be processed by page ranges first, then in full after you confirm the settings.
"""
    )
