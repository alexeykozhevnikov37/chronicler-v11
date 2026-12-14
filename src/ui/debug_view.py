"""The debug view of a message (v10 §17.6): its calls, timings, file lists and app moves, as the world log shows them."""
import logging

from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QDialog, QPlainTextEdit, QVBoxLayout

from chronicler.logs import call_lines

DEBUG_WIDTH = 1300
DEBUG_HEIGHT = 800


def debug_lines(debug: list[dict]) -> list[str]:
    """The text lines of the message's debug entries: the lines of the world log, each led by the start time and level."""
    out = []
    for e in debug:
        started = str(e.get("started") or "")
        for level, text in call_lines(e):
            out.append(f"{started} {logging.getLevelName(level)} {text}".lstrip())
    return out


class DebugDialog(QDialog):
    def __init__(self, message, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Debug: {message.text}")
        self.resize(DEBUG_WIDTH, DEBUG_HEIGHT)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.view.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.view.setPlainText("\n".join(debug_lines(message.debug)))
        QVBoxLayout(self).addWidget(self.view)
