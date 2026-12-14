"""The debug view of a message (§13.6): every call of its action, with the lines of the world log."""
import logging

from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QDialog, QPlainTextEdit, QVBoxLayout

from src.logs import call_lines

DEBUG_WIDTH = 1300
DEBUG_HEIGHT = 800


def debug_lines(debug: list[dict]) -> list[str]:
    """The text lines of the message's calls: for each a head line with its start and the seconds it waited on the
    model, then its lines of the world log, each led by the level."""
    out = []
    for e in debug:
        out.append(f"{e.get('kind')} started={e.get('started') or ''} "
                   f"model_seconds={float(e.get('model_seconds') or 0):.1f}")
        out += [f"{logging.getLevelName(level)} {text}" for level, text in call_lines(e)]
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
