"""Interfaz flotante minimalista sin robo de foco (PySide6) y bandeja del sistema."""

from __future__ import annotations

import ctypes
import logging
import math
import sys
from typing import Callable

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QCursor,
    QFont,
    QGuiApplication,
    QIcon,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from anki_sync import AnkiSyncResult
from shortcut_config import TranslateBinding
from translator import TranslationResult

logger = logging.getLogger(__name__)

# Constantes Win32 para reforzar que la ventana jamás robe foco ni aparezca en Alt+Tab
_GWL_EXSTYLE = -20
_WS_EX_NOACTIVATE = 0x08000000
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_TRANSPARENT = 0x00000020


def _apply_win32_noactivate(widget: QWidget, click_through: bool = False) -> None:
    """Aplica estilos extendidos Win32 (sin foco, sin Alt+Tab y click-through opcional)."""
    if sys.platform != "win32":
        return
    try:
        hwnd = int(widget.winId())
        user32 = ctypes.windll.user32
        get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        get_long.argtypes = [ctypes.c_void_p, ctypes.c_int]
        get_long.restype = ctypes.c_ssize_t
        set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        set_long.restype = ctypes.c_ssize_t

        ex_style = get_long(hwnd, _GWL_EXSTYLE)
        flags = _WS_EX_NOACTIVATE | _WS_EX_TOOLWINDOW
        if click_through:
            flags |= _WS_EX_TRANSPARENT
        new_style = ex_style | flags
        if new_style != ex_style:
            set_long(hwnd, _GWL_EXSTYLE, new_style)
    except Exception as exc:
        logger.debug("No se pudo aplicar estilos Win32 no-activate: %s", exc)


class SelectionOverlay(QWidget):
    """Recuadro flotante translúcido y click-through que sigue al cursor al arrastrar."""

    def __init__(self) -> None:
        super().__init__(None)
        self._start_pos = QPoint(0, 0)
        self._current_rect = QRect()
        self._win32_styled = False

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(16)  # ~60 FPS solo mientras el usuario arrastra
        self._poll_timer.timeout.connect(self._update_from_cursor)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._win32_styled:
            _apply_win32_noactivate(self, click_through=True)
            self._win32_styled = True

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect().adjusted(1, 1, -2, -2)
        painter.fillRect(rect, QColor(99, 102, 241, 34))
        pen = QPen(QColor(129, 140, 248, 235), 2)
        painter.setPen(pen)
        painter.drawRoundedRect(rect, 4, 4)

    def begin(self) -> None:
        """Inicia la selección visual desde la posición actual del cursor."""
        self._start_pos = QCursor.pos()
        self._current_rect = QRect(self._start_pos, self._start_pos)
        self._poll_timer.start()

    def _update_from_cursor(self) -> None:
        cur = QCursor.pos()
        rect = QRect(self._start_pos, cur).normalized()
        self._current_rect = rect
        if rect.width() >= 6 or rect.height() >= 6:
            self.setGeometry(rect)
            if not self.isVisible():
                self.show()
            self.raise_()
            self.update()
        elif self.isVisible():
            self.hide()

    def finish(self) -> QRect:
        """Finaliza la selección visual, oculta el recuadro y devuelve su geometría lógica."""
        self._poll_timer.stop()
        rect = QRect(self._start_pos, QCursor.pos()).normalized()
        self._current_rect = rect
        if self.isVisible():
            self.hide()
        return rect

    def cancel(self) -> None:
        """Cancela y oculta la selección visual."""
        self._poll_timer.stop()
        self._current_rect = QRect()
        if self.isVisible():
            self.hide()


