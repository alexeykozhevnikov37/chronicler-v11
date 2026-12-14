import threading

import pytest
from PySide6.QtWidgets import QLabel, QMessageBox

from src.blocks import Choice, ChoiceBlock
from src.gitops import GitError
from src.messages import Part
from src.session import Status
from src.ui.actions_view import ChoiceBlockWidget


def test_panel_header_and_selection(qtbot, world_view, fake_session):
    v = world_view
    assert v.panel.header.text() == "Chronicle" and v.panel.list.count() == len(fake_session.messages.items)
    assert v.panel.list.currentRow() == v.panel.list.count() - 1


def test_status_only_on_last(qtbot, world_view, fake_session):
    fake_session.status_value = Status("Valdoria Year 3899 Month 11", ["Karth: famine"], True, False)
    world_view.refresh()
    assert world_view.status.status_label.text() == "Valdoria Year 3899 Month 11"
    assert [l.text() for l in world_view.status.ongoing_labels] == ["Karth: famine"]
    world_view.panel.list.setCurrentRow(0)
    assert not world_view.status.isVisible() and not world_view.actions.isVisible()


def test_ongoing_scrolls_over_limit_rows(qtbot, world_view, fake_session):
    rows = world_view.main_window.settings.limits.ongoing_shown
    area = world_view.status
    fake_session.status_value = Status("Y 1", [f"E{i}: x" for i in range(3)], True, False)
    world_view.refresh()
    small = area.ongoing_scroll.maximumHeight()
    fake_session.status_value = Status("Y 1", [f"E{i}: x" for i in range(rows + 4)], True, False)
    world_view.refresh()
    capped = area.ongoing_scroll.maximumHeight()
    assert small < capped <= rows * area.fontMetrics().lineSpacing() + 2 * area.ongoing_scroll.frameWidth()
    assert area._items_layout.sizeHint().height() > capped


def test_waiting_header_and_hourglass(qtbot, world_view, fake_session):
    fake_session.block = threading.Event()
    world_view.actions.run_observe(None)
    qtbot.waitUntil(lambda: world_view.header_label.text() == "Choosing time span duration")
    world_view.runner.progress.emit({"kind": "tool", "tool": "history_read", "paths": []})
    world_view.runner.progress.emit({"kind": "span", "years": 23, "months": 0, "days": 0})
    qtbot.waitUntil(lambda: world_view.header_label.text() == "Generating the chronicle for next 23 years")
    assert world_view.waiting_label.text() == "The Chronicler consults the histories..."
    world_view.panel.list.setCurrentRow(0)
    qtbot.waitUntil(lambda: world_view.panel.hourglass_text() in ("⏳", "⌛"))
    assert not world_view.waiting_label.isVisible()
    fake_session.block.set()
    qtbot.waitUntil(lambda: world_view.panel.hourglass_text() == "")


def test_older_message_has_no_actions(qtbot, world_view, fake_session):
    world_view.panel.list.setCurrentRow(0)
    assert world_view.actions.isHidden() and world_view.debug_button.isVisible()


def _rect_in(view, w):
    from PySide6.QtCore import QPoint, QRect
    return QRect(w.mapTo(view, QPoint(0, 0)), w.size())


def _long_message(fake_session, world_view):
    fake_session.messages.items[-1].parts.extend(Part("narrative", 3, f"Paragraph {i}.") for i in range(500))
    world_view.refresh()


def test_next_actions_stay_visible_with_a_long_message(qtbot, window, world_view, fake_session):
    window.resize(600, 400)
    _long_message(fake_session, world_view)
    qtbot.waitUntil(lambda: world_view.message_scroll.verticalScrollBar().maximum() > 0)
    assert world_view.actions.isVisible()
    view = world_view.rect()
    for w in (world_view.actions, world_view.debug_button, world_view.status):
        assert view.contains(_rect_in(world_view, w)), w


def test_the_page_does_not_scroll_as_a_whole(qtbot, world_view):
    from PySide6.QtWidgets import QScrollArea
    for w in (world_view.actions, world_view.status, world_view.debug_button):
        parent = w.parentWidget()
        while parent is not None and parent is not world_view:
            assert not isinstance(parent, QScrollArea), w
            parent = parent.parentWidget()


def test_debug_button_is_a_small_square_in_the_bottom_right(qtbot, window, world_view):
    window.resize(800, 600)
    qtbot.waitUntil(lambda: world_view.debug_button.isVisible())
    b = world_view.debug_button
    assert b.width() == b.height() <= 40 and b.toolTip() == "Debug"
    box, row = _rect_in(world_view, b), _rect_in(world_view, world_view.actions.observe_button)
    assert box.bottom() < row.top()
    assert world_view.rect().right() - box.right() < 40


