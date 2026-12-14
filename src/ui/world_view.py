"""The World screen (§13.3, §13.4): the Chronicle panel, the selected message and the status."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QListWidget, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from src.calendar import Span
from src.config import Limits
from src.blocks import ChoiceBlock
from src.session import Rejected, UndoNotice
from src.ui import texts
from src.ui.texts import ERROR_STYLE
from src.ui.debug_view import DebugDialog
from src.ui.menu import menu_button, top_row
from src.ui.actions_view import ChoiceBlockWidget, NextActions, QuestionWidget

HOURGLASS = ("⏳", "⌛")
PARAGRAPHS = ("note", "narrative", "text")
RED = ("error", "failure")
HEADER_KINDS = ("observe", "intervene")
WAITING_EVENTS = ("call", "tool", "phase")   # the progress events the waiting text follows
ONGOING_TITLE = "Ongoing events:"
BUG = "🐞"
DEBUG_SIDE = 32


def _label(text: str = "", style: str = "") -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    if style:
        label.setStyleSheet(style)
    return label


class ChroniclePanel(QWidget):
    def __init__(self):
        super().__init__()
        self.header = QLabel("Chronicle")
        self.list = QListWidget()
        self.list.setTextElideMode(Qt.ElideRight)
        self.list.setWordWrap(False)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        layout = QVBoxLayout(self)
        layout.addWidget(self.header)
        layout.addWidget(self.list)
        self._glyph = ""

    @staticmethod
    def row_text(message) -> str:
        return " ".join(message.text.split())

    def set_hourglass(self, glyph: str, last_text: str) -> None:
        self._glyph = glyph
        item = self.list.item(self.list.count() - 1)
        if item is not None:
            item.setText(f"{glyph} {last_text}" if glyph else last_text)

    def hourglass_text(self) -> str:
        return self._glyph


class StatusArea(QWidget):
    def __init__(self, limits: Limits | None = None):
        super().__init__()
        self._rows = (limits or Limits()).ongoing_shown
        self.status_label = QLabel("")
        self.status_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.ongoing_title = QLabel(ONGOING_TITLE)
        self.ongoing_labels: list[QLabel] = []
        self._items = QWidget()
        self._items_layout = QVBoxLayout(self._items)
        self._items_layout.setContentsMargins(0, 0, 0, 0)
        self.ongoing_scroll = QScrollArea()   # grows with its entries up to `ongoing_shown` lines, then scrolls
        self.ongoing_scroll.setWidgetResizable(True)
        self.ongoing_scroll.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.ongoing_scroll.setFrameShape(QFrame.NoFrame)
        self.ongoing_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.ongoing_scroll.setWidget(self._items)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)   # a slim label, no frame around it
        self._layout.addWidget(self.status_label)
        self._layout.addWidget(self.ongoing_title)
        self._layout.addWidget(self.ongoing_scroll)
        self.ongoing_scroll.setVisible(False)

    def show_status(self, status) -> None:
        self.status_label.setText(status.line)
        for label in self.ongoing_labels:
            self._items_layout.removeWidget(label)
            label.deleteLater()
        self.ongoing_labels = [_label(line) for line in status.ongoing]
        for label in self.ongoing_labels:
            self._items_layout.addWidget(label)
            label.show()   # a widget added to a shown parent stays hidden until then, and counts as 0 high
        self.ongoing_title.setVisible(bool(status.ongoing))
        self.ongoing_scroll.setVisible(bool(status.ongoing))
        self._fit()

    def _fit(self) -> None:
        """Height of the entries, but at most `ongoing_shown` lines."""
        width = self.ongoing_scroll.viewport().width()
        if width <= 1:
            width = self.width()
        wanted = self._items_layout.totalHeightForWidth(width) if width > 1 else self._items.sizeHint().height()
        wanted = max(wanted, self._items_layout.sizeHint().height())
        cap = self._rows * self.fontMetrics().lineSpacing()
        self.ongoing_scroll.setFixedHeight(min(wanted, cap) + 2 * self.ongoing_scroll.frameWidth())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()


class MessageView(QWidget):
    """The text of one message and its parts, in order."""

    def __init__(self):
        super().__init__()
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self.widgets: list[QWidget] = []
        self.pending: QWidget | None = None   # an asked question or block, shown below the parts
        self.on_choice = lambda choice: None
        self.answerable = False   # the worker waits for an answer: only then can a block be answered

    def show_message(self, message, is_last: bool) -> None:
        for w in self.widgets:
            self._layout.removeWidget(w)
            if w is self.pending:
                w.hide()
            else:
                w.deleteLater()
        self.widgets = []
        if message is None:
            return
        title = _label(message.text)
        title.setStyleSheet("font-weight: bold;")
        self._add(title)
        for part in message.parts:
            if part.type in PARAGRAPHS:
                self._add(_label(part.text))
            elif part.type in RED:
                self._add(_label(part.text, ERROR_STYLE))
            elif part.type == "question":
                if part.reply is None and is_last and isinstance(self.pending, QuestionWidget):
                    continue   # the pending widget below asks it, and keeps what was typed
                self._add(_label(part.text))
                if part.reply is not None:
                    self._add(_label(part.reply))
            elif part.type == "block" and part.block is not None:
                widget = ChoiceBlockWidget(part.block)
                if part.chosen is None and self.answerable and is_last and message.state == "running":
                    widget.chosen.connect(self.on_choice)
                else:
                    widget.read_only(part.chosen)
                self._add(widget)
        if is_last and self.pending is not None:
            self._add(self.pending)
            self.pending.show()   # it was hidden when the last render removed it

    def open_block(self) -> ChoiceBlockWidget | None:
        return next((w for w in self.widgets if isinstance(w, ChoiceBlockWidget) and not w.is_read_only()), None)

    def _add(self, w: QWidget) -> None:
        self.widgets.append(w)
        self._layout.addWidget(w)


class WorldView(QWidget):
    def __init__(self, window, session):
        super().__init__()
        self.main_window = window
        self.session = session
        self.runner = window.runner
        self._acting = False
        self._action_kind = ""
        self._event: dict | None = None
        self._span: Span | None = None
        self._glyph_index = 0
        self._awaiting = False   # the worker waits in runner.ask for an answer

        self.panel = ChroniclePanel()
        self.message_view = MessageView()
        self.header_label = QLabel("")
        self.waiting_label = QLabel("")
        self.status = StatusArea(window.settings.limits)
        self.notice_label = _label()
        self.actions = NextActions(self, session)
        self.debug_button = QPushButton(BUG)
        self.debug_button.setToolTip("Debug")
        self.debug_button.setFixedSize(DEBUG_SIDE, DEBUG_SIDE)
        self.debug_button.clicked.connect(self._debug_clicked)
        self.menu_button = menu_button(window)

        # Only the message scrolls; the waiting text, the status and the actions stay in view.
        messages = QWidget()
        mcol = QVBoxLayout(messages)
        mcol.setContentsMargins(0, 0, 0, 0)
        mcol.addWidget(self.message_view)
        mcol.addStretch()
        self.message_scroll = QScrollArea()
        self.message_scroll.setWidgetResizable(True)
        self.message_scroll.setWidget(messages)
        debug_row = QHBoxLayout()
        debug_row.addStretch()
        debug_row.addWidget(self.debug_button)
        right = QVBoxLayout()
        right.addLayout(top_row(self.menu_button))
        right.addWidget(self.header_label)
        right.addWidget(self.message_scroll, 1)   # the description takes all the room that is left
        for w in (self.waiting_label, self.notice_label):
            right.addWidget(w)
        right.addLayout(debug_row)
        right.addWidget(self.status)              # world and date, then the actions, cling to the bottom
        right.addWidget(self.actions)
        row = QHBoxLayout(self)
        row.addWidget(self.panel, 1)
        row.addLayout(right, 3)

        self.timer = QTimer(self)
        self.timer.setInterval(window.settings.limits.hourglass_ms)
        self.timer.timeout.connect(self._tick)
        self.panel.list.currentRowChanged.connect(self._selected)
        self.runner.progress.connect(self._on_progress)
        self.runner.finished.connect(self._on_finished)
        self.runner.failed.connect(self._on_failed)
        self.runner.asked.connect(self._on_asked)
        self.message_view.on_choice = self._block_chosen
        self.refresh()

    # ---- state ---------------------------------------------------------------
    def _items(self) -> list:
        return self.session.messages.items

    def _last(self):
        items = self._items()
        return items[-1] if items else None

    def _running(self) -> bool:
        last = self._last()
        return self._acting or (last is not None and last.state == "running")

    def _selected_message(self):
        row = self.panel.list.currentRow()
        items = self._items()
        return items[row] if 0 <= row < len(items) else None

    def _has_open_block_part(self) -> bool:
        """Whether the last message holds a block without a choice; the view builds its widget from it."""
        last = self._last()
        return last is not None and any(
            part.type == "block" and part.block is not None and part.chosen is None for part in last.parts)

    def _is_last_selected(self) -> bool:
        return self.panel.list.currentRow() == self.panel.list.count() - 1

    # ---- refreshing ------------------------------------------------------------
    def show_notice(self, text: str) -> None:
        self.notice_label.setText(text)
        self._render()

    def refresh(self) -> None:
        """Reload the rows, the status and the selected message from the session."""
        items = self._items()
        lst = self.panel.list
        old_count = lst.count()
        lst.blockSignals(True)
        for i, m in enumerate(items):
            if i < lst.count():
                lst.item(i).setText(self.panel.row_text(m))
            else:
                lst.addItem(self.panel.row_text(m))
        while lst.count() > len(items):
            lst.takeItem(lst.count() - 1)
        row = lst.currentRow()
        if len(items) > old_count or row < 0 or row >= len(items):
            row = len(items) - 1      # a message just sent becomes the selected one
        lst.setCurrentRow(row)
        lst.blockSignals(False)
        self.panel.set_hourglass(self.panel.hourglass_text(), self._last_row_text())
        self.status.show_status(self.session.status())
        self.actions.refresh()
        self._render()

    def _selected(self, row: int) -> None:
        self._render()
        QTimer.singleShot(0, lambda: self.message_scroll.verticalScrollBar().setValue(0))

    def _show_pending(self) -> None:
        """Scroll to the question or block the worker waits on, once it has its place in the layout."""
        def scroll() -> None:
            waiting = self.message_view.pending or self.message_view.open_block()
            if waiting is None:
                return
            self.message_scroll.widget().layout().activate()   # the new widget gets its place first
            self.message_scroll.ensureWidgetVisible(waiting)
        QTimer.singleShot(0, scroll)

    def _render(self) -> None:
        message = self._selected_message()
        is_last = self._is_last_selected()
        self.message_view.answerable = self._awaiting
        self.message_view.show_message(message, is_last)
        running = self._running()
        self.header_label.setVisible(is_last and running and self._kind() in HEADER_KINDS)
        self.waiting_label.setVisible(is_last and running and not self._awaiting)
        self.status.setVisible(is_last)
        self.actions.setVisible(is_last and not running)
        self.notice_label.setVisible(is_last and bool(self.notice_label.text()))
        self.debug_button.setVisible(message is not None and bool(message.parts))
        self._update_texts()
        self._update_timer(running)

    def _kind(self) -> str:
        """The kind of the action that is running (or of the last message, when it is still running)."""
        if self._acting:
            return self._action_kind
        last = self._last()
        return last.kind if last is not None else ""

    def _update_texts(self) -> None:
        self.header_label.setText(texts.header_text(self._span))
        self.waiting_label.setText(texts.waiting_text(self._event, self._kind()))

    def _update_timer(self, running: bool) -> None:
        if running and not self.timer.isActive():
            self._glyph_index = 0
            self.timer.start()
            self._tick()
        elif not running and self.timer.isActive():
            self.timer.stop()
            self.panel.set_hourglass("", self._last_row_text())

    def _last_row_text(self) -> str:
        last = self._last()
        return self.panel.row_text(last) if last is not None else ""

    def _tick(self) -> None:
        self.panel.set_hourglass(HOURGLASS[self._glyph_index % 2], self._last_row_text())
        self._glyph_index += 1

    # ---- actions ---------------------------------------------------------------
    def run_action(self, kind: str, fn, span: Span | None = None) -> None:
        """Start an action on the worker: the notice goes, the header waits for the span."""
        self.notice_label.setText("")
        self._acting = True
        self._action_kind = kind
        self._event = None
        self._span = span
        self.runner.start(fn)
        self._render()

    @property
    def question_widget(self) -> QuestionWidget | None:
        w = self.message_view.pending
        return w if isinstance(w, QuestionWidget) else None

    @property
    def block_widget(self) -> ChoiceBlockWidget | None:
        w = self.message_view.pending
        return w if isinstance(w, ChoiceBlockWidget) else self.message_view.open_block()

    def _on_asked(self, obj) -> None:
        self._awaiting = True
        if isinstance(obj, ChoiceBlock):
            self.message_view.pending = None
            self._render()
            if not self._has_open_block_part():   # the session has not put it in the message
                widget = ChoiceBlockWidget(obj)
                widget.chosen.connect(self._block_chosen)
                self.message_view.pending = widget
                self._render()
            self._show_pending()
        elif isinstance(obj, str):
            widget = QuestionWidget(obj)
            widget.answered.connect(self._answer)
            self.message_view.pending = widget
            self._render()
            self._show_pending()

    def _answer(self, value) -> None:
        self._awaiting = False
        self.message_view.pending = None
        self.runner.answer(value)
        self._render()

    def _block_chosen(self, choice) -> None:
        if self._awaiting:
            self._answer(choice)

    def _debug_clicked(self) -> None:
        message = self._selected_message()
        if message is None:
            return
        self.debug_dialog = DebugDialog(message, self)
        self.debug_dialog.show()

    # ---- worker events ---------------------------------------------------------
    def _on_progress(self, event: dict) -> None:
        kind = event.get("kind")
        if kind == "message":
            self.refresh()
            return
        if kind == "span":
            self._span = Span(event.get("years", 0), event.get("months", 0), event.get("days", 0))
        elif kind in WAITING_EVENTS:
            self._event = event
        self._update_texts()

    def _on_finished(self, result) -> None:
        if not self._acting:
            return
        self._acting = False
        self._awaiting = False
        self.message_view.pending = None
        if isinstance(result, UndoNotice):
            self.notice_label.setText(result.text)
        self.refresh()
        self.actions.finished(result)
        if isinstance(result, Rejected):
            self.actions.rejected(result)

    def _on_failed(self, reason: str) -> None:
        if not self._acting:
            return
        self._acting = False
        self._awaiting = False
        self.message_view.pending = None
        self.notice_label.setText(reason)
        self.refresh()
