# PDF Layout Translator

A Python project that accepts a PDF, a target language, and generates a translated PDF while trying to preserve:

- same page size
- same text positions
- same images
- same tables and lines
- similar font size
- similar font style
- same overall fixed-page design

This project is built around a realistic PDF rule: **PDFs are not Word documents**. Most PDFs store text as positioned drawing operations, so perfect 100% layout and font preservation is not possible for every file. This app aims for **layout-preserving translation**.

## How it works

1. Opens the original PDF with PyMuPDF.
2. Copies every original page into a new PDF, preserving page size and original design.
3. Extracts text rectangles from each page.
4. Translates each text unit using your selected provider.
5. Covers the original text area using either sampled background color or white fill.
6. Inserts translated text into the same rectangle with shrink-to-fit logic.
7. Saves a translated PDF.

Because images, table borders, vector graphics, and page background are copied from the original page, the result usually preserves the overall design much better than PDF-to-Word-to-PDF workflows.

## Project files

```text
pdf_layout_translator/
├── app.py                         # Streamlit web app
├── main.py                        # CLI main file
├── requirements.txt               # Python dependencies
├── .streamlit/config.toml         # Larger upload limit config
├── pdf_translator/
│   ├── __init__.py
│   ├── extractor.py               # PDF/OCR text extraction
│   ├── languages.py               # Language list and RTL metadata
│   ├── renderer.py                # Layout-preserving PDF writer
│   ├── translation.py             # Translation backends
│   └── utils.py                   # Helpers, cache, page ranges
├── tests/
│   └── test_utils.py
└── examples/
    └── run_cli_example.sh
```

## Install

Python 3.10+ is recommended.

```bash
cd pdf_layout_translator
python -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

## Run the web app

```bash
streamlit run app.py
```

Then upload a PDF, choose a target language, and click **Translate PDF**.

## Run from command line

```bash
python main.py input.pdf output_hi.pdf --target hi --provider deep-google
```

Test without network/API calls:

```bash
python main.py input.pdf test.pdf --target fr --provider pseudo --pages 1-2
```

Use LibreTranslate self-hosted:

```bash
python main.py input.pdf output_es.pdf --target es --provider libretranslate --libretranslate-url http://localhost:5000
```

Use OpenAI:

```bash
export OPENAI_API_KEY="your_api_key_here"
python main.py input.pdf output_de.pdf --target de --provider openai --openai-model gpt-4.1-mini
```

## Translation providers

| Provider | Best for | Notes |
|---|---|---|
| `deep-google` | Quick tests | Uses `deep-translator`. Convenient, but not ideal for confidential production files. |
| `libretranslate` | Private/self-hosted use | Run your own LibreTranslate server. |
| `openai` | High-quality translation | Requires `OPENAI_API_KEY`. |
| `pseudo` | Testing layout only | Prefixes text with target code, no network. |
| `noop` | Debug | Keeps original text unchanged. |

## Large PDF support

The app is designed to work page by page, with translation caching and page-range processing. Still, no application can honestly promise unlimited PDF size regardless of hardware. Real limits depend on:

- available RAM and disk
- PDF complexity
- number of pages
- translation API limits/rate limits
- font availability
- OCR cost if using scanned PDFs

For very large PDFs, first test a page range:

```bash
python main.py huge.pdf huge_test.pdf --target hi --provider pseudo --pages 1-3
```

Then run the full document once settings look correct.

## Best settings

### Reports / books / paragraphs

Use:

```bash
--granularity block
```

This gives better translation quality because complete blocks are translated together.

### Invoices / forms / tables

Use:

```bash
--granularity line
```

This preserves cell-level positions better.

### Maximum geometric faithfulness

Use:

```bash
--granularity span
```

This is closest to the original text geometry, but translation quality may be worse because phrases are split too much.

## Fonts for non-Latin languages

PDF fonts are often embedded, protected, or subsetted. The app cannot reuse protected/subset fonts as a general guarantee.

For Hindi, Bengali, Tamil, Telugu, Arabic, Chinese, Japanese, Korean, etc., install or upload a font that supports the target language.

CLI example:

```bash
python main.py input.pdf output_hi.pdf --target hi --font /path/to/NotoSansDevanagari-Regular.ttf
```

Web app: use the **Upload a TTF/OTF font** field.

This ZIP does not include font files.

## Scanned PDFs / OCR mode

Normal PDF text extraction only works when the PDF contains real selectable text. If it is image-only, install Tesseract OCR and run:

```bash
python main.py scanned.pdf scanned_hi.pdf --target hi --ocr --ocr-lang eng --font /path/to/target-language-font.ttf
```

OCR mode is useful but less accurate than real PDF text extraction.

## Known limitations

- Perfect 100% same layout is impossible for all PDFs.
- Long translations may need smaller fonts or may still overflow tight boxes.
- Text over complex image backgrounds may show imperfect cover boxes.
- Rotated, curved, or transformed text is difficult to reconstruct perfectly.
- Protected/subset embedded fonts may not be reusable.
- Some annotations, forms, layers, and interactive objects may require separate handling.
- OCR quality depends on scan quality and installed Tesseract languages.

## Development tests

```bash
pytest
```

## Recommended workflow for serious PDFs

1. Test with `--provider pseudo --pages 1-2` to check layout behavior.
2. If the PDF has tables/forms, switch to `--granularity line`.
3. If the target language needs special glyphs, provide a TTF/OTF font.
4. Run with your real provider.
5. Visually review the output PDF.

