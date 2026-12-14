"""Runs work on a background thread and talks back to the window (v10 §17.1)."""
import logging
import queue
import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, Signal

from chronicler.runner import Stopped

_STOP = object()
logger = logging.getLogger("chronicler.ui")


class Runner(QObject):
    progress = Signal(dict)
    finished = Signal(object)
    failed = Signal(str)
    asked = Signal(object)

    def __init__(self):
        super().__init__()
        self.busy = False
        self._answers: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None

    def start(self, fn: Callable[[], object]) -> None:
        self.busy = True
        self._answers = queue.Queue()

        def work():
            try:
                result = fn()
            except Stopped:
                self.busy = False
                return
            except Exception as e:  # every failure goes to the window
                logger.exception("the work failed")
                self.busy = False
                self.failed.emit(str(e))
                return
            self.busy = False
            self.finished.emit(result)

        self._thread = threading.Thread(target=work, daemon=True)
        self._thread.start()

    def ask(self, obj: object) -> object:
        """Called on the worker thread: show `obj` to the user and wait for the answer."""
        answers = self._answers
        self.asked.emit(obj)
        value = answers.get()
        if value is _STOP:
            raise Stopped()
        return value

    def answer(self, value: object) -> None:
        self._answers.put(value)

    def stop(self, set_flag: Callable[[], None]) -> None:
        set_flag()
        self._answers.put(_STOP)

    def join(self, timeout: float) -> None:
        """Wait for the worker to end, for at most `timeout` seconds."""
        if self._thread is not None:
            self._thread.join(timeout)

    def emit_progress(self, event: dict) -> None:
        self.progress.emit(event)
