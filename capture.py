"""Captura de pantalla ultrarrápida alrededor del cursor con soporte DPI en Windows 10."""

from __future__ import annotations

import ctypes
import io
import logging
import sys
import threading
import time
from dataclasses import dataclass

import mss
from PIL import Image, ImageDraw

logger = logging.getLogger(__name__)

# Constante Win32: DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = (DPI_AWARENESS_CONTEXT)-4
_DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)


def enable_windows_dpi_awareness() -> None:
    """Habilita Per-Monitor DPI Awareness V2 en Windows para alinear coordenadas físicas.

    Debe llamarse al inicio del proceso (antes de inicializar Qt o hooks de entrada)
    para que pynput (coordenadas de cursor) y mss (captura GDI) trabajen exactamente
    en el mismo espacio de píxeles físicos incluso con escalado 125%/150%/200%.
    """
    if sys.platform != "win32":
        return

    try:
        user32 = ctypes.windll.user32
        if hasattr(user32, "SetProcessDpiAwarenessContext"):
            ok = user32.SetProcessDpiAwarenessContext(
                _DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
            )
            if ok:
                logger.debug("DPI Awareness configurado: Per-Monitor V2")
                return
    except Exception as exc:
        logger.debug("SetProcessDpiAwarenessContext falló (puede estar ya activo): %s", exc)

    try:
        # Fallback Windows 8.1+ (PROCESS_PER_MONITOR_DPI_AWARE = 2)
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        logger.debug("DPI Awareness configurado: Per-Monitor (shcore)")
        return
    except Exception:
        pass

    try:
        # Fallback legacy Windows Vista/7
        ctypes.windll.user32.SetProcessDPIAware()
        logger.debug("DPI Awareness configurado: System DPI Aware")
    except Exception as exc:
        logger.warning("No se pudo configurar DPI Awareness: %s", exc)


@dataclass(slots=True)
class CaptureResult:
    """Resultado de una captura centrada en el cursor."""

    image: Image.Image
    cursor_x: int
    cursor_y: int
    rel_cursor_x: int
    rel_cursor_y: int
    region: dict[str, int]
    capture_ms: float


