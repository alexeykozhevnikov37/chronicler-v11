"""The Next actions block, the span input, the question and the choice block widgets (v10 §17.3, §17.5)."""
from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (QApplication, QButtonGroup, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QSizePolicy,
                               QPushButton, QRadioButton, QStackedWidget, QStyle, QVBoxLayout, QWidget)

from chronicler.blocks import Choice, ChoiceBlock, choice_error
from chronicler.calendar import Span
from chronicler.config import Limits
from chronicler.session import Rejected
from chronicler.ui.texts import ERROR_STYLE

UNDO_QUESTION = "This action will erase the previous step progress. Are you sure?"
DECIDE_TEXT = "Let the Chronicler decide"
PROCEED_TEXT = "Proceed"
USER_FOCUS = (Qt.MouseFocusReason, Qt.TabFocusReason, Qt.BacktabFocusReason)
MENU, SPAN, INTERVENE, EXPLORE = range(4)


def _error_label() -> QLabel:
    label = QLabel("")
    label.setWordWrap(True)
    label.setStyleSheet(ERROR_STYLE)
    label.setVisible(False)
    return label


def _set_error(label: QLabel, text: str) -> None:
    label.setText(text)
    label.setVisible(bool(text))


class _Revealer(QObject):
    """Calls `on_focus` when the edit is clicked or focused, and lets a typed digit replace a lone "0"."""

    def __init__(self, edit: QLineEdit, on_focus):
        super().__init__(edit)
        self.on_focus = on_focus
        edit.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:
        kind = event.type()
        if kind == QEvent.MouseButtonPress:
            self.on_focus()
        elif kind == QEvent.FocusIn and event.reason() in USER_FOCUS:
            self.on_focus()   # not the focus a page change hands over
        elif kind == QEvent.KeyPress and obj.text() == "0" and event.text().isdigit():
            obj.clear()   # a typed digit replaces a lone "0"
        return False


class SpanInput(QWidget):
    """Years, then months, then days. A click puts a zero in a field; the zero goes again when the user
    leaves the fields without typing."""
    changed = Signal()

    def __init__(self, limits: Limits | None = None):
        super().__init__()
        self._limits = limits or Limits()
        self._placeholders: set[QLineEdit] = set()   # fields that hold a zero the user did not type
        self.title_label = QLabel("Choose time span")
        self.years_edit = self._edit("years")
        self.months_edit = self._edit("months")
        self.days_edit = self._edit("days")
        self.months_edit.setVisible(False)
        self.days_edit.setVisible(False)
        _Revealer(self.years_edit, self._years_clicked)
        _Revealer(self.months_edit, self._months_clicked)
        row = QHBoxLayout()
        for e in (self.years_edit, self.months_edit, self.days_edit):
            row.addWidget(e)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.title_label)
        layout.addLayout(row)
        app = QApplication.instance()
        app.focusChanged.connect(self._focus_changed)
        app.installEventFilter(self)

    def _edit(self, placeholder: str) -> QLineEdit:
        edit = QLineEdit()
        edit.setPlaceholderText(placeholder)
        edit.setValidator(QIntValidator(0, self._limits.span_edit_max))
        edit.textChanged.connect(lambda _: self.changed.emit())
        edit.textEdited.connect(lambda _: self._placeholders.discard(edit))
        return edit

    def _put_zero(self, edit: QLineEdit) -> None:
        if not edit.text():
            edit.setText("0")
            self._placeholders.add(edit)

    def _years_clicked(self) -> None:
        self._put_zero(self.years_edit)
        self.months_edit.setVisible(True)
        self.changed.emit()

    def _months_clicked(self) -> None:
        self._put_zero(self.months_edit)
        self.days_edit.setVisible(True)

    def _inside(self, widget) -> bool:
        return widget is self or (widget is not None and self.isAncestorOf(widget))

    def _focus_changed(self, old, new) -> None:
        if new is not None and not self._inside(new):
            self._release()

    def eventFilter(self, obj, event) -> bool:
        press = event.type() == QEvent.MouseButtonPress
        if press and self._placeholders and isinstance(obj, QWidget) and not self._inside(obj):
            self._release()   # a click anywhere else, also on something that takes no focus
        return False

    def _release(self) -> None:
        """The user left the fields: take back the zeros that were not typed."""
        removed = bool(self._placeholders)
        for edit in self._placeholders:
            edit.clear()
        self._placeholders.clear()
        collapse = (not any(e.text() for e in (self.years_edit, self.months_edit, self.days_edit))
                    and (self.months_edit.isVisibleTo(self) or self.days_edit.isVisibleTo(self)))
        if collapse:
            self.months_edit.setVisible(False)
            self.days_edit.setVisible(False)
        if removed or collapse:
            self.changed.emit()

    def span(self) -> Span | None:
        edits = (self.years_edit, self.months_edit, self.days_edit)
        if not any(e.text() for e in edits):
            return None
        return Span(*(int(e.text() or 0) for e in edits))

    def proceed_text(self) -> str:
        return DECIDE_TEXT if self.span() is None else PROCEED_TEXT

    def reset(self) -> None:
        self._placeholders.clear()
        for e in (self.years_edit, self.months_edit, self.days_edit):
            e.clear()
        self.months_edit.setVisible(False)
        self.days_edit.setVisible(False)
        self.changed.emit()