def test_debug_button_hidden_without_a_response(qtbot, world_view, fake_session):
    fake_session.messages.items[-1].parts.clear()
    world_view.refresh()
    assert not world_view.debug_button.isVisible()


def test_pending_block_is_scrolled_into_view(qtbot, window, world_view, fake_session):
    window.resize(700, 600)
    _long_message(fake_session, world_view)
    world_view._on_asked(ChoiceBlock("Who rules?", ["A", "B", "C"], "b-01"))
    scroll = world_view.message_scroll
    qtbot.waitUntil(lambda: scroll.verticalScrollBar().value() > 0)
    pending = world_view.message_view.pending

    def in_view():
        top = pending.mapTo(scroll.viewport(), pending.rect().topLeft()).y()
        return top < scroll.viewport().height() and top + pending.height() > 0
    qtbot.waitUntil(in_view)


def test_explore_waiting_text_follows_the_work(qtbot, world_view, fake_session):
    release = threading.Event()
    world_view.run_action("explore", lambda: release.wait(10) or fake_session.messages.last())
    world_view.runner.progress.emit({"kind": "call", "call": "explore"})
    qtbot.waitUntil(lambda: world_view.waiting_label.text() == "The Chronicler ponders over your question...")
    world_view.runner.progress.emit({"kind": "tool", "tool": "history_find", "paths": []})
    qtbot.waitUntil(lambda: world_view.waiting_label.text() == "The Chronicler consults the histories...")
    release.set()
    qtbot.waitUntil(lambda: not world_view._acting)


INQUIRY = ChoiceBlock("Who rules?", ["A.", "B.", "C."], "b-01")


def _ask(qtbot, world_view, fake_session):
    fake_session.inquiry = INQUIRY
    world_view.actions.run_observe(None)
    qtbot.waitUntil(lambda: world_view.message_view.open_block() is not None)
    return world_view.message_view.open_block()


def _answer(qtbot, world_view, block):
    block.option_buttons[1].setChecked(True)
    block.proceed_button.click()
    qtbot.waitUntil(lambda: not world_view._acting)


def test_status_shows_ongoing_lines_from_the_session(world_view, fake_session):
    fake_session.status_value = Status("V Year 1", ["Karth: famine", "Ael: flood"], True, False)
    world_view.refresh()
    assert world_view.status.ongoing_title.text() == "Ongoing events:"
    assert [label.text() for label in world_view.status.ongoing_labels] == ["Karth: famine", "Ael: flood"]


def test_while_an_inquiry_block_waits_next_actions_are_hidden(qtbot, world_view, fake_session):
    block = _ask(qtbot, world_view, fake_session)
    assert not world_view.actions.isVisible()
    _answer(qtbot, world_view, block)
    assert ("choice", Choice(2, "A.")) in fake_session.calls
    assert world_view.actions.isVisible() and world_view.message_view.open_block() is None


def test_no_waiting_text_while_a_block_waits(qtbot, world_view, fake_session):
    fake_session.block = threading.Event()
    block = _ask(qtbot, world_view, fake_session)
    assert not world_view.waiting_label.isVisible()
    block.option_buttons[1].setChecked(True)
    block.proceed_button.click()
    assert world_view.waiting_label.isVisible() and world_view.message_view.open_block() is None
    world_view.runner.progress.emit({"kind": "phase", "phase": "answered"})
    qtbot.waitUntil(lambda: world_view.waiting_label.text() == "The Chronicler weighs your answer...")
    fake_session.block.set()
    qtbot.waitUntil(lambda: not world_view._acting)


def test_one_inquiry_block_when_an_older_message_is_selected(qtbot, world_view, fake_session):
    gate = threading.Event()

    def observe(span, ask):
        m = fake_session._add("observe", "Observe")
        m.state = "running"
        fake_session.progress({"kind": "message", "id": m.id})
        gate.wait(5)
        m.parts.append(Part("block", block=INQUIRY.to_dict()))
        fake_session.progress({"kind": "message", "id": m.id})
        ask(INQUIRY)
        m.state = "done"
        return m

    fake_session.observe = observe
    rows = world_view.panel.list
    world_view.actions.run_observe(None)
    qtbot.waitUntil(lambda: rows.count() == 4)
    rows.setCurrentRow(0)
    gate.set()
    qtbot.waitUntil(lambda: world_view._awaiting)
    rows.setCurrentRow(3)
    blocks = [w for w in world_view.message_view.widgets if isinstance(w, ChoiceBlockWidget)]
    try:
        assert len(blocks) == 1 and not blocks[0].is_read_only()
        _answer(qtbot, world_view, blocks[0])
    finally:   # a worker left waiting would make the window ask, modally, whether to close
        world_view.runner.stop(lambda: None)
        world_view.runner.join(5)
        qtbot.waitUntil(lambda: not world_view.runner.busy)


