import threading

from chronicler.session import Status


def test_panel_header_and_selection(qtbot, world_view, fake_session):
    v = world_view
    assert v.panel.header.text() == "Chronicle" and v.panel.list.count() == len(fake_session.messages.items)
    assert v.panel.list.currentRow() == v.panel.list.count() - 1


def test_status_only_on_last(qtbot, world_view, fake_session):
    fake_session.status_value = Status("Valdoria Year 3899 Month 11", ["Karth: famine"], False, True, False)
    world_view.refresh()
    assert world_view.status.status_label.text() == "Valdoria Year 3899 Month 11"
    assert [l.text() for l in world_view.status.ongoing_labels] == ["Karth: famine"]
    world_view.panel.list.setCurrentRow(0)
    assert not world_view.status.isVisible() and not world_view.actions.isVisible()


def test_ongoing_scrolls_over_limit_rows(qtbot, world_view, fake_session):
    rows = world_view.main_window.settings.limits.ongoing_rows
    area = world_view.status
    fake_session.status_value = Status("Y 1", [f"E{i}: x" for i in range(3)], False, True, False)
    world_view.refresh()
    small = area.ongoing_scroll.maximumHeight()
    fake_session.status_value = Status("Y 1", [f"E{i}: x" for i in range(rows + 4)], False, True, False)
    world_view.refresh()
    capped = area.ongoing_scroll.maximumHeight()
    assert small < capped <= rows * area.fontMetrics().lineSpacing() + 2 * area.ongoing_scroll.frameWidth()
    assert area._items_layout.sizeHint().height() > capped


def test_waiting_header_and_hourglass(qtbot, world_view, fake_session):
    fake_session.block = threading.Event()
    world_view.actions.run_observe(None)
    qtbot.waitUntil(lambda: world_view.header_label.text() == "Choosing time span duration")
    world_view.runner.progress.emit({"kind": "span", "years": 23, "months": 0, "days": 0})
    world_view.runner.progress.emit({"kind": "agent", "role": "factions", "mode": "tick"})
    qtbot.waitUntil(lambda: world_view.waiting_label.text() == "The Chronicler thinks about politics...")
    assert world_view.header_label.text() == "Generating the chronicle for next 23 years"
    world_view.panel.list.setCurrentRow(0)
    qtbot.waitUntil(lambda: world_view.panel.hourglass_text() in ("⏳", "⌛"))
    assert not world_view.waiting_label.isVisible()
    fake_session.block.set()
    qtbot.waitUntil(lambda: world_view.panel.hourglass_text() == "")


def test_older_message_has_no_actions(qtbot, world_view, fake_session):
    world_view.panel.list.setCurrentRow(0)
    assert world_view.actions.isHidden() and world_view.debug_button.isVisible()


def test_paused_block_stays_answerable_after_explore(qtbot, world_view, fake_session):
    from chronicler.messages import Part
    older = fake_session.messages.items[-1]
    older.state = "paused"
    older.parts.append(Part("block", 3, block={"kind": "inquiry", "brief": "Who rules?", "options": ["A", "B", "C"]}))
    fake_session._add("explore", "More?")
    world_view.refresh()
    world_view.panel.list.setCurrentRow(len(fake_session.messages.items) - 2)
    block = world_view.message_view.open_block()
    assert block is not None
    block.option_buttons[1].setChecked(True)
    block.proceed_button.click()
    qtbot.waitUntil(lambda: any(c[0] == "answer_inquiry" for c in fake_session.calls))


def _rect_in(view, w):
    from PySide6.QtCore import QPoint, QRect
    return QRect(w.mapTo(view, QPoint(0, 0)), w.size())


def _long_message(fake_session, world_view):
    from chronicler.messages import Part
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
    from chronicler.blocks import ChoiceBlock
    window.resize(700, 600)
    _long_message(fake_session, world_view)
    world_view._on_asked(ChoiceBlock("inquiry", "Who rules?", ["A", "B", "C"]))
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
    world_view.runner.progress.emit({"kind": "chronicler", "call": "explore_answer"})
    qtbot.waitUntil(lambda: world_view.waiting_label.text() == "The Chronicler ponders over your question...")
    world_view.runner.progress.emit({"kind": "agent", "role": "economy", "mode": "explore"})
    qtbot.waitUntil(lambda: world_view.waiting_label.text() == "The Chronicler thinks about economy...")
    release.set()
    qtbot.waitUntil(lambda: not world_view._acting)
