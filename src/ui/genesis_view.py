"""The New world screen (§13.2): premise, questions, world sheet, confirmation."""
import logging
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from src.calendar import is_standard
from src.genesis import Premise, Question, Sheet
from src.ui import texts
from src.ui.menu import menu_button, top_row
from src.ui.texts import ERROR_STYLE
from src.worlds import world_id

logger = logging.getLogger("chronicler.ui")

QWIDGETSIZE_MAX = (1 << 24) - 1   # Qt's "no maximum width"; setFixedWidth sets it, this takes it back

NAME_TIP = "World name cannot be changed"
WAITING_EVENTS = ("call", "tool", "phase")   # the progress events the waiting text follows
CHANGES = "Things to change"
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".gif": "image/gif", ".webp": "image/webp"}
MAP_FILTER = "Pictures (*.png *.jpg *.jpeg *.gif *.webp)"
SHEET_ROWS = (("name", "Name"), ("known_world", "Known world"), ("magic", "Magic level"),
              ("magic_notes", "Magic notes"), ("prolog", "Prolog"), ("world_notes", "World notes"),
              ("imagined", "Imagined details"), ("calendar", "Calendar"))


def calendar_text(cal: dict) -> str:
    months = cal["months"]
    if is_standard(cal):
        lines = ["Standard"]
    else:
        names = ", ".join(m["name"] for m in months)
        days = {m["days"] for m in months}
        if len(days) == 1:
            lines = [f"{len(months)} months of {days.pop()} days: {names}"]
        else:
            lines = [f"{m['name']}: {m['days']} days" for m in months]
        lines += [f"{s['name']}: {', '.join(s['months'])}" for s in cal.get("seasons") or []]
    lines.append(f"Start date: {cal['start_date']}")
    return "\n".join(lines)


def _label() -> QLabel:
    label = QLabel("")
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return label


