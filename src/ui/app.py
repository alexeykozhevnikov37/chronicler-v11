"""The desktop application: main window, start menu, Load world (v10 §17.1, §17.2)."""
import logging
import os
import sys
import threading
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QApplication, QLabel, QListWidget, QListWidgetItem, QMainWindow,
                               QMessageBox, QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from chronicler.config import Settings, load_settings
from chronicler.genesis import GenesisFlow
from chronicler.logs import setup_logging
from chronicler.prefs import clean_tone_note, prefs_path, save_tone, save_units
from chronicler.prompts import verify_prompts, verify_tones
from chronicler.runner import make_client
from chronicler.session import SessionError, WorldSession
from chronicler.ui.genesis_view import GenesisView
from chronicler.ui.menu import MenuOverlay
from chronicler.ui.runner import Runner
from chronicler.ui.world_view import WorldView
from chronicler.worlds import clean_unfinished, list_worlds

logger = logging.getLogger("chronicler.ui")
NO_KEY = "Set ANTHROPIC_API_KEY to start."
CLOSE_QUESTION = "The Chronicler is still working. Closing abandons the current action. Close anyway?"
LEAVE_QUESTION = "The Chronicler is still working. Leaving abandons the current action. Leave anyway?"


def apply_font(app: QApplication) -> None:
    app.setFont(QFont("Verdana"))
    app.setStyleSheet("* { font-family: Verdana, sans-serif; }")


class StartMenu(QWidget):
    def __init__(self, window: "MainWindow"):
        super().__init__()
        self.new_button = QPushButton("New world")
        self.load_button = QPushButton("Load world")
        self.exit_button = QPushButton("Exit")
        self.notice = QLabel("")
        layout = QVBoxLayout(self)
        for w in (self.notice, self.new_button, self.load_button, self.exit_button):
            layout.addWidget(w)
        layout.addStretch()
        has_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
        self.notice.setText("" if has_key else NO_KEY)
        self.new_button.setEnabled(has_key)
        self.load_button.setEnabled(has_key)
        self.new_button.clicked.connect(window.show_genesis)
        self.load_button.clicked.connect(window.show_load)
        self.exit_button.clicked.connect(window.close)


