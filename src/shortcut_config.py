"""Configuración y persistencia del atajo de traducción (botones de mouse y modificadores)."""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

PLACEHOLDER_API_KEYS = {"", "tu_api_key_aqui", "your_api_key_here"}

VALID_BUTTONS = ("left", "right", "middle", "x1", "x2")
VALID_MODIFIERS = ("ctrl", "alt", "shift")

_BUTTON_LABELS = {
    "left": "Clic izquierdo",
    "right": "Clic derecho",
    "middle": "Mouse 3 (Rueda)",
    "x1": "Mouse 4",
    "x2": "Mouse 5",
}

_MODIFIER_LABELS = {
    "ctrl": "Ctrl",
    "alt": "Alt",
    "shift": "Shift",
}

SETTINGS_FILENAME = "settings.json"


def _normalize_modifiers(modifiers: tuple[str, ...] | list[str] | set[str]) -> tuple[str, ...]:
    cleaned = {str(m).strip().lower() for m in modifiers if str(m).strip()}
    return tuple(m for m in VALID_MODIFIERS if m in cleaned)


@dataclass(frozen=True, slots=True)
class TranslateBinding:
    """Atajo configurable para iniciar la traducción (arrastrar recuadro / clic rápido)."""

    button: str = "left"
    modifiers: tuple[str, ...] = ("alt",)

    def __post_init__(self) -> None:
        object.__setattr__(self, "button", str(self.button).strip().lower())
        object.__setattr__(self, "modifiers", _normalize_modifiers(self.modifiers))

    def validate(self) -> tuple[bool, str]:
        """Valida que el atajo sea seguro y no bloquee los clics normales de Windows."""
        if self.button not in VALID_BUTTONS:
            return False, f"Botón no soportado: {self.button}"
        if self.button in {"left", "right"} and not self.modifiers:
            return (
                False,
                "Añade Alt, Ctrl o Shift para Clic izquierdo/derecho, o usa Mouse 3, Mouse 4 o Mouse 5.",
            )
        return True, ""

    @property
    def is_valid(self) -> bool:
        ok, _ = self.validate()
        return ok

    def display_label(self) -> str:
        """Etiqueta legible para mostrar en la interfaz y el menú de la bandeja."""
        parts = [_MODIFIER_LABELS[m] for m in self.modifiers]
        parts.append(_BUTTON_LABELS.get(self.button, self.button))
        return " + ".join(parts)

    def to_dict(self) -> dict[str, object]:
        return {
            "button": self.button,
            "modifiers": list(self.modifiers),
        }

    @classmethod
    def from_dict(cls, data: object) -> "TranslateBinding | None":
        if not isinstance(data, dict):
            return None
        button = data.get("button")
        modifiers = data.get("modifiers", [])
        if not isinstance(button, str) or not isinstance(modifiers, list):
            return None
        binding = cls(button=button, modifiers=tuple(str(m) for m in modifiers))
        return binding if binding.is_valid else None

    @classmethod
    def default_from_modifier(cls, trigger_modifier: str = "alt") -> "TranslateBinding":
        mod = str(trigger_modifier).strip().lower()
        if mod not in VALID_MODIFIERS:
            mod = "alt"
        return cls(button="left", modifiers=(mod,))


def load_translate_binding(app_dir: Path, fallback_modifier: str = "alt") -> TranslateBinding | None:
    """Carga el atajo guardado en settings.json (None si fue quitado) o usa el default de .env."""
    default_binding = TranslateBinding.default_from_modifier(fallback_modifier)
    settings_path = app_dir / SETTINGS_FILENAME
    if not settings_path.is_file():
        return default_binding

    try:
        raw = json.loads(settings_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and "translate_binding" in raw:
            if raw["translate_binding"] is None:
                return None
            parsed = TranslateBinding.from_dict(raw.get("translate_binding"))
            if parsed is not None:
                return parsed
    except Exception as exc:
        logger.warning("No se pudo leer %s (%s); usando atajo predeterminado.", settings_path, exc)

    return default_binding


def save_translate_binding(app_dir: Path, binding: TranslateBinding | None) -> Path:
    """Guarda el atajo de traducción (o None si se quitó) de forma atómica en settings.json."""
    if binding is not None:
        ok, err = binding.validate()
        if not ok:
            raise ValueError(err)

    settings_path = app_dir / SETTINGS_FILENAME
    payload: dict[str, object] = {}
    if settings_path.is_file():
        try:
            existing = json.loads(settings_path.read_text(encoding="utf-8"))
            if isinstance(existing, dict):
                payload.update(existing)
        except Exception:
            pass

    payload["version"] = 1
    payload["translate_binding"] = binding.to_dict() if binding is not None else None

    tmp_path = settings_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp_path, settings_path)
    return settings_path


def is_valid_api_key(api_key: str | None) -> bool:
    """Devuelve True si la API key no está vacía ni es un placeholder de ejemplo."""
    cleaned = (api_key or "").strip()
    return cleaned.lower() not in PLACEHOLDER_API_KEYS


def save_api_key_to_env(app_dir: Path, api_key: str) -> Path:
    """Guarda o actualiza GEMINI_API_KEY en .env preservando el resto de variables y comentarios."""
    cleaned = api_key.strip()
    if not is_valid_api_key(cleaned):
        raise ValueError("Ingresa una GEMINI_API_KEY válida.")

    env_path = app_dir / ".env"
    example_path = app_dir / ".env.example"

    if env_path.is_file():
        content = env_path.read_text(encoding="utf-8")
    elif example_path.is_file():
        content = example_path.read_text(encoding="utf-8")
    else:
        content = ""

    key_pattern = re.compile(r"^\s*GEMINI_API_KEY\s*=.*$", re.MULTILINE)
    replacement = f"GEMINI_API_KEY={cleaned}"

    if key_pattern.search(content):
        new_content = key_pattern.sub(lambda _: replacement, content, count=1)
    else:
        sep = "\n" if content and not content.endswith("\n") else ""
        new_content = f"{content}{sep}{replacement}\n"

    tmp_path = env_path.with_name(".env.tmp")
    tmp_path.write_text(new_content, encoding="utf-8")
    os.replace(tmp_path, env_path)
    return env_path
