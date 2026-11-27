"""MangaGlance - Punto de entrada principal y orquestador de baja latencia para Windows 10."""

from __future__ import annotations

import ctypes
import logging
import os
import signal
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

# 1) Configurar DPI Awareness ANTES de importar/inicializar Qt o hooks de entrada
from capture import CaptureResult, ScreenCapturer, enable_windows_dpi_awareness

enable_windows_dpi_awareness()

from dotenv import load_dotenv
from pynput import keyboard, mouse
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

from anki_sync import AnkiSyncClient, AnkiSyncResult
from ocr_engine import LocalOCREngine
from overlay import MangaTooltip, SelectionOverlay, SystemTrayController
from translator import MangaTranslator, TranslationResult

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("MangaGlance")


def _env_bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on", "si", "sí"}


def _env_int(name: str, default: int) -> int:
    val = os.getenv(name)
    if val is None:
        return default
    try:
        return int(val.strip())
    except ValueError:
        return default


@dataclass(slots=True)
class AppConfig:
    gemini_api_key: str
    ocr_mode: str
    auto_fallback_vision: bool
    hybrid_model: str
    vision_model: str
    target_language: str
    capture_width: int
    capture_height: int
    vision_image_format: str
    vision_image_quality: int
    trigger_modifier: str
    auto_dismiss_ms: int
    dismiss_radius_px: int
    show_loading_indicator: bool
    anki_enabled: bool
    anki_connect_url: str
    anki_deck: str
    anki_model: str
    anki_tags: list[str]
    anki_hotkey: str

    @classmethod
    def from_env(cls) -> "AppConfig":
        load_dotenv()
        mode = os.getenv("OCR_MODE", "hybrid").strip().lower()
        if mode not in {"hybrid", "vision"}:
            mode = "hybrid"

        modifier = os.getenv("TRIGGER_MODIFIER", "alt").strip().lower()
        if modifier not in {"alt", "ctrl", "shift"}:
            modifier = "alt"

        tags_raw = os.getenv("ANKI_TAGS", "mangaglance,manga,english")
        tags = [t.strip() for t in tags_raw.split(",") if t.strip()]

        hotkey = os.getenv("ANKI_HOTKEY", "s").strip().lower()
        if len(hotkey) != 1:
            hotkey = "s"

        return cls(
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            ocr_mode=mode,
            auto_fallback_vision=_env_bool("AUTO_FALLBACK_VISION", True),
            hybrid_model=os.getenv("GEMINI_HYBRID_MODEL", "gemini-3.5-flash-lite").strip(),
            vision_model=os.getenv("GEMINI_VISION_MODEL", "gemini-3.8-flash").strip(),
            target_language=os.getenv("TARGET_LANGUAGE", "español").strip(),
            capture_width=_env_int("CAPTURE_WIDTH", 320),
            capture_height=_env_int("CAPTURE_HEIGHT", 160),
            vision_image_format=os.getenv("VISION_IMAGE_FORMAT", "WEBP").strip().upper(),
            vision_image_quality=_env_int("VISION_IMAGE_QUALITY", 80),
            trigger_modifier=modifier,
            auto_dismiss_ms=_env_int("AUTO_DISMISS_MS", 0),
            dismiss_radius_px=_env_int("DISMISS_RADIUS_PX", 20),
            show_loading_indicator=_env_bool("SHOW_LOADING_INDICATOR", True),
            anki_enabled=_env_bool("ANKI_ENABLED", True),
            anki_connect_url=os.getenv("ANKI_CONNECT_URL", "http://localhost:8765").strip(),
            anki_deck=os.getenv("ANKI_DECK", "MangaGlance").strip(),
            anki_model=os.getenv("ANKI_MODEL", "Basic").strip(),
            anki_tags=tags,
            anki_hotkey=hotkey,
        )


class SignalBridge(QObject):
    """Puente thread-safe entre los hooks globales de pynput / workers y la UI de Qt."""

    selection_started = Signal()
    selection_finished = Signal(int, int, int, int, int)  # req_id, x1, y1, x2, y2
    selection_cancelled = Signal()
    loading_requested = Signal(int)
    result_ready = Signal(int, object, float)
    error_ready = Signal(int, str, str, bool)
    dismiss_requested = Signal()
    anki_save_requested = Signal()
    anki_status_ready = Signal(object)


