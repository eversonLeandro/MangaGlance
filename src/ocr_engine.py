"""Motor OCR local basado en rapidocr-onnxruntime con localización precisa de palabra."""

from __future__ import annotations

import logging
import math
import re
import threading
import time
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageOps

logger = logging.getLogger(__name__)

# Captura palabras inglesas incluyendo apóstrofos (don't, it's) y guiones internos (well-known)
_WORD_RE = re.compile(r"[A-Za-z]+(?:['’\-][A-Za-z]+)*")


@dataclass(slots=True)
class WordBox:
    """Palabra individual estimada con su caja delimitadora y distancia al cursor."""

    text: str
    center_x: float
    center_y: float
    bbox: tuple[float, float, float, float]  # (x_min, y_min, x_max, y_max)
    confidence: float
    distance: float


@dataclass(slots=True)
class OCRResult:
    """Texto extraído de un recorte de manga junto con la palabra bajo el cursor."""

    target_word: str
    full_text: str
    words: list[WordBox]
    ocr_ms: float


def _point_to_bbox_score(
    px: float,
    py: float,
    x_min: float,
    y_min: float,
    x_max: float,
    y_max: float,
) -> float:
    """Calcula una métrica de distancia precisa del cursor a la caja de una palabra.

    Prioriza palabras cuya caja contiene directamente el cursor (distancia a caja = 0)
    y usa una pequeña fracción de la distancia al centro para desempatar bordes cercanos.
    """
    dx = max(x_min - px, 0.0, px - x_max)
    dy = max(y_min - py, 0.0, py - y_max)
    box_dist = math.hypot(dx, dy)

    cx = (x_min + x_max) * 0.5
    cy = (y_min + y_max) * 0.5
    center_dist = math.hypot(px - cx, py - cy)
    return box_dist + 0.05 * center_dist


def _extract_words_from_line(
    polygon: list[list[float]],
    text: str,
    confidence: float,
    cursor_x: float,
    cursor_y: float,
    scale: float,
) -> list[WordBox]:
    """Subdivide una línea detectada por RapidOCR en palabras con coordenadas estimadas.

    RapidOCR devuelve polígonos a nivel de línea (4 puntos: TL, TR, BR, BL).
    Interpolamos proporcionalmente por índice de carácter a lo largo de la línea
    para identificar exactamente qué palabra está bajo el cursor.
    """
    cleaned = text.strip()
    if not cleaned:
        return []

    pts = [(float(p[0]) / scale, float(p[1]) / scale) for p in polygon]
    # Orden esperado de PaddleOCR/RapidOCR: [top-left, top-right, bottom-right, bottom-left]
    tl, tr, br, bl = pts[0], pts[1], pts[2], pts[3]

    total_len = max(len(cleaned), 1)
    matches = list(_WORD_RE.finditer(cleaned))
    if not matches:
        return []

    word_boxes: list[WordBox] = []
    for m in matches:
        word = m.group(0)
        t0 = m.start() / total_len
        t1 = m.end() / total_len

        # Interpolación bilineal en los bordes superior e inferior del polígono
        w_tl_x = tl[0] + (tr[0] - tl[0]) * t0
        w_tl_y = tl[1] + (tr[1] - tl[1]) * t0
        w_tr_x = tl[0] + (tr[0] - tl[0]) * t1
        w_tr_y = tl[1] + (tr[1] - tl[1]) * t1

        w_bl_x = bl[0] + (br[0] - bl[0]) * t0
        w_bl_y = bl[1] + (br[1] - bl[1]) * t0
        w_br_x = bl[0] + (br[0] - bl[0]) * t1
        w_br_y = bl[1] + (br[1] - bl[1]) * t1

        xs = (w_tl_x, w_tr_x, w_br_x, w_bl_x)
        ys = (w_tl_y, w_tr_y, w_br_y, w_bl_y)
        x_min, x_max = min(xs), max(xs)
        y_min, y_max = min(ys), max(ys)

        cx = (x_min + x_max) * 0.5
        cy = (y_min + y_max) * 0.5
        score = _point_to_bbox_score(cursor_x, cursor_y, x_min, y_min, x_max, y_max)

        word_boxes.append(
            WordBox(
                text=word,
                center_x=cx,
                center_y=cy,
                bbox=(x_min, y_min, x_max, y_max),
                confidence=confidence,
                distance=score,
            )
        )

    return word_boxes


def _reconstruct_bubble_text(lines: list[tuple[float, float, str]]) -> str:
    """Ordena líneas en orden natural de lectura (arriba->abajo, izquierda->derecha)
    y une palabras partidas con guion al final de línea (común en globos de manga).
    """
    if not lines:
        return ""

    # Agrupar líneas que comparten aproximadamente la misma fila Y
    sorted_by_y = sorted(lines, key=lambda item: (item[0], item[1]))
    ordered_texts: list[str] = []
    row_group: list[tuple[float, float, str]] = [sorted_by_y[0]]

    for item in sorted_by_y[1:]:
        prev_y = row_group[-1][0]
        if abs(item[0] - prev_y) <= 12.0:
            row_group.append(item)
        else:
            row_group.sort(key=lambda x: x[1])
            ordered_texts.extend(t for _, _, t in row_group)
            row_group = [item]

    row_group.sort(key=lambda x: x[1])
    ordered_texts.extend(t for _, _, t in row_group)

    joined = "\n".join(t.strip() for t in ordered_texts if t.strip())
    # Unir palabras cortadas por salto de línea en globos estrechos: "SOME-\nTHING" -> "SOMETHING"
    joined = re.sub(r"([A-Za-z])-\s*\n\s*([A-Za-z])", r"\1\2", joined)
    # Normalizar saltos de línea a espacios simples para la frase contextual
    return re.sub(r"\s+", " ", joined).strip()


