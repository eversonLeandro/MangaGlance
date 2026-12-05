"""Cliente de traducción contextual de baja latencia con Google Gemini (modo Híbrido y Visión)."""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class TranslationSchema(BaseModel):
    """Esquema JSON estricto compartido por ambos modos (Híbrido y Visión)."""

    target_word: str = Field(
        description=(
            "La palabra exacta en inglés (o phrasal verb/expresión corta si forma una unidad "
            "inseparable) ubicada bajo el cursor."
        )
    )
    translation: str = Field(
        description=(
            "Traducción concisa y natural al idioma destino estrictamente según el contexto "
            "del diálogo de manga."
        )
    )
    context_note: str = Field(
        default="",
        description=(
            "Definición o matiz ultra corto (máximo 1 línea, <= 75 caracteres) SOLO si es "
            "modismo, phrasal verb, jerga o matiz importante; de lo contrario cadena vacía."
        ),
    )


@dataclass(slots=True)
class TranslationResult:
    """Resultado enriquecido de traducción listo para mostrar en el tooltip y enviar a Anki."""

    target_word: str
    translation: str
    context_note: str
    source_sentence: str
    mode_used: str
    llm_ms: float


class MangaTranslator:
    """Traductor desacoplado con conexión HTTP persistente y caché LRU en memoria."""

    def __init__(
        self,
        api_key: str,
        hybrid_model: str = "gemini-3.5-flash-lite",
        vision_model: str = "gemini-3.8-flash",
        target_language: str = "español",
        cache_size: int = 256,
    ) -> None:
        if not api_key or api_key.strip() in {"", "tu_api_key_aqui"}:
            raise ValueError(
                "GEMINI_API_KEY no configurada. Crea un archivo .env a partir de .env.example."
            )

        self.hybrid_model = hybrid_model.strip()
        self.vision_model = vision_model.strip()
        self.target_language = target_language.strip() or "español"
        self._cache_size = max(16, int(cache_size))
        self._cache: OrderedDict[tuple[str, str], TranslationSchema] = OrderedDict()
        self._cache_lock = threading.Lock()

        # Reutilizar un único cliente mantiene vivas las conexiones TLS/HTTP2 (ahorra ~150-300ms)
        self._client = genai.Client(api_key=api_key.strip())

        self._hybrid_system = (
            f"Eres un traductor experto de manga del inglés al {self.target_language}. "
            "Recibirás una palabra objetivo y la frase completa del globo de texto. "
            "Traduce la palabra objetivo al español de forma natural y fiel al contexto. "
            "Si la palabra forma parte de un phrasal verb o expresión idiomática en la frase "
            "(ej. 'give' en 'don't give up'), incluye la expresión completa en target_word "
            "y agrega una nota de máximo 1 línea (<=75 caracteres) en context_note. "
            "Si es una palabra común sin matiz idiomático, deja context_note como cadena vacía ''. "
            "Responde únicamente con el JSON solicitado."
        )

        self._vision_system = (
            f"Eres un lector OCR y traductor experto de manga del inglés al {self.target_language}. "
            "Recibirás un recorte pequeño de un globo de manga. Las pequeñas marcas rojas en los "
            "bordes (si existen) y el centro exacto de la imagen señalan la palabra bajo el cursor. "
            "Identifica esa palabra (o phrasal verb si corresponde), tradúcela en el contexto del "
            "globo visible y añade context_note (<=75 caracteres) solo si es modismo, phrasal verb "
            "o jerga; de lo contrario ''. Si no hay texto legible, devuelve target_word vacío ''. "
            "Responde únicamente con el JSON solicitado."
        )

        self._box_text_system = (
            f"Eres un traductor experto de manga del inglés al {self.target_language}. "
            "Recibirás el texto en inglés extraído de un recuadro que el lector seleccionó "
            "(puede ser una palabra, una expresión o un globo de diálogo completo). "
            "En target_word devuelve el texto seleccionado limpio y corregido de posibles errores "
            "leves de OCR (si es largo, mantén la frase completa tal cual). "
            "En translation devuelve su traducción natural y fiel al español para manga. "
            "En context_note añade una nota ultra corta (<=75 caracteres) SOLO si contiene un "
            "modismo, phrasal verb, jerga o matiz importante; de lo contrario ''. "
            "Responde únicamente con el JSON solicitado."
        )

        self._box_vision_system = (
            f"Eres un lector OCR y traductor experto de manga del inglés al {self.target_language}. "
            "Recibirás exactamente el recuadro de manga que el usuario seleccionó (puede contener "
            "una palabra, expresión o un globo completo). Lee TODO el texto en inglés del recuadro "
            "en target_word, tradúcelo de forma natural al español en translation, y añade "
            "context_note (<=75 caracteres) solo si hay modismo, phrasal verb o matiz relevante; "
            "de lo contrario ''. Si no hay texto legible, devuelve target_word vacío ''. "
            "Responde únicamente con el JSON solicitado."
        )

    def _cache_get(self, key: tuple[str, str]) -> TranslationSchema | None:
        with self._cache_lock:
            hit = self._cache.get(key)
            if hit is not None:
                self._cache.move_to_end(key)
            return hit

    def _cache_put(self, key: tuple[str, str], value: TranslationSchema) -> None:
        with self._cache_lock:
            self._cache[key] = value
            self._cache.move_to_end(key)
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)

    @staticmethod
    def _parse_response(response) -> TranslationSchema:
        """Extrae y valida el esquema JSON estricto desde la respuesta de Gemini."""
        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, TranslationSchema):
            return parsed

        text = (getattr(response, "text", None) or "").strip()
        if not text:
            raise RuntimeError("Respuesta vacía de Gemini.")
        return TranslationSchema.model_validate(json.loads(text))

    def translate_text(self, target_word: str, context_sentence: str) -> TranslationResult:
        """Modo Híbrido Rápido: envía únicamente texto extraído por RapidOCR."""
        t0 = time.perf_counter()
        clean_word = target_word.strip()
        clean_sentence = context_sentence.strip()

        cache_key = (clean_word.lower(), clean_sentence.lower())
        cached = self._cache_get(cache_key)
        if cached is not None:
            return TranslationResult(
                target_word=cached.target_word,
                translation=cached.translation,
                context_note=cached.context_note,
                source_sentence=clean_sentence,
                mode_used="cache",
                llm_ms=(time.perf_counter() - t0) * 1000.0,
            )

        user_prompt = f'Palabra: "{clean_word}"\nGlobo: "{clean_sentence}"'

        response = self._client.models.generate_content(
            model=self.hybrid_model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=self._hybrid_system,
                response_mime_type="application/json",
                response_schema=TranslationSchema,
                temperature=0.1,
                max_output_tokens=160,
            ),
        )

        payload = self._parse_response(response)
        self._cache_put(cache_key, payload)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        return TranslationResult(
            target_word=payload.target_word.strip() or clean_word,
            translation=payload.translation.strip(),
            context_note=payload.context_note.strip(),
            source_sentence=clean_sentence,
            mode_used="hybrid",
            llm_ms=elapsed_ms,
        )

    def translate_image(
        self,
        image_bytes: bytes,
        mime_type: str,
        rel_x: int,
        rel_y: int,
        width: int,
        height: int,
        is_fallback: bool = False,
    ) -> TranslationResult:
        """Modo Visión Directa: envía el recorte WebP/JPEG comprimido al modelo multimodal."""
        t0 = time.perf_counter()
        x_pct = round((rel_x / max(width, 1)) * 100)
        y_pct = round((rel_y / max(height, 1)) * 100)

        prompt = (
            f"El cursor apunta al punto ({x_pct}% horizontal, {y_pct}% vertical), "
            "alineado con las marcas rojas de los bordes. Traduce esa palabra en contexto."
        )

        image_part = types.Part.from_bytes(data=image_bytes, mime_type=mime_type)
        response = self._client.models.generate_content(
            model=self.vision_model,
            contents=[image_part, prompt],
            config=types.GenerateContentConfig(
                system_instruction=self._vision_system,
                response_mime_type="application/json",
                response_schema=TranslationSchema,
                temperature=0.1,
                max_output_tokens=160,
            ),
        )

        payload = self._parse_response(response)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        return TranslationResult(
            target_word=payload.target_word.strip(),
            translation=payload.translation.strip(),
            context_note=payload.context_note.strip(),
            source_sentence="",
            mode_used="vision (fallback)" if is_fallback else "vision",
            llm_ms=elapsed_ms,
        )

    def translate_selection(self, selected_text: str) -> TranslationResult:
        """Modo Híbrido para recuadro: traduce la palabra, frase o globo completo seleccionado."""
        t0 = time.perf_counter()
        clean_text = selected_text.strip()

        cache_key = ("__box__", clean_text.lower())
        cached = self._cache_get(cache_key)
        if cached is not None:
            return TranslationResult(
                target_word=cached.target_word,
                translation=cached.translation,
                context_note=cached.context_note,
                source_sentence=clean_text,
                mode_used="cache",
                llm_ms=(time.perf_counter() - t0) * 1000.0,
            )

        user_prompt = f'Texto seleccionado: "{clean_text}"'
        response = self._client.models.generate_content(
            model=self.hybrid_model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=self._box_text_system,
                response_mime_type="application/json",
                response_schema=TranslationSchema,
                temperature=0.1,
                max_output_tokens=260,
            ),
        )

        payload = self._parse_response(response)
        self._cache_put(cache_key, payload)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        return TranslationResult(
            target_word=payload.target_word.strip() or clean_text,
            translation=payload.translation.strip(),
            context_note=payload.context_note.strip(),
            source_sentence=clean_text,
            mode_used="hybrid",
            llm_ms=elapsed_ms,
        )

    def translate_image_box(
        self,
        image_bytes: bytes,
        mime_type: str,
        is_fallback: bool = False,
    ) -> TranslationResult:
        """Modo Visión Directa para recuadro: lee y traduce todo el texto dentro de la selección."""
        t0 = time.perf_counter()
        image_part = types.Part.from_bytes(data=image_bytes, mime_type=mime_type)
        response = self._client.models.generate_content(
            model=self.vision_model,
            contents=[image_part, "Lee y traduce todo el texto en inglés de este recuadro."],
            config=types.GenerateContentConfig(
                system_instruction=self._box_vision_system,
                response_mime_type="application/json",
                response_schema=TranslationSchema,
                temperature=0.1,
                max_output_tokens=260,
            ),
        )

        payload = self._parse_response(response)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        detected = payload.target_word.strip()

        return TranslationResult(
            target_word=detected,
            translation=payload.translation.strip(),
            context_note=payload.context_note.strip(),
            source_sentence=detected,
            mode_used="vision (fallback)" if is_fallback else "vision",
            llm_ms=elapsed_ms,
        )