class ScreenCapturer:
    """Capturador thread-safe basado en mss con reutilización de contexto por hilo."""

    def __init__(self, width: int = 320, height: int = 160) -> None:
        self.width = max(64, int(width))
        self.height = max(64, int(height))
        self._local = threading.local()

    def _get_sct(self) -> mss.mss:
        sct = getattr(self._local, "sct", None)
        if sct is None:
            sct = mss.mss()
            self._local.sct = sct
        return sct

    def _find_monitor(self, sct: mss.mss, x: int, y: int) -> dict[str, int]:
        """Encuentra el monitor físico que contiene las coordenadas (x, y)."""
        monitors = sct.monitors
        # monitors[0] es el escritorio virtual completo; monitors[1:] son monitores individuales
        for mon in monitors[1:]:
            left = mon["left"]
            top = mon["top"]
            right = left + mon["width"]
            bottom = top + mon["height"]
            if left <= x < right and top <= y < bottom:
                return mon
        return monitors[0]

    def capture_around(
        self,
        cursor_x: int,
        cursor_y: int,
        width: int | None = None,
        height: int | None = None,
    ) -> CaptureResult:
        """Captura un rectángulo centrado en (cursor_x, cursor_y) en píxeles físicos.

        Si el cursor está cerca de un borde de pantalla, ajusta el recorte dentro del
        monitor y devuelve las coordenadas relativas exactas del cursor dentro del recorte.
        """
        t0 = time.perf_counter()
        sct = self._get_sct()

        w = min(width or self.width, 1920)
        h = min(height or self.height, 1080)

        mon = self._find_monitor(sct, cursor_x, cursor_y)
        mon_left = mon["left"]
        mon_top = mon["top"]
        mon_right = mon_left + mon["width"]
        mon_bottom = mon_top + mon["height"]

        # Limitar tamaño al monitor actual
        w = min(w, mon["width"])
        h = min(h, mon["height"])

        left = cursor_x - w // 2
        top = cursor_y - h // 2

        # Clampear al monitor para evitar capturas fuera de rango
        left = max(mon_left, min(left, mon_right - w))
        top = max(mon_top, min(top, mon_bottom - h))

        region = {"left": int(left), "top": int(top), "width": int(w), "height": int(h)}
        raw = sct.grab(region)

        # Conversión directa BGRA -> RGB sin pasos intermedios lentos
        image = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

        rel_x = max(0, min(w - 1, cursor_x - left))
        rel_y = max(0, min(h - 1, cursor_y - top))
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        return CaptureResult(
            image=image,
            cursor_x=int(cursor_x),
            cursor_y=int(cursor_y),
            rel_cursor_x=int(rel_x),
            rel_cursor_y=int(rel_y),
            region=region,
            capture_ms=elapsed_ms,
        )

    def capture_box(self, x1: int, y1: int, x2: int, y2: int) -> CaptureResult:
        """Captura exactamente el recuadro físico delimitado por (x1, y1) y (x2, y2)."""
        t0 = time.perf_counter()
        sct = self._get_sct()
        virtual = sct.monitors[0]

        v_left = virtual["left"]
        v_top = virtual["top"]
        v_right = v_left + virtual["width"]
        v_bottom = v_top + virtual["height"]

        left = max(v_left, min(int(x1), int(x2)))
        top = max(v_top, min(int(y1), int(y2)))
        right = min(v_right, max(int(x1), int(x2)))
        bottom = min(v_bottom, max(int(y1), int(y2)))

        w = max(8, min(right - left, 1920))
        h = max(8, min(bottom - top, 1080))

        # Ajustar si el mínimo de 8px excediera el borde del escritorio virtual
        left = min(left, v_right - w)
        top = min(top, v_bottom - h)

        region = {"left": int(left), "top": int(top), "width": int(w), "height": int(h)}
        raw = sct.grab(region)
        image = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        return CaptureResult(
            image=image,
            cursor_x=int(left + w // 2),
            cursor_y=int(top + h // 2),
            rel_cursor_x=int(w // 2),
            rel_cursor_y=int(h // 2),
            region=region,
            capture_ms=elapsed_ms,
        )

    @staticmethod
    def encode_for_vision(
        capture: CaptureResult,
        image_format: str = "WEBP",
        quality: int = 80,
        draw_edge_ticks: bool = True,
    ) -> tuple[bytes, str]:
        """Comprime el recorte en memoria para envío ultrarrápido al modo Visión Directa.

        Si draw_edge_ticks=True, dibuja pequeñas marcas rojas únicamente en los bordes
        externos (sin tapar el texto) alineadas con el cursor para máxima precisión del VLM.
        """
        img = capture.image.copy() if draw_edge_ticks else capture.image
        if draw_edge_ticks:
            draw = ImageDraw.Draw(img)
            w, h = img.size
            rx, ry = capture.rel_cursor_x, capture.rel_cursor_y
            tick = 6
            color = (239, 68, 68)  # Rojo visible pero discreto solo en el borde
            # Marcas superior e inferior (eje X del cursor)
            draw.line([(rx, 0), (rx, tick)], fill=color, width=2)
            draw.line([(rx, h - tick - 1), (rx, h - 1)], fill=color, width=2)
            # Marcas izquierda y derecha (eje Y del cursor)
            draw.line([(0, ry), (tick, ry)], fill=color, width=2)
            draw.line([(w - tick - 1, ry), (w - 1, ry)], fill=color, width=2)

        fmt = image_format.strip().upper()
        if fmt not in {"WEBP", "JPEG"}:
            fmt = "WEBP"

        buf = io.BytesIO()
        if fmt == "WEBP":
            img.save(buf, format="WEBP", quality=quality, method=4)
            mime_type = "image/webp"
        else:
            img.save(buf, format="JPEG", quality=quality, optimize=True)
            mime_type = "image/jpeg"

        return buf.getvalue(), mime_type