class QuestionWidget(QWidget):
    """A clarifying question and the field for the answer."""
    answered = Signal(str)

    def __init__(self, question: str):
        super().__init__()
        self.question_label = QLabel(question)
        self.question_label.setWordWrap(True)
        self.answer_edit = QPlainTextEdit()
        self.send_button = QPushButton("Send")
        self.send_button.setEnabled(False)
        layout = QVBoxLayout(self)
        for w in (self.question_label, self.answer_edit, self.send_button):
            layout.addWidget(w)
        self.answer_edit.textChanged.connect(
            lambda: self.send_button.setEnabled(bool(self.answer_edit.toPlainText().strip())))
        self.send_button.clicked.connect(self._send)

    def _send(self) -> None:
        text = self.answer_edit.toPlainText()
        if text.strip():
            self.answer_edit.setReadOnly(True)
            self.send_button.setEnabled(False)
            self.answered.emit(text)


class _WrappingRadio(QRadioButton):
    """A radio button whose text folds into lines; QRadioButton itself never wraps."""

    def __init__(self, text: str):
        super().__init__("")
        self._text = text
        self._label = QLabel(text, self)
        self._label.setWordWrap(True)
        self._label.setAttribute(Qt.WA_TransparentForMouseEvents)
        layout = QHBoxLayout(self)
        indicator = self.style().pixelMetric(QStyle.PM_ExclusiveIndicatorWidth, None, self)
        layout.setContentsMargins(indicator + 8, 0, 0, 0)
        layout.addWidget(self._label)

    def text(self) -> str:
        return self._text

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        margins = self.layout().contentsMargins()
        return max(self._label.heightForWidth(max(width - margins.left(), 1)), super().sizeHint().height())

    def sizeHint(self):
        size = super().sizeHint()
        size.setHeight(self.heightForWidth(self.width() or 300))
        return size

    def minimumSizeHint(self):
        return super().minimumSizeHint().boundedTo(self.sizeHint())


