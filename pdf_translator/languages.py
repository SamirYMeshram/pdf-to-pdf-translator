"""Language metadata used by the UI and translators.

The codes follow common ISO 639-1 / provider conventions. Some providers may
support more languages than this curated list. Add to this dictionary as needed.
"""

LANGUAGES = {
    "auto": "Auto detect",
    "en": "English",
    "hi": "Hindi",
    "bn": "Bengali",
    "ta": "Tamil",
    "te": "Telugu",
    "mr": "Marathi",
    "gu": "Gujarati",
    "kn": "Kannada",
    "ml": "Malayalam",
    "pa": "Punjabi",
    "ur": "Urdu",
    "ar": "Arabic",
    "zh-CN": "Chinese (Simplified)",
    "zh-TW": "Chinese (Traditional)",
    "ja": "Japanese",
    "ko": "Korean",
    "fr": "French",
    "de": "German",
    "es": "Spanish",
    "pt": "Portuguese",
    "it": "Italian",
    "ru": "Russian",
    "tr": "Turkish",
    "id": "Indonesian",
    "vi": "Vietnamese",
    "th": "Thai",
    "fa": "Persian",
    "he": "Hebrew",
}

RTL_LANGS = {"ar", "fa", "he", "ur"}


def language_label(code: str) -> str:
    return LANGUAGES.get(code, code)
