"""Okno ustawień: zasobnik, autostart, aktualizacje i kontrola plików aplikacji."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .widgets import GlowButton, MessageDialog, Theme, body_font


class Switch(QAbstractButton):
    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(46, 26)
        self.setFocusPolicy(Qt.NoFocus)
        if Theme.hover_cursor is not None:
            self.setCursor(Theme.hover_cursor)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on, live = self.isChecked(), self.isEnabled()
        track = QRectF(1, 2, 44, 22)
        fill = QColor(Theme.color("accent")) if on else QColor(0, 0, 0, 110)
        if not live:
            fill = QColor(96, 104, 128, 90)
        p.setPen(QPen(QColor(255, 255, 255, 80 if live else 35), 1.0))
        p.setBrush(fill)
        p.drawRoundedRect(track, 11, 11)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 240 if live else 90))
        p.drawEllipse(QRectF(24 if on else 4, 5, 16, 16))


class ToggleRow(QWidget):
    toggled = Signal(bool)

    def __init__(self, title: str, text: str, checked: bool, width: int, parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 4, 0, 4)
        row.setSpacing(14)
        column = QVBoxLayout()
        column.setSpacing(3)
        head = QLabel(title)
        head.setFont(body_font(10.5, bold=True))
        head.setStyleSheet("color:white; background:transparent;")
        body = QLabel(text)
        body.setWordWrap(True)
        body.setFont(body_font(9.0))
        body.setStyleSheet("color:rgba(255,255,255,175); background:transparent;")
        inner = width - 46 - 14
        head.setFixedWidth(inner)
        body.setFixedWidth(inner)
        body.setMinimumHeight(body.heightForWidth(inner))
        column.addWidget(head)
        column.addWidget(body)
        row.addLayout(column, 1)
        self.switch = Switch(checked)
        self.switch.toggled.connect(self.toggled.emit)
        row.addWidget(self.switch, 0, Qt.AlignTop)


class SettingsDialog(MessageDialog):
    tray_changed = Signal(bool)
    autostart_changed = Signal(bool)
    check_updates = Signal()
    check_files = Signal()

    def __init__(self, parent, *, tray: bool, tray_available: bool, autostart: bool, installed: bool,
                 compiled: bool):
        super().__init__(parent, "Ustawienia", "Domyślnie nic nie działa w tle: zamknięcie okna kończy program.",
                         ok_text="Zamknij")
        layout = self.layout()
        inner = self.width() - layout.contentsMargins().left() - layout.contentsMargins().right()
        self.row_tray = ToggleRow(
            "Chowaj do zasobnika i pilnuj plików",
            "Zamknięcie okna chowa instalator przy zegarze. Gdy gra przywróci oryginalne pliki, wgrywa "
            "tłumaczenie z powrotem (nigdy na nowszą wersję gry). Potrzebuje ok. 80 MB na dysku z grą.",
            tray and tray_available, inner)
        self.row_tray.switch.setEnabled(tray_available)
        self.row_autostart = ToggleRow(
            "Uruchamiaj razem z Windows (w zasobniku)",
            "Osobna zgoda, działa razem z zasobnikiem." if installed
            else "Dostępne tylko w wersji instalowanej.",
            autostart, inner)
        self.row_autostart.switch.setEnabled(installed and tray)
        self.row_tray.toggled.connect(self._on_tray)
        self.row_autostart.toggled.connect(self.autostart_changed.emit)
        self._installed = installed
        layout.insertWidget(2, self.row_tray)
        layout.insertWidget(3, self.row_autostart)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.btn_updates = GlowButton("Sprawdź aktualizacje", "ghost", height=38, size=9.5)
        self.btn_files = GlowButton("Sprawdź pliki aplikacji", "ghost", height=38, size=9.5)
        self.btn_files.setEnabled(compiled)
        self.btn_updates.clicked.connect(self._updates)
        self.btn_files.clicked.connect(self._files)
        buttons.addWidget(self.btn_updates)
        buttons.addWidget(self.btn_files)
        layout.insertLayout(4, buttons)
        self.adjustSize()

    def _on_tray(self, on: bool) -> None:
        self.row_autostart.switch.setEnabled(self._installed and on)
        if not on:
            self.row_autostart.switch.setChecked(False)
        self.tray_changed.emit(on)

    def _updates(self) -> None:
        self.accept()
        self.check_updates.emit()

    def _files(self) -> None:
        self.accept()
        self.check_files.emit()