def test_no_waiting_text_while_a_question_waits(qtbot, world_view, actions, fake_session):
    fake_session.explore = lambda text, ask: (ask("Which?"), fake_session._add("explore", text))[1]
    actions.explore_button.click()
    actions.explore_edit.setPlainText("Tell me.")
    actions.explore_proceed.click()
    qtbot.waitUntil(lambda: world_view.question_widget is not None)
    assert not world_view.waiting_label.isVisible() and not actions.isVisible()
    world_view.question_widget.answer_edit.setPlainText("a")
    world_view.question_widget.send_button.click()
    qtbot.waitUntil(lambda: not world_view._acting)


@pytest.mark.parametrize("older_selected", [False, True])
def test_an_asked_question_appears_once_and_stays_answerable(qtbot, world_view, fake_session, older_selected):
    gate = threading.Event()
    replies = []

    def explore(text, ask):
        m = fake_session._add("explore", text)
        m.parts, m.state = [], "running"
        fake_session.progress({"kind": "message", "id": m.id})
        gate.wait(5)
        part = Part("question", None, "Which Karth?")
        m.parts.append(part)
        fake_session.progress({"kind": "message", "id": m.id})
        part.reply = ask(part.text)
        replies.append(part.reply)
        fake_session.progress({"kind": "message", "id": m.id})
        m.state = "done"
        return m

    def shown() -> list[str]:
        view = world_view.message_view
        return [label.text() for w in view.widgets for label in ([w] if isinstance(w, QLabel) else w.findChildren(QLabel))
                if label.text() == "Which Karth?"]

    fake_session.explore = explore
    rows = world_view.panel.list
    world_view.actions.explore_button.click()
    world_view.actions.explore_edit.setPlainText("Karth?")
    world_view.actions.explore_proceed.click()
    qtbot.waitUntil(lambda: rows.count() == 4)
    try:
        if older_selected:
            rows.setCurrentRow(0)
        gate.set()
        qtbot.waitUntil(lambda: world_view._awaiting)
        if older_selected:
            assert shown() == []
            rows.setCurrentRow(3)
        assert shown() == ["Which Karth?"]
        question = world_view.question_widget
        question.answer_edit.setPlainText("the city")
        rows.setCurrentRow(0)          # what was typed is still there after looking elsewhere
        rows.setCurrentRow(3)
        assert shown() == ["Which Karth?"] and question.answer_edit.toPlainText() == "the city"
        question.send_button.click()
        qtbot.waitUntil(lambda: not world_view._acting)
        assert replies == ["the city"] and shown() == ["Which Karth?"]
    finally:   # a worker left waiting would make the window ask, modally, whether to close
        gate.set()
        world_view.runner.stop(lambda: None)
        world_view.runner.join(5)
        qtbot.waitUntil(lambda: not world_view.runner.busy)


def test_undo_disabled_when_only_genesis_is_live(world_view, actions, fake_session):
    fake_session.status_value = Status("V Year 1", [], False, False)
    world_view.refresh()
    assert not actions.undo_button.isEnabled()
    assert actions.observe_button.isEnabled() and actions.intervene_button.isEnabled()
    assert actions.explore_button.isEnabled()


def test_an_error_part_of_a_done_message_is_shown_in_red(world_view, fake_session):
    fake_session.messages.items[-1].parts.append(Part("error", 3, "The push failed: no route."))
    world_view.refresh()
    shown = [w for w in world_view.message_view.widgets
             if getattr(w, "text", lambda: "")() == "The push failed: no route."]
    assert len(shown) == 1 and "red" in shown[0].styleSheet()


def test_a_failed_undo_shows_the_reason(qtbot, world_view, actions, fake_session, monkeypatch):
    def broken():
        raise GitError("fetch failed: no route")
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    fake_session.undo = broken
    actions.undo_button.click()
    qtbot.waitUntil(lambda: world_view.notice_label.text() == "fetch failed: no route")
    assert world_view.notice_label.isVisible() and actions.isVisible()