class ChoiceBlockWidget(QWidget):
    """The brief, an error and four options: option 1 is the user's own text."""
    chosen = Signal(object)

    def __init__(self, block: ChoiceBlock | dict):
        super().__init__()
        d = block.to_dict() if isinstance(block, ChoiceBlock) else block
        self.block = d
        self.brief_label = QLabel(d.get("brief", ""))
        self.brief_label.setWordWrap(True)
        self.error_label = _error_label()
        _set_error(self.error_label, d.get("error", ""))
        self.own_edit = QLineEdit()
        self.own_edit.setPlaceholderText("Your own text")
        self.options: list[str] = list(d.get("options", []))
        self.option_buttons = [QRadioButton("")] + [_WrappingRadio(t) for t in self.options]
        self.group = QButtonGroup(self)
        layout = QVBoxLayout(self)
        layout.addWidget(self.brief_label)
        layout.addWidget(self.error_label)
        for i, b in enumerate(self.option_buttons):
            self.group.addButton(b, i + 1)
            if i == 0:
                row = QHBoxLayout()
                row.addWidget(b)
                row.addWidget(self.own_edit)
                layout.addLayout(row)
            else:
                layout.addWidget(b)
        self.proceed_button = QPushButton(PROCEED_TEXT)
        layout.addWidget(self.proceed_button)
        self.own_edit.textChanged.connect(lambda _: self.option_buttons[0].setChecked(True))
        self.proceed_button.clicked.connect(self._proceed)

    def _proceed(self) -> None:
        number = self.group.checkedId()
        if number < 1:
            return
        choice = Choice(number, self.own_edit.text() if number == 1 else self.options[number - 2])
        if error := choice_error(choice):
            _set_error(self.error_label, error)
            return
        _set_error(self.error_label, "")
        self.chosen.emit(choice)

    def is_read_only(self) -> bool:
        return not self.proceed_button.isEnabled()

    def read_only(self, chosen: dict | None) -> None:
        if chosen is not None:
            number = chosen.get("option")
            if isinstance(number, int) and 1 <= number <= len(self.option_buttons):
                self.option_buttons[number - 1].setChecked(True)
                if number == 1:
                    self.own_edit.setText(chosen.get("text", ""))
        for w in (*self.option_buttons, self.own_edit, self.proceed_button):
            w.setEnabled(False)