def create_tray_icon(paused: bool = False) -> QIcon:
    """Genera un icono limpio en memoria para la bandeja (activo índigo / pausado gris)."""
    size = 64
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    if paused:
        bg_color = QColor(30, 34, 43)
        border_color = QColor(100, 116, 139)
        text_color = QColor(148, 163, 184)
    else:
        bg_color = QColor(24, 28, 44)
        border_color = QColor(99, 102, 241)
        text_color = QColor(147, 197, 253)

    painter.setBrush(bg_color)
    painter.setPen(QPen(border_color, 3))
    painter.drawRoundedRect(4, 4, size - 8, size - 8, 14, 14)

    font = QFont("Segoe UI", 28, QFont.Weight.Bold)
    painter.setFont(font)
    painter.setPen(text_color)
    painter.drawText(QRect(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, "M")

    if paused:
        painter.setBrush(QColor(248, 113, 113))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(size - 18, size - 18, 12, 12)

    painter.end()
    return QIcon(pixmap)


class MangaTooltip(QWidget):
    """Tooltip flotante minimalista sin foco para mostrar traducciones al vuelo."""

    def __init__(
        self,
        auto_dismiss_ms: int = 0,
        dismiss_radius_px: int = 20,
        anki_enabled: bool = True,
        anki_hotkey: str = "S",
    ) -> None:
        super().__init__(None)
        self._auto_dismiss_ms = max(0, int(auto_dismiss_ms))
        self._dismiss_radius_px = max(6, int(dismiss_radius_px))
        self._anki_enabled = anki_enabled
        self._anki_hotkey = anki_hotkey.upper()

        self._anchor_logical = QPoint(0, 0)
        self._shown_cursor_pos: QPoint | None = None
        self._selection_rect: QRect | None = None
        self._current_result: TranslationResult | None = None
        self._win32_styled = False

        # Banderas críticas: sin barra de título, siempre arriba, sin robar foco, sin barra de tareas
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._build_ui()

        # Temporizador de auto-cierre por inactividad (4s por defecto)
        self._dismiss_timer = QTimer(self)
        self._dismiss_timer.setSingleShot(True)
        self._dismiss_timer.timeout.connect(self.dismiss)

        # Monitor ligero de movimiento del cursor (solo activo mientras el tooltip es visible)
        self._mouse_watch_timer = QTimer(self)
        self._mouse_watch_timer.setInterval(75)
        self._mouse_watch_timer.timeout.connect(self._check_mouse_distance)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)  # Espacio para sombra suave

        self._card = QFrame(self)
        self._card.setObjectName("MangaGlanceCard")
        self._card.setStyleSheet(
            """
            QFrame#MangaGlanceCard {
                background-color: rgba(17, 20, 28, 242);
                border: 1px solid rgba(148, 163, 184, 58);
                border-radius: 10px;
            }
            """
        )

        shadow = QGraphicsDropShadowEffect(self._card)
        shadow.setBlurRadius(18)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(0, 0, 0, 160))
        self._card.setGraphicsEffect(shadow)

        card_layout = QVBoxLayout(self._card)
        card_layout.setContentsMargins(12, 9, 12, 9)
        card_layout.setSpacing(3)

        # Fila superior: palabra detectada + insignia sutil de latencia/modo
        header_row = QHBoxLayout()
        header_row.setSpacing(10)

        self._word_label = QLabel()
        self._word_label.setFont(QFont("Segoe UI", 10.5, QFont.Weight.Bold))
        self._word_label.setStyleSheet("color: #93C5FD; background: transparent;")
        self._word_label.setWordWrap(True)
        self._word_label.setMaximumWidth(280)
        header_row.addWidget(self._word_label)

        header_row.addStretch(1)

        self._meta_label = QLabel()
        self._meta_label.setFont(QFont("Segoe UI", 8))
        self._meta_label.setStyleSheet("color: #64748B; background: transparent;")
        header_row.addWidget(self._meta_label)

        card_layout.addLayout(header_row)

        # Traducción principal al español
        self._translation_label = QLabel()
        self._translation_label.setFont(QFont("Segoe UI", 11, QFont.Weight.DemiBold))
        self._translation_label.setStyleSheet("color: #F8FAFC; background: transparent;")
        self._translation_label.setWordWrap(True)
        self._translation_label.setMaximumWidth(380)
        card_layout.addWidget(self._translation_label)

        # Nota ultra corta (solo si es phrasal verb / modismo)
        self._note_label = QLabel()
        self._note_label.setFont(QFont("Segoe UI", 9))
        self._note_label.setStyleSheet("color: #CBD5E1; background: transparent;")
        self._note_label.setWordWrap(True)
        self._note_label.setMaximumWidth(380)
        self._note_label.hide()
        card_layout.addWidget(self._note_label)

        # Pie discreto para guardado en Anki
        self._status_label = QLabel()
        self._status_label.setFont(QFont("Segoe UI", 8))
        self._status_label.setStyleSheet("color: #64748B; background: transparent; padding-top: 2px;")
        self._status_label.hide()
        card_layout.addWidget(self._status_label)

        outer.addWidget(self._card)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._win32_styled:
            _apply_win32_noactivate(self)
            self._win32_styled = True

    @property
    def current_result(self) -> TranslationResult | None:
        return self._current_result

    def anchor_at_current_cursor(self) -> None:
        """Guarda las coordenadas lógicas exactas del cursor en Qt al momento del gesto."""
        self._anchor_logical = QCursor.pos()
        self._selection_rect = None

    def anchor_at_rect(self, rect: QRect) -> None:
        """Ancla el tooltip justo encima del centro del recuadro seleccionado."""
        self._selection_rect = rect
        self._anchor_logical = QPoint(rect.center().x(), rect.top())

    def _position_near_anchor(self) -> None:
        """Posiciona el tooltip justo encima del cursor/recuadro sin salirse de la pantalla."""
        self.adjustSize()
        size = self.sizeHint()
        w, h = size.width(), size.height()

        anchor = self._anchor_logical
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        bounds = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)

        # Preferir mostrarlo justo encima del cursor/recuadro; si no cabe, colocarlo debajo
        x = anchor.x() - w // 2
        y = anchor.y() - h - 10
        if y < bounds.top() + 4:
            if self._selection_rect is not None:
                y = self._selection_rect.bottom() + 10
            else:
                y = anchor.y() + 18

        # Clampear dentro de los límites visibles del monitor
        margin = 6
        x = max(bounds.left() + margin, min(x, bounds.right() - w - margin))
        y = max(bounds.top() + margin, min(y, bounds.bottom() - h - margin))

        self.move(x, y)

    def _show_passive(self) -> None:
        """Muestra y eleva el tooltip sin activar la ventana ni robar foco."""
        self._position_near_anchor()
        if not self.isVisible():
            self.show()
        self.raise_()

    def show_loading(self, keep_anchor: bool = False) -> None:
        """Muestra una píldora ultracompacta de carga inmediata tras el gesto."""
        self._current_result = None
        if not keep_anchor:
            self.anchor_at_current_cursor()

        self._word_label.setText("MangaGlance")
        self._meta_label.setText("...")
        self._translation_label.setText("Leyendo...")
        self._translation_label.setStyleSheet("color: #94A3B8; background: transparent;")
        self._note_label.hide()
        self._status_label.hide()

        self._show_passive()
        self._dismiss_timer.start(12000)  # Timeout de seguridad solo para el estado de carga
        self._mouse_watch_timer.stop()

    def show_translation(self, result: TranslationResult, total_ms: float) -> None:
        """Renderiza la traducción contextualizada y la mantiene visible hasta mover el mouse."""
        self._current_result = result

        self._word_label.setText(result.target_word)
        self._meta_label.setText(f"{result.mode_used} · {int(round(total_ms))} ms")

        self._translation_label.setStyleSheet("color: #F8FAFC; background: transparent;")
        self._translation_label.setText(result.translation)

        if result.context_note:
            self._note_label.setText(result.context_note)
            self._note_label.show()
        else:
            self._note_label.hide()

        if self._anki_enabled:
            self._status_label.setStyleSheet(
                "color: #64748B; background: transparent; padding-top: 2px;"
            )
            self._status_label.setText(f"[{self._anki_hotkey}] Guardar en Anki")
            self._status_label.show()
        else:
            self._status_label.hide()

        self._show_passive()
        self._shown_cursor_pos = QCursor.pos()
        self._dismiss_timer.stop()
        if self._auto_dismiss_ms > 0:
            extra_ms = max(0, (len(result.translation) - 35) * 32)
            self._dismiss_timer.start(min(9000, self._auto_dismiss_ms + extra_ms))
        self._mouse_watch_timer.start()

    def show_message(self, title: str, detail: str, is_error: bool = False) -> None:
        """Muestra un aviso breve (ej. sin texto detectado o error de API)."""
        self._current_result = None
        self._word_label.setText(title)
        self._meta_label.setText("")
        color = "#FCA5A5" if is_error else "#CBD5E1"
        self._translation_label.setStyleSheet(f"color: {color}; background: transparent;")
        self._translation_label.setText(detail)
        self._note_label.hide()
        self._status_label.hide()

        self._show_passive()
        self._shown_cursor_pos = QCursor.pos()
        self._dismiss_timer.start(2500)
        self._mouse_watch_timer.start()

    def update_anki_status(self, status: AnkiSyncResult) -> None:
        """Actualiza el pie del tooltip con confirmación de Anki."""
        if not self.isVisible():
            return

        if status.status == "saved":
            color, prefix = "#34D399", "✓"
        elif status.status == "duplicate":
            color, prefix = "#FBBF24", "•"
        else:
            color, prefix = "#F87171", "✕"

        self._status_label.setStyleSheet(
            f"color: {color}; background: transparent; padding-top: 2px; font-weight: 600;"
        )
        self._status_label.setText(f"{prefix} {status.message}")
        self._status_label.show()
        self._position_near_anchor()

        if self._auto_dismiss_ms > 0:
            self._dismiss_timer.start(1600)

    def _check_mouse_distance(self) -> None:
        """Cierra el tooltip automáticamente en cuanto el usuario mueve el mouse."""
        if not self.isVisible():
            self._mouse_watch_timer.stop()
            return

        pos = QCursor.pos()
        origin = self._shown_cursor_pos or self._anchor_logical
        dist = math.hypot(pos.x() - origin.x(), pos.y() - origin.y())
        if dist > self._dismiss_radius_px:
            self.dismiss()

    def dismiss(self) -> None:
        """Oculta el tooltip limpiamente."""
        self._dismiss_timer.stop()
        self._mouse_watch_timer.stop()
        self._current_result = None
        self._selection_rect = None
        self._shown_cursor_pos = None
        if self.isVisible():
            self.hide()