class GenesisView(QWidget):
    def __init__(self, window):
        super().__init__()
        self.main_window = window
        self._flow = None
        self._image: tuple[str, bytes] | None = None
        self._premise: Premise | None = None          # the premise the flow holds now
        self._pending_premise: Premise | None = None  # sent with Deny; taken over when the flow accepts it
        self._deny_image: tuple[str, bytes] | None = None
        self._changes_open = False
        self._waiting = False
        self._built: str | None = None
        self._warning = ""   # of the built world: its push failed
        self._origin = "premise"
        self._pages: dict[str, QWidget] = {}
        self.pages = QStackedWidget()
        self.error_label = QLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet(ERROR_STYLE)
        self.back_button = QPushButton("Back")
        self.menu_button = menu_button(window)
        layout = QVBoxLayout(self)
        layout.addLayout(top_row(self.menu_button))
        layout.addWidget(self.pages)
        layout.addWidget(self.error_label)
        layout.addWidget(self.back_button)
        self._build_premise()
        self._build_thinking()
        self._build_question()
        self._build_sheet()
        self.back_button.clicked.connect(window.show_start)
        runner = window.runner
        runner.progress.connect(self._on_progress)
        runner.finished.connect(self._on_finished)
        runner.failed.connect(self._on_failed)
        self._show("premise")

    # ---- pages -------------------------------------------------------------
    def _add(self, name: str, page: QWidget) -> None:
        self._pages[name] = page
        self.pages.addWidget(page)

    def _show(self, name: str) -> None:
        self.error_label.setText("")
        self._name = name
        self.pages.setCurrentWidget(self._pages[name])
        self.back_button.setVisible(name != "thinking")
        if name == "premise":
            self.back_button.setFixedWidth(self.main_window.settings.limits.button_width)
            self._premise_row.insertWidget(1, self.back_button)
        else:
            self.back_button.setMinimumWidth(0)
            self.back_button.setMaximumWidth(QWIDGETSIZE_MAX)   # full width again under the other pages
            self.layout().addWidget(self.back_button)

    def current(self) -> str:
        return self._name

    def _build_premise(self) -> None:
        page = QWidget()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("World name")
        self.name_edit.setToolTip(NAME_TIP)
        self.description_edit = QPlainTextEdit()
        self.description_edit.setPlaceholderText("Describe the world")
        self.map_button = QPushButton("Attach the map")
        self.map_preview = QLabel("")
        self.send_button = QPushButton("Submit")
        self.send_button.setFixedWidth(self.main_window.settings.limits.button_width)
        self.send_button.setEnabled(False)
        col = QVBoxLayout(page)
        for w in (self.name_edit, self.description_edit, self.map_button, self.map_preview):
            col.addWidget(w)
        self._premise_row = QHBoxLayout()   # Submit and Back side by side; Back moves here on this page
        self._premise_row.addWidget(self.send_button)
        self._premise_row.addStretch()
        col.addLayout(self._premise_row)
        self.name_edit.textChanged.connect(self._premise_changed)
        self.description_edit.textChanged.connect(self._premise_changed)
        self.map_button.clicked.connect(self._pick_map)
        self.send_button.clicked.connect(self._send_premise)
        self._add("premise", page)

    def _build_thinking(self) -> None:
        page = QWidget()
        self.thinking_label = QLabel(texts.waiting_text(None, "genesis"))
        self.thinking_label.setWordWrap(True)
        QVBoxLayout(page).addWidget(self.thinking_label)
        self._add("thinking", page)

    def _build_question(self) -> None:
        page = QWidget()
        self.question_label = _label()
        self.answer_edit = QPlainTextEdit()
        self.answer_send = QPushButton("Send")
        self.answer_send.setEnabled(False)
        self.question_scroll = QScrollArea()
        self.question_scroll.setWidgetResizable(True)
        self.question_scroll.setWidget(self.question_label)
        col = QVBoxLayout(page)
        col.addWidget(self.question_scroll, 1)
        for w in (self.answer_edit, self.answer_send):
            col.addWidget(w)
        self.answer_edit.textChanged.connect(
            lambda: self.answer_send.setEnabled(bool(self.answer_edit.toPlainText().strip())))
        self.answer_send.clicked.connect(self._send_answer)
        self._add("question", page)

    def _build_sheet(self) -> None:
        page = QWidget()
        col = QVBoxLayout(page)
        form_box = QWidget()
        form = QFormLayout(form_box)
        self.sheet_fields: dict[str, QLabel] = {}
        for key, title in SHEET_ROWS:
            self.sheet_fields[key] = _label()
            form.addRow(title, self.sheet_fields[key])
        self.sheet_scroll = QScrollArea()
        self.sheet_scroll.setWidgetResizable(True)
        self.sheet_scroll.setWidget(form_box)
        col.addWidget(self.sheet_scroll, 1)
        self.changes_label = QLabel(CHANGES)
        self.changes_edit = QPlainTextEdit()
        self.changes_send = QPushButton("Send")
        self.changes_send.setEnabled(False)
        self.deny_description_edit = QPlainTextEdit()
        self.deny_description_edit.setPlaceholderText("Description")
        self.deny_map_button = QPushButton("Map")
        self.deny_map_preview = QLabel("")
        self._changes_widgets = (self.changes_label, self.changes_edit, self.deny_description_edit,
                                 self.deny_map_button, self.deny_map_preview, self.changes_send)
        for w in self._changes_widgets:   # under the sheet
            col.addWidget(w)
        self.confirm_button = QPushButton("Confirm")
        self.deny_button = QPushButton("Deny")
        self.decision_row = QWidget()
        row = QHBoxLayout(self.decision_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.confirm_button)
        row.addWidget(self.deny_button)
        col.addWidget(self.decision_row)
        self._set_changes_visible(False)
        self.changes_edit.textChanged.connect(self._changes_edited)
        self.deny_description_edit.textChanged.connect(self._changes_edited)
        self.deny_map_button.clicked.connect(self._pick_deny_map)
        self.deny_button.clicked.connect(self._open_changes)
        self.changes_send.clicked.connect(self._send_changes)
        self.confirm_button.clicked.connect(self._confirm)
        self._add("sheet", page)

    def _set_changes_visible(self, visible: bool) -> None:
        """Deny shows the changes block and takes Confirm and Deny away; a new sheet brings them back."""
        self._changes_open = visible
        for w in self._changes_widgets:
            w.setVisible(visible)
        self.decision_row.setVisible(not visible)
        if visible:
            self.deny_map_preview.setVisible(self.deny_map_preview.pixmap() is not None
                                             and not self.deny_map_preview.pixmap().isNull())

    def _open_changes(self) -> None:
        """Deny: the changes block opens prefilled with the premise the flow holds now."""
        p = self._premise
        if p is not None:
            self.deny_description_edit.blockSignals(True)
            self.deny_description_edit.setPlainText(p.description)
            self.deny_description_edit.blockSignals(False)
            self._deny_image = p.image
            self.deny_map_preview.clear()
        self._set_changes_visible(True)
        self._changes_edited()

    def _denied_premise(self) -> Premise:
        p = self._premise
        return Premise(p.name, self.deny_description_edit.toPlainText().strip(), self._deny_image)

    def _premise_differs(self) -> bool:
        p = self._premise
        if p is None or not self._changes_open:
            return False
        d = self._denied_premise()
        return (d.description, d.image) != (p.description, p.image)

    def _changes_edited(self) -> None:
        self.changes_send.setEnabled(bool(self.changes_edit.toPlainText().strip())
                                     or (bool(self.deny_description_edit.toPlainText().strip())
                                         and self._premise_differs()))

    def _pick_deny_map(self) -> None:
        picked = self._read_map()
        if picked is None:
            return
        self._deny_image, pixmap = picked
        side = self.main_window.settings.limits.map_preview_px
        self.deny_map_preview.setPixmap(pixmap.scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.deny_map_preview.setVisible(True)
        self._changes_edited()

    def _fill_sheet(self, data: dict) -> None:
        values = dict(data, name=self._premise.name,      # the sheet holds no name: it is the premise's
                      known_world="yes" if data["known_world"] else "no",
                      world_notes="\n".join(data["world_notes"]),
                      imagined="\n".join(data.get("imagined") or []) or "(none)",
                      calendar=calendar_text(data["calendar"]))
        for key, label in self.sheet_fields.items():
            label.setText(str(values[key]))
        self.changes_edit.clear()
        self._set_changes_visible(False)

    # ---- premise -----------------------------------------------------------
    def _premise_changed(self) -> None:
        self.send_button.setEnabled(bool(self.name_edit.text().strip())
                                    and bool(self.description_edit.toPlainText().strip()))

    def _read_map(self):
        """Ask for a picture: ((media type, bytes), pixmap), or None when cancelled or not a picture."""
        path, _ = QFileDialog.getOpenFileName(self, "Map", "", MAP_FILTER)
        if not path:
            return None
        media = IMAGE_TYPES.get(Path(path).suffix.lower())
        pixmap = QPixmap(path)
        if media is None or pixmap.isNull():
            self.error_label.setText("The map must be a PNG, JPEG, GIF or WebP picture.")
            return None
        self.error_label.setText("")
        return (media, Path(path).read_bytes()), pixmap

    def _pick_map(self) -> None:
        picked = self._read_map()
        if picked is None:
            return
        self._image, pixmap = picked
        side = self.main_window.settings.limits.map_preview_px
        self.map_preview.setPixmap(pixmap.scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    # ---- calls on the worker -----------------------------------------------
    def _run(self, fn, origin: str, event: dict | None = None) -> None:
        """Start a call of the flow on the worker; `event` says what runs before the first progress."""
        self._origin = origin
        self._waiting = True
        self.thinking_label.setText(texts.waiting_text(event, "genesis"))
        self._show("thinking")
        self.main_window.runner.start(fn)

    def _send_premise(self) -> None:
        w = self.main_window
        premise = Premise(self.name_edit.text(), self.description_edit.toPlainText(), self._image)
        self._pending_premise = Premise(premise.name.strip(), premise.description.strip(), premise.image)
        try:
            w.select_log(world_id(premise.name))
        except ValueError:   # a name without letters is rejected by the flow
            pass
        if self._flow is None:
            self._flow = w.genesis_factory(w.settings, w.client_factory(), w.runner.emit_progress,
                                           w.genesis_stop)
        flow = self._flow
        self._run(lambda: flow.start(premise), "premise")

    def _send_answer(self) -> None:
        flow, text = self._flow, self.answer_edit.toPlainText()
        self._run(lambda: flow.answer(text), "question")

    def _send_changes(self) -> None:
        flow, text = self._flow, self.changes_edit.toPlainText()
        premise = self._denied_premise()
        self._pending_premise = premise
        self._run(lambda: flow.deny(text, premise), "sheet")

    def _confirm(self) -> None:
        if self._built is not None:   # the world exists: only opening it failed
            self._open_world(self._built)
            return
        flow = self._flow
        self._run(flow.confirm, "sheet", {"kind": "call", "call": "genesis-world"})

    # ---- results (GUI thread, from the runner's signals) ---------------------
    def _on_progress(self, event: dict) -> None:
        if self._waiting and event.get("kind") in WAITING_EVENTS:
            self.thinking_label.setText(texts.waiting_text(event, "genesis"))

    def _on_finished(self, result) -> None:
        if not self._waiting:
            return
        self._waiting = False
        if isinstance(result, (Question, Sheet)) and self._pending_premise is not None:
            self._premise = self._pending_premise      # the flow took the premise over
            self._pending_premise = None
        if isinstance(result, Question):
            self.question_label.setText(result.text)
            self.answer_edit.clear()
            self._show("question")
        elif isinstance(result, Sheet):
            self._fill_sheet(result.data)
            self._show("sheet")
        else:
            logger.info("A new world created: '%s'", result)
            self._warning = self._flow.warning
            if self._warning:
                logger.warning(self._warning)
            self._open_world(result)

    def _open_world(self, wid: str) -> None:
        w = self.main_window
        self._built = wid
        try:
            session = w.session_factory(w.settings, wid, w.client_factory(), w.runner.emit_progress)
        except Exception as e:  # the world is built; show why it did not open
            logger.exception("the new world '%s' was not opened", wid)
            self._fail(f"{self._warning}\n{e}" if self._warning else str(e), "sheet")
            return
        w.open_world(session)
        if self._warning:
            w.world_view.show_notice(self._warning)

    def _on_failed(self, message: str) -> None:
        if not self._waiting:
            return
        self._waiting = False
        self._pending_premise = None
        self._fail(message, self._origin)

    def _fail(self, message: str, page: str) -> None:
        self._show(page)
        self.error_label.setText(message)
        if page == "sheet":
            self._set_changes_visible(bool(self.changes_edit.toPlainText().strip()) or self._premise_differs())
            self._changes_edited()