class LocalOCREngine:
    """Envoltorio thread-safe para RapidOCR optimizado para recortes pequeños de manga."""

    def __init__(self, upscale_factor: float = 1.0, min_confidence: float = 0.45) -> None:
        self.upscale_factor = max(1.0, float(upscale_factor))
        self.min_confidence = float(min_confidence)
        self._engine = None
        self._lock = threading.Lock()

    def _ensure_loaded(self) -> None:
        if self._engine is not None:
            return
        with self._lock:
            if self._engine is not None:
                return
            t0 = time.perf_counter()
            try:
                # RapidOCR v2/v3 (paquete moderno compatible con Python 3.11-3.13)
                from rapidocr import RapidOCR

                self._engine = RapidOCR(params={"Global.use_cls": False})
                self._backend = "rapidocr"
            except ImportError:
                # Fallback a rapidocr-onnxruntime v1.x (Python <= 3.12)
                from rapidocr_onnxruntime import RapidOCR

                self._engine = RapidOCR(use_cls=False)
                self._backend = "rapidocr_onnxruntime"

            logger.info(
                "RapidOCR (%s) inicializado en %.0f ms",
                self._backend,
                (time.perf_counter() - t0) * 1000.0,
            )

    def warmup(self) -> None:
        """Precarga los modelos ONNX (det + rec) en memoria para eliminar el arranque en frío."""
        self._ensure_loaded()
        # Imagen mínima con texto para forzar la carga tanto del detector como del reconocedor
        from PIL import ImageDraw

        dummy_img = Image.new("RGB", (128, 48), "white")
        ImageDraw.Draw(dummy_img).text((12, 14), "HELLO", fill="black")
        dummy = np.asarray(dummy_img)[:, :, ::-1].copy()
        with self._lock:
            self._engine(dummy)
        logger.debug("Warmup de RapidOCR completado")

    @staticmethod
    def _iter_detections(raw_output) -> list[tuple[list[list[float]], str, float]]:
        """Normaliza la salida tanto de rapidocr v2/v3 (RapidOCROutput) como de v1 (tuple)."""
        if raw_output is None:
            return []

        # Caso rapidocr v2/v3: objeto con atributos .boxes, .txts, .scores
        if hasattr(raw_output, "boxes") and hasattr(raw_output, "txts"):
            boxes = raw_output.boxes
            txts = raw_output.txts
            scores = getattr(raw_output, "scores", None)
            if boxes is None or txts is None:
                return []
            if scores is None:
                scores = [1.0] * len(txts)
            items: list[tuple[list[list[float]], str, float]] = []
            for box, txt, score in zip(boxes, txts, scores):
                pts = box.tolist() if hasattr(box, "tolist") else box
                items.append((pts, str(txt), float(score)))
            return items

        # Caso rapidocr-onnxruntime v1.x: (result_list, elapse)
        if isinstance(raw_output, tuple):
            raw_result = raw_output[0]
            if not raw_result:
                return []
            return [(item[0], str(item[1]), float(item[2])) for item in raw_result]

        return []

    def _preprocess(self, image: Image.Image) -> tuple[np.ndarray, float]:
        """Preprocesamiento ligero: mejora sutil de contraste y reescalado opcional."""
        scale = self.upscale_factor
        # Si el recorte es muy pequeño, reescalar ligeramente mejora fuentes diminutas de manga
        if scale == 1.0 and min(image.size) < 120:
            scale = 1.5

        proc = image
        if scale > 1.0:
            new_size = (int(image.width * scale), int(image.height * scale))
            proc = image.resize(new_size, Image.Resampling.BILINEAR)

        # Autocontraste suave mantiene texto nítido frente a tramas/fondos grises de manga
        proc = ImageOps.autocontrast(proc, cutoff=1)
        # RapidOCR espera ndarray (RGB/BGR compatible; convertimos a BGR por convención OpenCV)
        arr = np.asarray(proc)[:, :, ::-1].copy()
        return arr, scale

    def extract(
        self,
        image: Image.Image,
        cursor_x: float | None = None,
        cursor_y: float | None = None,
    ) -> OCRResult:
        """Ejecuta OCR local y devuelve la palabra más cercana al cursor + contexto completo."""
        self._ensure_loaded()
        t0 = time.perf_counter()

        cx = image.width * 0.5 if cursor_x is None else float(cursor_x)
        cy = image.height * 0.5 if cursor_y is None else float(cursor_y)

        arr, scale = self._preprocess(image)
        with self._lock:
            raw_output = self._engine(arr)

        detections = self._iter_detections(raw_output)
        all_words: list[WordBox] = []
        raw_lines: list[tuple[float, float, str]] = []

        for polygon, text, score in detections:
            if score < self.min_confidence or not text.strip():
                continue

            ys = [float(p[1]) / scale for p in polygon]
            xs = [float(p[0]) / scale for p in polygon]
            raw_lines.append((sum(ys) / 4.0, min(xs), text))

            line_words = _extract_words_from_line(
                polygon=polygon,
                text=text,
                confidence=score,
                cursor_x=cx,
                cursor_y=cy,
                scale=scale,
            )
            all_words.extend(line_words)

        all_words.sort(key=lambda w: w.distance)
        target_word = all_words[0].text if all_words else ""
        full_text = _reconstruct_bubble_text(raw_lines)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        return OCRResult(
            target_word=target_word,
            full_text=full_text,
            words=all_words,
            ocr_ms=elapsed_ms,
        )
