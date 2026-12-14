"""The menu overlay of the Genesis and World screens (v10 §17.8): To main menu, Settings, Exit."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QStackedWidget,
                               QVBoxLayout, QWidget)

from chronicler.prefs import TONES, UNITS

MENU_BUTTON = "☰"
MENU_SIDE = 32
UNITS_ITEMS = tuple(reversed(UNITS))   # "US", "SI"
OVERLAY_STYLE = ("#menu_overlay { background: rgba(0, 0, 0, 140); }"
                 "#menu_panel { background: palette(window); border: 1px solid palette(mid); }")


def menu_button(window) -> QPushButton:
    """The small button that opens the menu; every screen that offers the menu puts one in its top right."""
    button = QPushButton(MENU_BUTTON)
    button.setToolTip("Menu")
    button.setFixedSize(MENU_SIDE, MENU_SIDE)
    button.clicked.connect(window.show_menu)
    return button


def top_row(button: QPushButton) -> QHBoxLayout:
    row = QHBoxLayout()
    row.addStretch()
    row.addWidget(button)
    return row


class MenuOverlay(QFrame):
    """Covers the screen under it, inside the window: no new window is opened."""

    def __init__(self, window):
        super().__init__(window.stack)
        self.main_window = window
        self.setObjectName("menu_overlay")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(OVERLAY_STYLE)
        self.setFocusPolicy(Qt.StrongFocus)

        self.to_main_button = QPushButton("To main menu")
        self.settings_button = QPushButton("Settings")
        self.exit_button = QPushButton("Exit")
        self.close_button = QPushButton("Back")
        main_page = QWidget()
        col = QVBoxLayout(main_page)
        for b in (self.to_main_button, self.settings_button, self.exit_button, self.close_button):
            col.addWidget(b)

        self.units_label = QLabel("Metric system")
        self.units_combo = QComboBox()
        self.units_combo.addItems(UNITS_ITEMS)
        self.tone_label = QLabel("Tone")
        self.tone_combo = QComboBox()
        self.tone_combo.addItems(TONES)
        self.tone_note_edit = QLineEdit()
        self.tone_note_edit.setPlaceholderText("Describe the tone in one line")
        self.tone_note_edit.setMaxLength(window.settings.limits.note_chars)
        self.back_button = QPushButton("Back")
        settings_page = QWidget()
        form = QVBoxLayout(settings_page)
        for w in (self.units_label, self.units_combo, self.tone_label, self.tone_combo, self.tone_note_edit,
                  self.back_button):
            form.addWidget(w)

        self.pages = QStackedWidget()
        self.pages.addWidget(main_page)
        self.pages.addWidget(settings_page)
        self.panel = panel = QFrame()
        panel.setObjectName("menu_panel")
        QVBoxLayout(panel).addWidget(self.pages)
        middle = QHBoxLayout()
        middle.addStretch()
        middle.addWidget(panel)
        middle.addStretch()
        outer = QVBoxLayout(self)
        outer.addStretch()
        outer.addLayout(middle)
        outer.addStretch()

        self.to_main_button.clicked.connect(lambda: window.to_main_menu())
        self.settings_button.clicked.connect(lambda: self.pages.setCurrentIndex(1))
        self.exit_button.clicked.connect(lambda: window.close())
        self.back_button.clicked.connect(lambda: self.pages.setCurrentIndex(0))
        self.close_button.clicked.connect(self.hide)
        self.units_combo.currentTextChanged.connect(lambda units: window.set_units(units))
        self.tone_combo.currentTextChanged.connect(self._tone_changed)
        self.tone_note_edit.editingFinished.connect(self._tone_changed)
        self.hide()

    def _tone_changed(self) -> None:
        tone = self.tone_combo.currentText()
        self.tone_note_edit.setVisible(tone == "other")
        self.main_window.set_tone(tone, self.tone_note_edit.text())

    def open(self, units: str, tone: str, tone_note: str) -> None:
        for w in (self.units_combo, self.tone_combo, self.tone_note_edit):
            w.blockSignals(True)
        self.units_combo.setCurrentText(units)
        self.tone_combo.setCurrentText(tone)
        self.tone_note_edit.setText(tone_note)
        self.tone_note_edit.setVisible(tone == "other")
        for w in (self.units_combo, self.tone_combo, self.tone_note_edit):
            w.blockSignals(False)
        self.pages.setCurrentIndex(0)
        self.fit()
        self.raise_()
        self.show()
        self.setFocus()

    def fit(self) -> None:
        self.setGeometry(self.parentWidget().rect())

    def mousePressEvent(self, event) -> None:
        if self.panel.geometry().contains(event.position().toPoint()):
            super().mousePressEvent(event)
        else:
            self.hide()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(event)