class LoadWorld(QWidget):
    def __init__(self, window: "MainWindow"):
        super().__init__()
        self.main_window = window
        self.list = QListWidget()
        self.error = QLabel("")
        self.error.setWordWrap(True)
        self.back_button = QPushButton("Back")
        layout = QVBoxLayout(self)
        layout.addWidget(self.list)
        layout.addWidget(self.error)
        layout.addWidget(self.back_button)
        layout.addStretch()
        self.ids: list[str] = []
        self.list.itemActivated.connect(self._open)
        self.back_button.clicked.connect(window.show_start)

    def refresh(self) -> None:
        self.error.setText("")
        self.list.clear()
        settings = self.main_window.settings
        entries = list_worlds(settings)
        self.ids = [e.id for e in entries]
        for e in entries:
            self.list.addItem(QListWidgetItem(f"{e.name} — {e.date} (changed {e.changed})"))
        if entries:
            rows = settings.limits.load_rows
            self.list.setMaximumHeight(self.list.sizeHintForRow(0) * rows + 2 * self.list.frameWidth() + 1)

    def _open(self, item: QListWidgetItem) -> None:
        self.error.setText("")
        wid = self.ids[self.list.row(item)]
        w = self.main_window
        w.select_log(wid)
        logger.info("Load world: '%s'", wid)
        try:
            session = w.session_factory(w.settings, wid, w.client_factory(), w.runner.emit_progress)
        except SessionError as e:
            self.error.setText(str(e))
            return
        w.open_world(session)


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings, client_factory, session_factory=WorldSession.open,
                 genesis_factory=GenesisFlow):
        super().__init__()
        self.settings = settings
        self.client_factory = client_factory
        self.session_factory = session_factory
        self.genesis_factory = genesis_factory
        self.runner = Runner()
        self.session = None
        apply_font(QApplication.instance())
        self.setWindowTitle("Chronicler")
        self.resize(settings.limits.window_width, settings.limits.window_height)
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self.start = StartMenu(self)
        self.load = LoadWorld(self)
        self.genesis_view: QWidget = QWidget()
        self.genesis_stop = threading.Event()
        self.world_view: QWidget = QWidget()
        for w in (self.start, self.load, self.genesis_view, self.world_view):
            self.stack.addWidget(w)
        self.menu = MenuOverlay(self)

    def select_log(self, world: str | None) -> Path:
        """Write the log of `world` from now on (the application's own log when `world` is None)."""
        return setup_logging(self.settings.logs_dir, self.settings.limits, world)

    # ---- the menu overlay --------------------------------------------------
    def show_menu(self) -> None:
        self.menu.open(self.settings.units, self.settings.tone, self.settings.tone_note)

    def hide_menu(self) -> None:
        self.menu.hide()

    def to_main_menu(self) -> None:
        """Leave the open world or Genesis for the start menu, abandoning work that still runs."""
        if self.runner.busy:
            answer = QMessageBox.question(self, "Chronicler", LEAVE_QUESTION,
                                          QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                return
            self._stop_work()
            if self.runner.busy:   # the worker did not end in time: its session stays open for it
                return
        if self.session is not None:
            self.session.close()
            self.session = None
        self.hide_menu()
        self.show_start()

    def set_units(self, units: str) -> None:
        """Keep the measuring system and give it to the open world or Genesis for their next calls."""
        self.settings = replace(self.settings, units=units)
        logger.info("Update settings: units=%s", units)
        try:
            save_units(prefs_path(), units)
        except OSError:   # the choice still holds for this run
            logger.exception("the units preference could not be saved")
        if self.session is not None:
            self.session.set_units(units)
        flow = getattr(self.genesis_view, "_flow", None)
        if flow is not None:
            flow.set_units(units)

    def set_tone(self, tone: str, note: str = "") -> None:
        """Keep the tone and give it to the open world or Genesis for their next calls."""
        note = clean_tone_note(note, self.settings.limits.note_chars) if tone == "other" else ""
        self.settings = replace(self.settings, tone=tone, tone_note=note)
        logger.info("Update settings: tone=%s", tone)
        try:
            save_tone(prefs_path(), tone, note)
        except OSError:   # the choice still holds for this run
            logger.exception("the tone preference could not be saved")
        if self.session is not None:
            self.session.set_tone(tone, note)
        flow = getattr(self.genesis_view, "_flow", None)
        if flow is not None:
            flow.set_tone(tone, note)

    def _stop_work(self) -> None:
        self.runner.stop(self.session.stop if self.session else self.genesis_stop.set)
        self.runner.join(self.settings.limits.close_wait_s)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.menu.isVisible():
            self.menu.fit()

    def show_start(self) -> None:
        self.select_log(None)
        logger.info("Start menu")
        self.stack.setCurrentWidget(self.start)

    def show_load(self) -> None:
        self.load.refresh()
        self.stack.setCurrentWidget(self.load)

    def show_genesis(self) -> GenesisView:
        self.stack.removeWidget(self.genesis_view)
        self.genesis_view.deleteLater()
        self.genesis_stop = threading.Event()
        logger.info("Start Genesis")
        self.genesis_view = GenesisView(self)
        self.stack.addWidget(self.genesis_view)
        self.stack.setCurrentWidget(self.genesis_view)
        return self.genesis_view

    def open_world(self, session) -> None:
        self.session = session
        self.stack.removeWidget(self.world_view)
        self.world_view.deleteLater()
        self.world_view = WorldView(self, session)
        self.stack.addWidget(self.world_view)
        self.stack.setCurrentWidget(self.world_view)

    def closeEvent(self, event) -> None:
        if self.runner.busy:
            answer = QMessageBox.question(self, "Chronicler", CLOSE_QUESTION,
                                          QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                event.ignore()
                return
            self._stop_work()
        if self.session is not None:
            self.session.close()
            self.session = None
        event.accept()


def main() -> int:
    settings = load_settings()
    setup_logging(settings.logs_dir, settings.limits)
    logger.info("Application started")
    verify_prompts(settings.prompts_dir)
    verify_tones(settings.tone_dir)
    app = QApplication(sys.argv)
    apply_font(app)
    clean_unfinished(settings)
    window = MainWindow(settings, make_client)
    window.show()
    return app.exec()
