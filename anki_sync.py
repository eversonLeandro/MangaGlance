"""Integración opcional con Anki mediante AnkiConnect (http://localhost:8765)."""

from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass

import requests

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class AnkiSyncResult:
    """Resultado de un intento de guardado en Anki."""

    ok: bool
    status: str  # "saved" | "duplicate" | "offline" | "error"
    message: str


class AnkiSyncClient:
    """Cliente HTTP ligero para enviar tarjetas de vocabulario a AnkiConnect."""

    def __init__(
        self,
        url: str = "http://localhost:8765",
        deck_name: str = "MangaGlance",
        model_name: str = "Basic",
        tags: list[str] | None = None,
        timeout: float = 2.5,
    ) -> None:
        self.url = url.strip()
        self.deck_name = deck_name.strip() or "MangaGlance"
        self.model_name = model_name.strip() or "Basic"
        self.tags = [t.strip() for t in (tags or ["mangaglance"]) if t.strip()]
        self.timeout = float(timeout)
        self._session = requests.Session()
        self._deck_ready = False

    def _invoke(self, action: str, **params) -> dict:
        payload = {"action": action, "version": 6, "params": params}
        resp = self._session.post(self.url, json=payload, timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, dict) or "error" not in data:
            raise RuntimeError("Respuesta inesperada de AnkiConnect.")
        return data

    def is_available(self) -> bool:
        """Comprueba si Anki + AnkiConnect están activos localmente."""
        try:
            data = self._invoke("version")
            return data.get("error") is None
        except Exception:
            return False

    def _ensure_deck(self) -> None:
        if self._deck_ready:
            return
        res = self._invoke("createDeck", deck=self.deck_name)
        if res.get("error") is None:
            self._deck_ready = True

    @staticmethod
    def _highlight_word_in_sentence(word: str, sentence: str) -> str:
        """Escapa HTML y resalta la palabra objetivo dentro de la oración del globo."""
        escaped_sentence = html.escape(sentence)
        escaped_word = html.escape(word)
        if not escaped_word:
            return escaped_sentence
        pattern = re.compile(re.escape(escaped_word), re.IGNORECASE)
        return pattern.sub(lambda m: f"<b><u>{m.group(0)}</u></b>", escaped_sentence, count=1)

    def add_card(
        self,
        target_word: str,
        translation: str,
        context_note: str = "",
        sentence: str = "",
    ) -> AnkiSyncResult:
        """Crea una tarjeta en Anki con la palabra, su traducción y el contexto del globo."""
        word = target_word.strip()
        trans = translation.strip()
        if not word or not trans:
            return AnkiSyncResult(False, "error", "Nada para guardar")

        front_parts = [f"<div style='font-size:1.35em;font-weight:700;'>{html.escape(word)}</div>"]
        if sentence.strip():
            highlighted = self._highlight_word_in_sentence(word, sentence.strip())
            front_parts.append(
                f"<div style='margin-top:8px;font-size:0.95em;color:#666;'>{highlighted}</div>"
            )

        back_parts = [f"<div style='font-size:1.25em;font-weight:600;'>{html.escape(trans)}</div>"]
        if context_note.strip():
            back_parts.append(
                "<div style='margin-top:6px;font-size:0.92em;color:#555;'>"
                f"{html.escape(context_note.strip())}</div>"
            )

        note = {
            "deckName": self.deck_name,
            "modelName": self.model_name,
            "fields": {
                "Front": "".join(front_parts),
                "Back": "".join(back_parts),
            },
            "options": {
                "allowDuplicate": False,
                "duplicateScope": "deck",
            },
            "tags": self.tags,
        }

        try:
            self._ensure_deck()
            res = self._invoke("addNote", note=note)
            err = res.get("error")
            if err:
                err_str = str(err)
                if "duplicate" in err_str.lower():
                    return AnkiSyncResult(True, "duplicate", "Ya existe en Anki")
                logger.warning("AnkiConnect error: %s", err_str)
                return AnkiSyncResult(False, "error", f"Error Anki: {err_str[:42]}")
            return AnkiSyncResult(True, "saved", f"Guardado en '{self.deck_name}'")
        except requests.ConnectionError:
            self._deck_ready = False
            return AnkiSyncResult(False, "offline", "Anki no está abierto")
        except requests.Timeout:
            return AnkiSyncResult(False, "offline", "Timeout en AnkiConnect")
        except Exception as exc:
            logger.exception("Error inesperado enviando tarjeta a Anki")
            return AnkiSyncResult(False, "error", f"Error Anki: {str(exc)[:38]}")
