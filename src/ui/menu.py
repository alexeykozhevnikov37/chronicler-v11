"""The menu overlay of the Genesis and World screens (§13.8): To main menu, Settings, Exit."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QSlider, QStackedWidget,
                               QVBoxLayout, QWidget)

from src.prefs import UNITS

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
        limits = window.settings.limits
        self.realistic_label = QLabel("Realistic")
        self.register_slider = QSlider(Qt.Horizontal)
        self.register_slider.setRange(limits.register_min, limits.register_max)
        self.register_slider.setSingleStep(limits.register_step)
        self.register_slider.setPageStep(limits.register_step)
        self.register_slider.setMinimumWidth(limits.button_width)
        self.mythic_label = QLabel("Mythic")
        register_row = QHBoxLayout()
        for w in (self.realistic_label, self.register_slider, self.mythic_label):
            register_row.addWidget(w)
        self.back_button = QPushButton("Back")
        settings_page = QWidget()
        form = QVBoxLayout(settings_page)
        form.addWidget(self.units_label)
        form.addWidget(self.units_combo)
        form.addLayout(register_row)
        form.addWidget(self.back_button)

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
        self.register_slider.valueChanged.connect(self._register_changed)
        self.hide()

    def _register_changed(self, value: int) -> None:
        """The slider takes any number while it is dragged; only its steps are kept."""
        limits = self.main_window.settings.limits
        steps = round((value - limits.register_min) / limits.register_step)
        snapped = limits.register_min + steps * limits.register_step
        if snapped != value:
            self.register_slider.setValue(snapped)   # comes back here with the step
            return
        self.main_window.set_register(value)

    def open(self, units: str, register: int) -> None:
        for w in (self.units_combo, self.register_slider):
            w.blockSignals(True)
        self.units_combo.setCurrentText(units)
        self.register_slider.setValue(register)
        for w in (self.units_combo, self.register_slider):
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