class NextActions(QWidget):
    def __init__(self, world_view, session):
        super().__init__()
        self.world_view = world_view
        self.session = session
        self._after_span = "observe"

        self.title_label = QLabel("Next actions")
        self.title_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.observe_button = QPushButton("Observe")
        self.intervene_button = QPushButton("Intervene")
        self.explore_button = QPushButton("Explore")
        self.undo_button = QPushButton("Undo")
        menu = QWidget()
        ml = QVBoxLayout(menu)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(2)
        ml.addWidget(self.title_label)
        ml.addWidget(self._buttons(self.observe_button, self.intervene_button, self.explore_button,
                                   self.undo_button))

        self.span_input = SpanInput(world_view.main_window.settings.limits)
        self.span_error = _error_label()
        self.proceed_button = QPushButton(DECIDE_TEXT)
        self.back_button = QPushButton("Back")
        span_page = self._page(self.span_input, self.span_error, self._buttons(self.proceed_button, self.back_button))

        self.intervene_label = QLabel("Describe the intervention")
        self.intervene_edit = QPlainTextEdit()
        self.intervene_error = _error_label()
        self.intervene_proceed = QPushButton(PROCEED_TEXT)
        self.intervene_back = QPushButton("Back")
        intervene_page = self._page(self.intervene_label, self.intervene_edit, self.intervene_error,
                                    self._buttons(self.intervene_proceed, self.intervene_back))

        self.explore_edit = QPlainTextEdit()
        self.explore_proceed = QPushButton(PROCEED_TEXT)
        self.explore_back = QPushButton("Back")
        explore_page = self._page(QLabel("Ask about the world"), self.explore_edit,
                                  self._buttons(self.explore_proceed, self.explore_back))

        self.stack = QStackedWidget()
        for page in (menu, span_page, intervene_page, explore_page):
            self.stack.addWidget(page)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.stack)
        self.stack.currentChanged.connect(self._fit_stack)
        self._fit_stack()

        self.observe_button.clicked.connect(lambda: self._open_span("observe"))
        self.intervene_button.clicked.connect(self._open_intervene)
        self.explore_button.clicked.connect(self._open_explore)
        self.undo_button.clicked.connect(self._undo)
        self.span_input.changed.connect(lambda: self.proceed_button.setText(self.span_input.proceed_text()))
        self.span_input.changed.connect(lambda: _set_error(self.span_error, ""))
        self.proceed_button.clicked.connect(self._span_proceed)
        self.back_button.clicked.connect(self._span_back)
        self.intervene_edit.textChanged.connect(self._intervene_changed)
        self.intervene_proceed.clicked.connect(lambda: self._open_span("intervene"))
        self.intervene_back.clicked.connect(self.show_menu)
        self.explore_edit.textChanged.connect(
            lambda: self.explore_proceed.setEnabled(bool(self.explore_edit.toPlainText().strip())))
        self.explore_proceed.clicked.connect(self._explore)
        self.explore_back.clicked.connect(self.show_menu)
        self._intervene_changed()
        self.explore_proceed.setEnabled(False)
        self.refresh()

    @staticmethod
    def _buttons(*buttons: QPushButton) -> QWidget:
        w = QWidget()
        row = QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        for b in buttons:
            row.addWidget(b)
        return w

    @staticmethod
    def _page(*widgets: QWidget) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 0, 0)
        for w in widgets:
            col.addWidget(w)
        return page

    def _fit_stack(self) -> None:
        """The block is as high as the page shown, not as the tallest page."""
        current = self.stack.currentWidget()
        for i in range(self.stack.count()):
            page = self.stack.widget(i)
            page.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred if page is current else QSizePolicy.Ignored)
        self.stack.adjustSize()

    # ---- pages -----------------------------------------------------------------
    def show_menu(self) -> None:
        self.span_input.reset()
        self.stack.setCurrentIndex(MENU)

    def _open_span(self, then: str) -> None:
        self._after_span = then
        _set_error(self.span_error, "")
        self.stack.setCurrentIndex(SPAN)

    def _span_back(self) -> None:
        self.span_input.reset()
        if self._after_span == "intervene":
            self.stack.setCurrentIndex(INTERVENE)
        else:
            self.show_menu()

    def _open_intervene(self) -> None:
        _set_error(self.intervene_error, "")
        self.stack.setCurrentIndex(INTERVENE)

    def _open_explore(self) -> None:
        self.stack.setCurrentIndex(EXPLORE)

    def _intervene_changed(self) -> None:
        self.intervene_proceed.setEnabled(bool(self.intervene_edit.toPlainText().strip()))

    # ---- actions ---------------------------------------------------------------
    def _span_proceed(self) -> None:
        span = self.span_input.span()
        if span is not None and (error := self.session.check_span(span)):
            _set_error(self.span_error, error)
            return
        if self._after_span == "intervene":
            self.run_intervene(self.intervene_edit.toPlainText(), span)
        else:
            self.run_observe(span)

    def run_observe(self, span: Span | None) -> None:
        self._reset()
        self.world_view.run_action("observe", lambda: self.session.observe(span), span)

    def run_intervene(self, text: str, span: Span | None) -> None:
        ask = self.world_view.runner.ask
        self._reset(clear_intervene=False)   # a Rejected result needs the text; success clears it
        self.world_view.run_action("intervene", lambda: self.session.intervene(text, span, ask), span)

    def _explore(self) -> None:
        text = self.explore_edit.toPlainText()
        ask = self.world_view.runner.ask
        self._reset()
        self.world_view.run_action("explore", lambda: self.session.explore(text, ask))

    def _undo(self) -> None:
        answer = QMessageBox.question(self, "Undo", UNDO_QUESTION)
        self.show_menu()
        if answer == QMessageBox.Yes:
            self.world_view.run_action("undo", self.session.undo)

    def _reset(self, clear_intervene: bool = True) -> None:
        self.span_input.reset()
        self.explore_edit.clear()
        if clear_intervene:
            self.intervene_edit.clear()
        self.show_menu()

    def finished(self, result) -> None:
        if not isinstance(result, Rejected):
            self.intervene_edit.clear()

    def rejected(self, result: Rejected) -> None:
        """The intervention was not accepted: back to the description, with the reason."""
        self.intervene_edit.setPlainText(result.text)
        _set_error(self.intervene_error, result.error)
        self.stack.setCurrentIndex(INTERVENE)

    def refresh(self) -> None:
        status = self.session.status()
        for b in (self.observe_button, self.intervene_button):
            b.setEnabled(not status.paused)
        self.explore_button.setEnabled(True)
        self.undo_button.setEnabled(status.can_undo)