class MangaGlanceApp:
    """Coordina hooks de entrada, captura, OCR/Visión, traducción, UI y Anki."""

    _MODIFIER_KEYS = {
        "alt": {keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr},
        "ctrl": {keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r},
        "shift": {keyboard.Key.shift, keyboard.Key.shift_l, keyboard.Key.shift_r},
    }
    _WIN32_VK_MODIFIERS = {
        "alt": 0x12,    # VK_MENU
        "ctrl": 0x11,   # VK_CONTROL
        "shift": 0x10,  # VK_SHIFT
    }

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.mode = config.ocr_mode
        self.paused = False

        self.capturer = ScreenCapturer(config.capture_width, config.capture_height)
        self.ocr_engine = LocalOCREngine()
        self.translator = MangaTranslator(
            api_key=config.gemini_api_key,
            hybrid_model=config.hybrid_model,
            vision_model=config.vision_model,
            target_language=config.target_language,
        )
        self.anki = (
            AnkiSyncClient(
                url=config.anki_connect_url,
                deck_name=config.anki_deck,
                model_name=config.anki_model,
                tags=config.anki_tags,
            )
            if config.anki_enabled
            else None
        )

        self.selection_overlay = SelectionOverlay()
        self.tooltip = MangaTooltip(
            auto_dismiss_ms=config.auto_dismiss_ms,
            dismiss_radius_px=config.dismiss_radius_px,
            anki_enabled=config.anki_enabled,
            anki_hotkey=config.anki_hotkey,
        )

        self.signals = SignalBridge()
        self.signals.selection_started.connect(self._on_ui_selection_started)
        self.signals.selection_finished.connect(self._on_ui_selection_finished)
        self.signals.selection_cancelled.connect(self._on_ui_selection_cancelled)
        self.signals.loading_requested.connect(self._on_ui_loading_requested)
        self.signals.result_ready.connect(self._on_ui_result_ready)
        self.signals.error_ready.connect(self._on_ui_error_ready)
        self.signals.dismiss_requested.connect(self.tooltip.dismiss)
        self.signals.anki_save_requested.connect(self._on_ui_anki_save)
        self.signals.anki_status_ready.connect(self.tooltip.update_anki_status)

        self.tray_controller = SystemTrayController(
            initial_mode=self.mode,
            trigger_label=config.trigger_modifier.capitalize(),
            on_mode_change=self._set_mode,
            on_toggle_pause=self._set_paused,
            on_quit=self.shutdown,
        )

        self._executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="mg-worker")
        self._state_lock = threading.Lock()
        self._pressed_keys: set = set()
        self._request_seq = 0
        self._tooltip_visible_flag = False
        self._anki_saving = False
        self._dragging = False
        self._drag_start_phys: tuple[int, int] = (0, 0)

        self._kb_listener: keyboard.Listener | None = None
        self._mouse_listener: mouse.Listener | None = None

    def start(self) -> None:
        """Inicia precarga de OCR y listeners globales sin bloquear el bucle de Qt."""
        if self.mode == "hybrid":
            self._executor.submit(self._warmup_ocr)

        self._kb_listener = keyboard.Listener(
            on_press=self._on_key_press,
            on_release=self._on_key_release,
        )
        self._mouse_listener = mouse.Listener(on_click=self._on_mouse_click)
        self._kb_listener.start()
        self._mouse_listener.start()

        logger.info("==========================================================")
        logger.info("MangaGlance activo en segundo plano")
        logger.info(
            "  Gesto:  %s + Arrastrar (recuadro)  |  %s + Clic rápido (palabra)",
            self.config.trigger_modifier.capitalize(),
            self.config.trigger_modifier.capitalize(),
        )
        logger.info("  Modo:   %s (fallback vision=%s)", self.mode, self.config.auto_fallback_vision)
        logger.info("  Modelo: %s / %s", self.config.hybrid_model, self.config.vision_model)
        if self.anki:
            logger.info(
                "  Anki:   habilitado (tecla '%s' -> mazo '%s')",
                self.config.anki_hotkey.upper(),
                self.config.anki_deck,
            )
        logger.info("==========================================================")

    def _warmup_ocr(self) -> None:
        try:
            self.ocr_engine.warmup()
        except Exception as exc:
            logger.warning("No se pudo precargar RapidOCR: %s", exc)

    def _set_mode(self, new_mode: str) -> None:
        self.mode = new_mode
        logger.info("Modo cambiado a: %s", new_mode)
        if new_mode == "hybrid":
            self._executor.submit(self._warmup_ocr)

    def _set_paused(self, paused: bool) -> None:
        self.paused = paused
        if paused:
            self.signals.dismiss_requested.emit()
        logger.info("MangaGlance %s", "pausado" if paused else "reanudado")

    # ------------------------------------------------------------------
    # Hooks globales de entrada (deben retornar en <2ms para Windows)
    # ------------------------------------------------------------------
    def _is_modifier_down(self, name: str) -> bool:
        """Consulta el estado real de la tecla en Windows (evita teclas 'pegadas' tras Alt+Tab)."""
        if sys.platform == "win32":
            vk = self._WIN32_VK_MODIFIERS[name]
            return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)
        target_keys = self._MODIFIER_KEYS[name]
        return any(k in self._pressed_keys for k in target_keys)

    def _is_trigger_modifier_held(self) -> bool:
        return self._is_modifier_down(self.config.trigger_modifier)

    def _any_ctrl_or_alt_held(self) -> bool:
        return self._is_modifier_down("ctrl") or self._is_modifier_down("alt")

    def _on_key_press(self, key) -> None:
        with self._state_lock:
            self._pressed_keys.add(key)
            is_dragging = self._dragging
            can_save_anki = (
                self.anki is not None
                and self._tooltip_visible_flag
                and not is_dragging
                and not self._any_ctrl_or_alt_held()
            )

        if key == keyboard.Key.esc:
            if is_dragging:
                with self._state_lock:
                    self._dragging = False
                self.signals.selection_cancelled.emit()
            elif self._tooltip_visible_flag:
                self.signals.dismiss_requested.emit()
            return

        if can_save_anki:
            char = getattr(key, "char", None)
            if char and char.lower() == self.config.anki_hotkey:
                self.signals.anki_save_requested.emit()

    def _on_key_release(self, key) -> None:
        with self._state_lock:
            self._pressed_keys.discard(key)

    def _on_mouse_click(self, x: int, y: int, button: mouse.Button, pressed: bool) -> None:
        if pressed:
            with self._state_lock:
                is_trigger = (
                    not self.paused
                    and button == mouse.Button.left
                    and self._is_trigger_modifier_held()
                )
                tooltip_open = self._tooltip_visible_flag

            if is_trigger:
                with self._state_lock:
                    self._dragging = True
                    self._drag_start_phys = (int(x), int(y))
                self.signals.selection_started.emit()
            elif tooltip_open:
                # Cualquier otro clic cierra el tooltip inmediatamente
                self.signals.dismiss_requested.emit()
            return

        # Al soltar el botón izquierdo tras iniciar selección
        if button == mouse.Button.left:
            with self._state_lock:
                if not self._dragging:
                    return
                self._dragging = False
                x1, y1 = self._drag_start_phys
                self._request_seq += 1
                req_id = self._request_seq

            self.signals.selection_finished.emit(req_id, x1, y1, int(x), int(y))

    # ------------------------------------------------------------------
    # Pipeline de baja latencia (hilo worker)
    # ------------------------------------------------------------------
    def _is_latest(self, req_id: int) -> bool:
        with self._state_lock:
            return req_id == self._request_seq

    def _run_vision_mode(
        self, capture: CaptureResult, is_box: bool, is_fallback: bool
    ) -> TranslationResult:
        img_bytes, mime_type = ScreenCapturer.encode_for_vision(
            capture=capture,
            image_format=self.config.vision_image_format,
            quality=self.config.vision_image_quality,
            draw_edge_ticks=not is_box,
        )
        if is_box:
            return self.translator.translate_image_box(
                image_bytes=img_bytes,
                mime_type=mime_type,
                is_fallback=is_fallback,
            )
        return self.translator.translate_image(
            image_bytes=img_bytes,
            mime_type=mime_type,
            rel_x=capture.rel_cursor_x,
            rel_y=capture.rel_cursor_y,
            width=capture.image.width,
            height=capture.image.height,
            is_fallback=is_fallback,
        )

    def _process_lookup(
        self, req_id: int, x1: int, y1: int, x2: int, y2: int, is_box: bool
    ) -> None:
        t_start = time.perf_counter()
        try:
            if not self._is_latest(req_id):
                return

            if is_box:
                capture = self.capturer.capture_box(x1, y1, x2, y2)
            else:
                capture = self.capturer.capture_around(x1, y1)

            if not self._is_latest(req_id):
                return

            # Mostrar la píldora de carga justo después de capturar para nunca autocapturarla
            self.signals.loading_requested.emit(req_id)

            ocr_ms = 0.0
            result: TranslationResult | None = None

            if self.mode == "hybrid":
                ocr_res = self.ocr_engine.extract(
                    image=capture.image,
                    cursor_x=capture.rel_cursor_x,
                    cursor_y=capture.rel_cursor_y,
                )
                ocr_ms = ocr_res.ocr_ms
                if not self._is_latest(req_id):
                    return

                if is_box:
                    extracted = ocr_res.full_text or ocr_res.target_word
                    if extracted:
                        result = self.translator.translate_selection(extracted)
                    elif self.config.auto_fallback_vision:
                        logger.info("RapidOCR sin texto en recuadro -> fallback a Gemini Vision")
                        result = self._run_vision_mode(capture, is_box=True, is_fallback=True)
                    else:
                        self.signals.error_ready.emit(
                            req_id, "Sin texto", "No se detectó texto en el recuadro.", False
                        )
                        return
                else:
                    if ocr_res.target_word:
                        result = self.translator.translate_text(
                            target_word=ocr_res.target_word,
                            context_sentence=ocr_res.full_text or ocr_res.target_word,
                        )
                    elif self.config.auto_fallback_vision:
                        logger.info("RapidOCR sin texto -> fallback automático a Gemini Vision")
                        result = self._run_vision_mode(capture, is_box=False, is_fallback=True)
                    else:
                        self.signals.error_ready.emit(
                            req_id, "Sin texto", "No se detectó palabra bajo el cursor.", False
                        )
                        return
            else:
                result = self._run_vision_mode(capture, is_box=is_box, is_fallback=False)

            if not self._is_latest(req_id):
                return

            total_ms = (time.perf_counter() - t_start) * 1000.0
            if not result or not result.target_word:
                self.signals.error_ready.emit(
                    req_id, "Sin texto", "No se encontró texto legible en el recorte.", False
                )
                return

            kind = "recuadro" if is_box else "clic"
            logger.info(
                "[%s/%s] '%s' -> '%s' | capture=%.0fms ocr=%.0fms llm=%.0fms total=%.0fms",
                result.mode_used,
                kind,
                result.target_word,
                result.translation,
                capture.capture_ms,
                ocr_ms,
                result.llm_ms,
                total_ms,
            )
            self.signals.result_ready.emit(req_id, result, total_ms)

        except Exception as exc:
            logger.exception("Error procesando captura #%d", req_id)
            if self._is_latest(req_id):
                msg = str(exc).strip().splitlines()[0][:95] or "Error desconocido"
                self.signals.error_ready.emit(req_id, "Error", msg, True)

    # ------------------------------------------------------------------
    # Slots en el hilo principal de Qt
    # ------------------------------------------------------------------
    def _on_ui_selection_started(self) -> None:
        self.selection_overlay.cancel()
        self.tooltip.dismiss()
        self.selection_overlay.begin()
        with self._state_lock:
            self._tooltip_visible_flag = False

    def _on_ui_selection_cancelled(self) -> None:
        self.selection_overlay.cancel()

    def _on_ui_selection_finished(
        self, req_id: int, x1: int, y1: int, x2: int, y2: int
    ) -> None:
        rect = self.selection_overlay.finish()
        is_box = abs(x2 - x1) >= 12 and abs(y2 - y1) >= 12

        if is_box and rect.width() >= 6 and rect.height() >= 6:
            self.tooltip.anchor_at_rect(rect)
        else:
            self.tooltip.anchor_at_current_cursor()

        # Esperar ~25ms tras ocultar el recuadro para que Windows termine de limpiar el frame antes de mss
        QTimer.singleShot(
            25,
            lambda: self._executor.submit(
                self._process_lookup, req_id, x1, y1, x2, y2, is_box
            ),
        )

    def _on_ui_loading_requested(self, req_id: int) -> None:
        if not self._is_latest(req_id):
            return
        if self.config.show_loading_indicator:
            self.tooltip.show_loading(keep_anchor=True)
        with self._state_lock:
            self._tooltip_visible_flag = self.tooltip.isVisible()

    def _on_ui_result_ready(self, req_id: int, result: TranslationResult, total_ms: float) -> None:
        if not self._is_latest(req_id):
            return
        self.tooltip.show_translation(result, total_ms)
        with self._state_lock:
            self._tooltip_visible_flag = True

    def _on_ui_error_ready(self, req_id: int, title: str, detail: str, is_error: bool) -> None:
        if not self._is_latest(req_id):
            return
        self.tooltip.show_message(title, detail, is_error=is_error)
        with self._state_lock:
            self._tooltip_visible_flag = True

    def _on_ui_anki_save(self) -> None:
        if self.anki is None or self._anki_saving:
            return
        current = self.tooltip.current_result
        if current is None or not self.tooltip.isVisible():
            return

        self._anki_saving = True
        self._executor.submit(self._run_anki_save, current)

    def _run_anki_save(self, result: TranslationResult) -> None:
        try:
            assert self.anki is not None
            sync_res: AnkiSyncResult = self.anki.add_card(
                target_word=result.target_word,
                translation=result.translation,
                context_note=result.context_note,
                sentence=result.source_sentence,
            )
            logger.info("Anki [%s]: %s (%s)", sync_res.status, result.target_word, sync_res.message)
            self.signals.anki_status_ready.emit(sync_res)
        finally:
            self._anki_saving = False

    def sync_visibility_flag(self) -> None:
        with self._state_lock:
            self._tooltip_visible_flag = self.tooltip.isVisible()

    def shutdown(self) -> None:
        logger.info("Cerrando MangaGlance...")
        if self._kb_listener:
            self._kb_listener.stop()
        if self._mouse_listener:
            self._mouse_listener.stop()
        self.selection_overlay.cancel()
        self.tooltip.dismiss()
        self.tray_controller.tray.hide()
        self._executor.shutdown(wait=False, cancel_futures=True)
        QApplication.quit()


def main() -> int:
    try:
        config = AppConfig.from_env()
    except Exception as exc:
        logger.error("Error cargando configuración: %s", exc)
        return 1

    if not config.gemini_api_key or config.gemini_api_key == "tu_api_key_aqui":
        logger.error(
            "Falta GEMINI_API_KEY. Copia '.env.example' a '.env' y pega tu clave de Google AI Studio."
        )
        return 1

    qt_app = QApplication(sys.argv)
    # Mantener la app viva en segundo plano aunque el tooltip esté oculto
    qt_app.setQuitOnLastWindowClosed(False)

    try:
        controller = MangaGlanceApp(config)
    except Exception as exc:
        logger.error("Error inicializando MangaGlance: %s", exc)
        return 1

    controller.start()

    # Sincronización periódica del flag de visibilidad + soporte limpio para Ctrl+C en consola
    watchdog = QTimer()
    watchdog.setInterval(200)
    watchdog.timeout.connect(controller.sync_visibility_flag)
    watchdog.start()

    signal.signal(signal.SIGINT, lambda *_: controller.shutdown())
    return qt_app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