class ShortcutDialog(QWidget):
    """Mini-diálogo oscuro para asignar el atajo de traducción y configurar la API Key."""

    _DEFAULT_HINT = (
        "Mantén presionado el atajo y arrastra para elegir un recuadro "
        "(o clic corto para una sola palabra).\n"
        "Mientras MangaGlance esté activo, Mouse 4/5 no retrocederá páginas en el navegador."
    )

    def __init__(
        self,
        initial_binding: TranslateBinding | None,
        default_binding: TranslateBinding,
        initial_api_key: str,
        on_binding_changed: Callable[[TranslateBinding | None], None],
        on_recording_changed: Callable[[bool], None],
        on_api_key_saved: Callable[[str], tuple[bool, str]],
    ) -> None:
        super().__init__(None)
        self._binding: TranslateBinding | None = initial_binding
        self._default_binding = default_binding
        self._api_key = initial_api_key
        self._on_binding_changed = on_binding_changed
        self._on_recording_changed = on_recording_changed
        self._on_api_key_saved = on_api_key_saved
        self._recording = False

        self.setWindowTitle("MangaGlance · Atajo y API Key")
        self.setWindowIcon(create_tray_icon())
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowCloseButtonHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setFixedWidth(420)
        self._build_ui()
        self._refresh_view()

    def _build_ui(self) -> None:
        self.setStyleSheet(
            """
            QWidget {
                background-color: #11141C;
                color: #F8FAFC;
                font-family: "Segoe UI";
            }
            QFrame#BindingCard, QFrame#ApiCard {
                background-color: #181D29;
                border: 1px solid rgba(148, 163, 184, 52);
                border-radius: 10px;
            }
            QLabel#Badge {
                background-color: rgba(99, 102, 241, 46);
                border: 1px solid rgba(129, 140, 248, 140);
                border-radius: 7px;
                color: #BFDBFE;
                padding: 5px 12px;
                font-size: 13px;
                font-weight: 700;
            }
            QLineEdit#ApiInput {
                background-color: #0F131C;
                border: 1px solid rgba(148, 163, 184, 70);
                border-radius: 7px;
                color: #F8FAFC;
                padding: 7px 10px;
                font-size: 12px;
            }
            QLineEdit#ApiInput:focus {
                border: 1px solid #6366F1;
            }
            QPushButton#PrimaryBtn {
                background-color: #4F46E5;
                border: 1px solid #6366F1;
                border-radius: 7px;
                color: #FFFFFF;
                padding: 8px 14px;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton#PrimaryBtn:hover {
                background-color: #6366F1;
            }
            QPushButton#PrimaryBtn[recording="true"] {
                background-color: #312E81;
                border: 1px solid #93C5FD;
                color: #E0E7FF;
            }
            QPushButton#SecondaryBtn {
                background-color: #1E2433;
                border: 1px solid rgba(148, 163, 184, 60);
                border-radius: 7px;
                color: #CBD5E1;
                padding: 8px 12px;
                font-size: 12px;
            }
            QPushButton#SecondaryBtn:hover {
                background-color: #273043;
                color: #F8FAFC;
            }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        # --- Tarjeta 1: Atajo de traducción ---
        card = QFrame(self)
        card.setObjectName("BindingCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(14, 12, 14, 12)
        card_layout.setSpacing(10)

        row = QHBoxLayout()
        title = QLabel("Atajo de traducción")
        title.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        title.setStyleSheet("color: #CBD5E1; background: transparent;")
        row.addWidget(title)
        row.addStretch(1)

        self._badge = QLabel()
        self._badge.setObjectName("Badge")
        row.addWidget(self._badge)
        card_layout.addLayout(row)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self._record_btn = QPushButton("Cambiar atajo")
        self._record_btn.setObjectName("PrimaryBtn")
        self._record_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._record_btn.clicked.connect(self._toggle_recording)
        btn_row.addWidget(self._record_btn, 1)

        self._clear_btn = QPushButton("Quitar")
        self._clear_btn.setObjectName("SecondaryBtn")
        self._clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_btn.clicked.connect(self._clear_binding)
        btn_row.addWidget(self._clear_btn)

        self._reset_btn = QPushButton("Default")
        self._reset_btn.setObjectName("SecondaryBtn")
        self._reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reset_btn.clicked.connect(self._reset_to_default)
        btn_row.addWidget(self._reset_btn)

        card_layout.addLayout(btn_row)
        root.addWidget(card)

        # --- Tarjeta 2: Google Gemini API Key ---
        api_card = QFrame(self)
        api_card.setObjectName("ApiCard")
        api_layout = QVBoxLayout(api_card)
        api_layout.setContentsMargins(14, 12, 14, 12)
        api_layout.setSpacing(8)

        api_header = QHBoxLayout()
        api_title = QLabel("Gemini API Key")
        api_title.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        api_title.setStyleSheet("color: #CBD5E1; background: transparent;")
        api_header.addWidget(api_title)
        api_header.addStretch(1)

        api_hint = QLabel("aistudio.google.com/apikey")
        api_hint.setFont(QFont("Segoe UI", 8))
        api_hint.setStyleSheet("color: #64748B; background: transparent;")
        api_header.addWidget(api_hint)
        api_layout.addLayout(api_header)

        api_row = QHBoxLayout()
        api_row.setSpacing(6)

        self._api_input = QLineEdit()
        self._api_input.setObjectName("ApiInput")
        self._api_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._api_input.setPlaceholderText("Pega tu GEMINI_API_KEY (AIza...)")
        self._api_input.setText(self._api_key)
        self._api_input.returnPressed.connect(self._save_api_key)
        api_row.addWidget(self._api_input, 1)

        self._toggle_eye_btn = QPushButton("Ver")
        self._toggle_eye_btn.setObjectName("SecondaryBtn")
        self._toggle_eye_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._toggle_eye_btn.setFixedWidth(62)
        self._toggle_eye_btn.clicked.connect(self._toggle_api_visibility)
        api_row.addWidget(self._toggle_eye_btn)

        self._save_api_btn = QPushButton("Guardar")
        self._save_api_btn.setObjectName("PrimaryBtn")
        self._save_api_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_api_btn.clicked.connect(self._save_api_key)
        api_row.addWidget(self._save_api_btn)

        api_layout.addLayout(api_row)
        root.addWidget(api_card)

        self._feedback_label = QLabel()
        self._feedback_label.setWordWrap(True)
        self._feedback_label.setFont(QFont("Segoe UI", 9))
        self._feedback_label.setStyleSheet("color: #94A3B8; background: transparent;")
        root.addWidget(self._feedback_label)

    def _toggle_api_visibility(self) -> None:
        is_hidden = self._api_input.echoMode() == QLineEdit.EchoMode.Password
        self._api_input.setEchoMode(
            QLineEdit.EchoMode.Normal if is_hidden else QLineEdit.EchoMode.Password
        )
        self._toggle_eye_btn.setText("Ocultar" if is_hidden else "Ver")

    def _save_api_key(self) -> None:
        self._set_recording(False)
        raw_key = self._api_input.text().strip()
        ok, message = self._on_api_key_saved(raw_key)
        if ok:
            self._api_key = raw_key
            self._set_feedback(f"✓ {message}", "#34D399")
        else:
            self._set_feedback(f"⚠ {message}", "#FBBF24")

    def _set_feedback(self, text: str, color: str = "#94A3B8") -> None:
        self._feedback_label.setStyleSheet(f"color: {color}; background: transparent;")
        self._feedback_label.setText(text)
        self.adjustSize()

    def _refresh_view(self) -> None:
        self._badge.setText(self._binding.display_label() if self._binding else "Sin asignar")
        self._record_btn.setProperty("recording", "true" if self._recording else "false")
        self._record_btn.style().unpolish(self._record_btn)
        self._record_btn.style().polish(self._record_btn)
        if self._recording:
            self._record_btn.setText("Pulsa un botón del mouse… (Esc cancela)")
        else:
            self._record_btn.setText("Cambiar atajo")
        self._clear_btn.setEnabled((not self._recording) and (self._binding is not None))
        self._reset_btn.setEnabled(not self._recording)

    def _set_recording(self, active: bool) -> None:
        if self._recording == active:
            return
        self._recording = active
        self._refresh_view()
        self._on_recording_changed(active)

    def _toggle_recording(self) -> None:
        if self._recording:
            self.cancel_recording()
        else:
            self._set_recording(True)
            self._set_feedback(
                "Presiona Mouse 4, Mouse 5, Mouse 3 o Modificador + Clic del mouse.\n"
                "Pulsa Esc o vuelve a hacer clic en el botón para cancelar.",
                "#93C5FD",
            )

    def _clear_binding(self) -> None:
        self._set_recording(False)
        self._binding = None
        self._on_binding_changed(None)
        self._refresh_view()
        self._set_feedback(
            "✓ Atajo quitado. Los botones del mouse (incluido Atrás en el navegador) "
            "funcionan con normalidad.",
            "#34D399",
        )

    def _reset_to_default(self) -> None:
        self._set_recording(False)
        self._binding = self._default_binding
        self._on_binding_changed(self._binding)
        self._refresh_view()
        self._set_feedback(
            f"✓ Restaurado al valor predeterminado: {self._binding.display_label()}",
            "#34D399",
        )

    def open_dialog(
        self,
        current_binding: TranslateBinding | None,
        current_api_key: str = "",
        prompt_api_key: bool = False,
    ) -> None:
        self._binding = current_binding
        self._api_key = current_api_key
        self._api_input.setText(current_api_key)
        self._api_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._toggle_eye_btn.setText("Ver")
        self._set_recording(False)
        self._refresh_view()
        if prompt_api_key:
            self._set_feedback(
                "⚠ Pega tu GEMINI_API_KEY de Google AI Studio y pulsa Guardar para activar las traducciones.",
                "#FBBF24",
            )
        else:
            self._set_feedback(self._DEFAULT_HINT, "#94A3B8")
        self.show()
        self.raise_()
        self.activateWindow()
        if prompt_api_key:
            self._api_input.setFocus()

    def apply_captured_binding(self, candidate: TranslateBinding) -> None:
        """Valida y aplica el botón/combinación capturado por el hook global."""
        if not self._recording:
            return

        ok, err = candidate.validate()
        if not ok:
            self._set_feedback(f"⚠ {err}", "#FBBF24")
            return

        self._set_recording(False)
        self._binding = candidate
        self._on_binding_changed(candidate)
        self._refresh_view()
        self._set_feedback(
            f"✓ Atajo guardado y activo: {candidate.display_label()}\n"
            "Ya puedes cerrar esta ventana y probarlo manteniendo presionado el botón.",
            "#34D399",
        )

    def cancel_recording(self) -> None:
        if self._recording:
            self._set_recording(False)
            self._set_feedback(self._DEFAULT_HINT, "#94A3B8")

    def mousePressEvent(self, event) -> None:
        # Si el usuario hace clic izquierdo solo sobre el fondo mientras graba, mostrar guía clara
        if self._recording and event.button() == Qt.MouseButton.LeftButton:
            self._set_feedback(
                "⚠ Clic izquierdo solo no está permitido para no bloquear Windows. "
                "Añade Alt/Ctrl/Shift o presiona Mouse 3, Mouse 4 o Mouse 5.",
                "#FBBF24",
            )
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            if self._recording:
                self.cancel_recording()
            else:
                self.hide()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:
        # Cerrar esta ventana nunca cierra MangaGlance: solo la oculta
        self._set_recording(False)
        self.hide()
        event.ignore()


class SystemTrayController:
    """Icono minimalista en la bandeja del sistema de Windows para controlar MangaGlance."""

    def __init__(
        self,
        initial_mode: str,
        binding_label: str,
        on_open_shortcut_dialog: Callable[[], None],
        on_mode_change: Callable[[str], None],
        on_toggle_pause: Callable[[bool], None],
        on_quit: Callable[[], None],
    ) -> None:
        self._binding_label = binding_label
        self._on_open_shortcut_dialog = on_open_shortcut_dialog
        self._on_mode_change = on_mode_change
        self._on_toggle_pause = on_toggle_pause
        self._paused = False

        self.tray = QSystemTrayIcon(create_tray_icon(paused=False))
        self.tray.activated.connect(self._on_tray_activated)

        menu = QMenu()

        self._header_action = QAction(menu)
        self._header_action.setEnabled(False)
        menu.addAction(self._header_action)

        self._shortcut_action = QAction("Atajo y API Key…", menu)
        self._shortcut_action.triggered.connect(on_open_shortcut_dialog)
        menu.addAction(self._shortcut_action)
        menu.addSeparator()

        mode_group = QActionGroup(menu)
        mode_group.setExclusive(True)

        self._hybrid_action = QAction("Modo Híbrido (RapidOCR + Gemini)", menu, checkable=True)
        self._vision_action = QAction("Modo Visión Directa (Gemini Vision)", menu, checkable=True)
        mode_group.addAction(self._hybrid_action)
        mode_group.addAction(self._vision_action)

        if initial_mode == "vision":
            self._vision_action.setChecked(True)
        else:
            self._hybrid_action.setChecked(True)

        self._hybrid_action.triggered.connect(lambda: self._on_mode_change("hybrid"))
        self._vision_action.triggered.connect(lambda: self._on_mode_change("vision"))
        menu.addAction(self._hybrid_action)
        menu.addAction(self._vision_action)
        menu.addSeparator()

        self._pause_action = QAction("Pausar captura", menu, checkable=True)
        self._pause_action.triggered.connect(self._handle_pause)
        menu.addAction(self._pause_action)

        quit_action = QAction("Salir", menu)
        quit_action.triggered.connect(on_quit)
        menu.addAction(quit_action)

        self.tray.setContextMenu(menu)
        self._refresh_labels()
        self.tray.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._on_open_shortcut_dialog()

    def _refresh_labels(self) -> None:
        if self._paused:
            self._header_action.setText(f"MangaGlance · Pausado ({self._binding_label})")
            self.tray.setToolTip("MangaGlance (Pausado)")
        else:
            self._header_action.setText(f"MangaGlance · {self._binding_label}")
            self.tray.setToolTip(f"MangaGlance ({self._binding_label})")

    def update_binding_label(self, binding_label: str) -> None:
        self._binding_label = binding_label
        self._refresh_labels()

    def _handle_pause(self, checked: bool) -> None:
        self._paused = checked
        self._pause_action.setText("Reanudar captura" if checked else "Pausar captura")
        self.tray.setIcon(create_tray_icon(paused=checked))
        self._refresh_labels()
        self._on_toggle_pause(checked)
