"""Translation provider abstraction.

The project deliberately supports multiple providers because PDF layout work and
machine translation are separate problems. You can start with Deep Translator for
quick experiments, use LibreTranslate for self-hosted/private workflows, or use
OpenAI for high quality commercial translation.
"""

from __future__ import annotations

import logging
import os
import time
from abc import ABC, abstractmethod
from typing import Iterable

import requests

from .utils import TranslationCache, normalize_whitespace

LOGGER = logging.getLogger("pdf_layout_translator")


class TranslationError(RuntimeError):
    pass


class BaseTranslator(ABC):
    name = "base"

    def __init__(self, source_lang: str = "auto", target_lang: str = "en", cache: TranslationCache | None = None):
        self.source_lang = source_lang or "auto"
        self.target_lang = target_lang or "en"
        self.cache = cache or TranslationCache(None)

    @abstractmethod
    def _translate_one_uncached(self, text: str) -> str:
        raise NotImplementedError

    def translate_one(self, text: str) -> str:
        clean = normalize_whitespace(text)
        if not clean:
            return text
        cached = self.cache.get(self.name, self.source_lang, self.target_lang, clean)
        if cached is not None:
            return cached
        translated = self._translate_one_uncached(clean)
        translated = normalize_whitespace(translated) or clean
        self.cache.set(self.name, self.source_lang, self.target_lang, clean, translated)
        return translated

    def translate_many(self, texts: Iterable[str], delay: float = 0.0) -> list[str]:
        out: list[str] = []
        for text in texts:
            try:
                out.append(self.translate_one(text))
            except Exception as exc:
                LOGGER.exception("Translation failed, keeping original text: %s", exc)
                out.append(text)
            if delay > 0:
                time.sleep(delay)
        self.cache.save()
        return out


class NoOpTranslator(BaseTranslator):
    """Debug translator: keeps text unchanged."""

    name = "noop"

    def _translate_one_uncached(self, text: str) -> str:
        return text


class PseudoTranslator(BaseTranslator):
    """Debug translator: visibly marks text without any network call."""

    name = "pseudo"

    def _translate_one_uncached(self, text: str) -> str:
        return f"[{self.target_lang}] {text}"


class DeepTranslatorGoogle(BaseTranslator):
    """GoogleTranslator backend from deep-translator.

    This is convenient for prototypes. For production or private documents, use a
    provider with an explicit API contract such as LibreTranslate, DeepL, Google
    Cloud Translation, Azure Translator, or OpenAI.
    """

    name = "deep-google"

    def __init__(self, source_lang: str = "auto", target_lang: str = "en", cache: TranslationCache | None = None):
        super().__init__(source_lang, target_lang, cache)
        try:
            from deep_translator import GoogleTranslator  # type: ignore
        except Exception as exc:
            raise TranslationError("Install deep-translator to use provider='deep-google'.") from exc
        source = self.source_lang if self.source_lang != "auto" else "auto"
        self._client = GoogleTranslator(source=source, target=self.target_lang)

    def _translate_one_uncached(self, text: str) -> str:
        return self._client.translate(text)


class LibreTranslateBackend(BaseTranslator):
    name = "libretranslate"

    def __init__(
        self,
        source_lang: str = "auto",
        target_lang: str = "en",
        cache: TranslationCache | None = None,
        endpoint: str | None = None,
        api_key: str | None = None,
        timeout: int = 90,
    ):
        super().__init__(source_lang, target_lang, cache)
        self.endpoint = (endpoint or os.getenv("LIBRETRANSLATE_URL") or "http://localhost:5000").rstrip("/")
        self.api_key = api_key if api_key is not None else os.getenv("LIBRETRANSLATE_API_KEY", "")
        self.timeout = timeout

    def _translate_one_uncached(self, text: str) -> str:
        payload = {
            "q": text,
            "source": self.source_lang if self.source_lang != "auto" else "auto",
            "target": self.target_lang,
            "format": "text",
        }
        if self.api_key:
            payload["api_key"] = self.api_key
        resp = requests.post(f"{self.endpoint}/translate", data=payload, timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json()
        return data.get("translatedText", text)


class OpenAITranslator(BaseTranslator):
    name = "openai"

    def __init__(
        self,
        source_lang: str = "auto",
        target_lang: str = "en",
        cache: TranslationCache | None = None,
        model: str | None = None,
    ):
        super().__init__(source_lang, target_lang, cache)
        try:
            from openai import OpenAI  # type: ignore
        except Exception as exc:
            raise TranslationError("Install openai and set OPENAI_API_KEY to use provider='openai'.") from exc
        self.client = OpenAI()
        self.model = model or os.getenv("OPENAI_TRANSLATION_MODEL", "gpt-4.1-mini")

    def _translate_one_uncached(self, text: str) -> str:
        source = "the source language" if self.source_lang == "auto" else self.source_lang
        prompt = (
            f"Translate the following text from {source} to {self.target_lang}. "
            "Preserve numbers, punctuation, URLs, names, and line breaks as much as possible. "
            "Return only the translated text."
        )
        # Chat Completions is broadly supported across current OpenAI SDK versions.
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": text},
            ],
            temperature=0.1,
        )
        return response.choices[0].message.content or text


PROVIDERS = {
    "noop": NoOpTranslator,
    "pseudo": PseudoTranslator,
    "deep-google": DeepTranslatorGoogle,
    "libretranslate": LibreTranslateBackend,
    "openai": OpenAITranslator,
}


def build_translator(
    provider: str,
    source_lang: str,
    target_lang: str,
    cache: TranslationCache | None = None,
    libretranslate_url: str | None = None,
    libretranslate_api_key: str | None = None,
    openai_model: str | None = None,
) -> BaseTranslator:
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown provider '{provider}'. Choose one of: {', '.join(PROVIDERS)}")
    if provider == "libretranslate":
        return LibreTranslateBackend(source_lang, target_lang, cache, libretranslate_url, libretranslate_api_key)
    if provider == "openai":
        return OpenAITranslator(source_lang, target_lang, cache, openai_model)
    return PROVIDERS[provider](source_lang, target_lang, cache)
