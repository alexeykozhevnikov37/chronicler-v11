from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from chronicler.blocks import Choice, ChoiceBlock
from chronicler.calendar import Span
from chronicler.session import Rejected, Status
from chronicler.ui.actions_view import ChoiceBlockWidget, QuestionWidget, SpanInput


def test_span_input_reveal_and_defaults(qtbot):
    s = SpanInput(); qtbot.addWidget(s); s.show()
    assert s.span() is None and s.proceed_text() == "Let the Chronicler decide" and not s.months_edit.isVisible()
    qtbot.mouseClick(s.years_edit, Qt.LeftButton)
    assert s.years_edit.text() == "0" and s.months_edit.isVisible() and not s.days_edit.isVisible()
    qtbot.keyClicks(s.years_edit, "23")
    assert s.years_edit.text() == "23"
    qtbot.mouseClick(s.months_edit, Qt.LeftButton)
    assert s.months_edit.text() == "0" and s.days_edit.isVisible() and s.days_edit.text() == ""
    assert s.span() == Span(23, 0, 0) and s.proceed_text() == "Proceed"


def test_zero_span_error(qtbot, actions, fake_session):
    actions.observe_button.click()
    qtbot.mouseClick(actions.span_input.years_edit, Qt.LeftButton)
    fake_session.span_error = "Choose a span longer than zero."
    actions.proceed_button.click()
    assert actions.span_error.text() == "Choose a span longer than zero." and fake_session.calls == []


def test_intervene_flow_and_rejection(qtbot, actions, fake_session):
    fake_session.intervene_result = Rejected("Which king?", "The king dies.")
    actions.intervene_button.click()
    assert actions.intervene_label.text() == "Describe the intervention" and not actions.intervene_proceed.isEnabled()
    actions.intervene_edit.setPlainText("The king dies.")
    actions.intervene_proceed.click()
    actions.proceed_button.click()                     # span left to the Chronicler
    qtbot.waitUntil(lambda: actions.intervene_error.text() == "Which king?")
    assert actions.intervene_edit.toPlainText() == "The king dies."
    assert fake_session.calls[0][:3] == ("intervene", "The king dies.", None)


def test_choice_block_validation(qtbot):
    w = ChoiceBlockWidget(ChoiceBlock("inquiry", "Who rules?", ["A.", "B.", "C."], [], "Say who rules."))
    qtbot.addWidget(w)
    got = []
    w.chosen.connect(got.append)
    assert w.error_label.text() == "Say who rules." and [b.text() for b in w.option_buttons[1:]] == ["A.", "B.", "C."]
    w.option_buttons[0].click(); w.proceed_button.click()
    assert got == [] and w.error_label.text() == "Write your answer, or pick another option."
    w.option_buttons[3].click(); w.proceed_button.click()
    assert got == [Choice(4, "C.")]


def test_choice_block_long_option_wraps(qtbot):
    w = ChoiceBlockWidget(ChoiceBlock("inquiry", "Who rules?", ["Word " * 80, "B.", "C."]))
    qtbot.addWidget(w)
    w.resize(400, 300); w.show()
    qtbot.waitExposed(w)
    assert w.minimumSizeHint().width() <= 400
    assert w.option_buttons[1].height() > w.option_buttons[2].height()
    assert w.option_buttons[1].geometry().right() <= w.width()


def test_choice_block_read_only(qtbot):
    w = ChoiceBlockWidget(ChoiceBlock("inquiry", "Who rules?", ["A.", "B.", "C."]))
    qtbot.addWidget(w)
    w.read_only({"option": 1, "text": "Me."})
    assert w.option_buttons[0].isChecked() and w.own_edit.text() == "Me." and not w.proceed_button.isEnabled()


def test_undo_dialog(qtbot, actions, fake_session, monkeypatch):
    seen = []
    monkeypatch.setattr(QMessageBox, "question", lambda parent, title, text, *a: seen.append(text) or QMessageBox.No)
    actions.undo_button.click()
    assert seen == ["This action will erase the previous step progress. Are you sure?"] and fake_session.calls == []


def test_undo_yes_shows_notice(qtbot, world_view, actions, fake_session, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    fake_session.status_value = Status("V Year 1", [], False, True, False)
    actions.refresh()
    actions.undo_button.click()
    qtbot.waitUntil(lambda: world_view.notice_label.text() == "Undone.")
    assert fake_session.calls == [("undo",)]


def test_paused_allows_only_explore_and_undo(qtbot, actions, fake_session):
    fake_session.status_value = Status("V Year 1", [], True, True, False)
    actions.refresh()
    assert not actions.observe_button.isEnabled() and not actions.intervene_button.isEnabled()
    assert actions.explore_button.isEnabled() and actions.undo_button.isEnabled()


def test_explore_question_routed_to_answer(qtbot, world_view, actions, fake_session):
    fake_session.explore = lambda text, ask: (fake_session.calls.append(("explore", text, ask("Which?"))),
                                              fake_session._add("explore", text))[1]
    actions.explore_button.click()
    actions.explore_edit.setPlainText("Tell me of Velm.")
    actions.explore_proceed.click()
    qtbot.waitUntil(lambda: world_view.question_widget is not None)
    q = world_view.question_widget
    assert isinstance(q, QuestionWidget) and q.question_label.text() == "Which?" and not q.send_button.isEnabled()
    q.answer_edit.setPlainText("The hold.")
    q.send_button.click()
    qtbot.waitUntil(lambda: ("explore", "Tell me of Velm.", "The hold.") in fake_session.calls)


def test_choice_block_asked_routed(qtbot, world_view, window, fake_session):
    got = []
    fake_session.messages.items[-1].state = "running"
    window.runner.start(lambda: got.append(window.runner.ask(ChoiceBlock("confirm", "Sure?", ["A.", "B.", "C."]))))
    qtbot.waitUntil(lambda: world_view.block_widget is not None)
    world_view.block_widget.option_buttons[1].click()
    world_view.block_widget.proceed_button.click()
    qtbot.waitUntil(lambda: got == [Choice(2, "A.")])


def test_span_default_kept_when_page_opens_in_active_window(qtbot, window, actions):
    window.activateWindow()
    qtbot.waitActive(window)
    actions.observe_button.click()
    assert actions.span_input.span() is None and actions.proceed_button.text() == "Let the Chronicler decide"
    actions.show_menu()
    actions.intervene_button.click()
    actions.intervene_edit.setPlainText("x")
    actions.intervene_proceed.click()
    assert actions.span_input.span() is None and actions.proceed_button.text() == "Let the Chronicler decide"


def test_pending_question_stays_visible_after_rerender(qtbot, world_view, window, fake_session):
    fake_session.messages.items[-1].state = "running"
    window.runner.start(lambda: window.runner.ask("Which?"))
    qtbot.waitUntil(lambda: world_view.question_widget is not None)
    world_view.refresh()
    world_view.refresh()
    assert world_view.question_widget.isVisible()
    world_view.question_widget.answer_edit.setPlainText("a")
    world_view.question_widget.send_button.click()


def test_paused_block_answers_inquiry(qtbot, world_view, fake_session):
    from chronicler.messages import Part
    m = fake_session.messages.items[-1]
    m.state = "paused"
    m.parts.append(Part("block", None, block=ChoiceBlock("inquiry", "Who?", ["A.", "B.", "C."]).to_dict()))
    fake_session.status_value = Status("V Year 1", [], True, True, False)
    world_view.refresh()
    w = world_view.block_widget
    w.option_buttons[1].click()
    w.proceed_button.click()
    qtbot.waitUntil(lambda: ("answer_inquiry", Choice(2, "A.")) in fake_session.calls)


def test_paused_block_disappears_while_the_answer_is_processed(qtbot, world_view, fake_session):
    from chronicler.messages import Part
    m = fake_session.messages.items[-1]
    m.state = "paused"
    m.parts.append(Part("block", None, block=ChoiceBlock("inquiry", "Who?", ["A.", "B.", "C."], "Old error.").to_dict()))
    fake_session.status_value = Status("V Year 1", [], True, True, False)
    world_view.refresh()
    w = world_view.block_widget
    w.option_buttons[1].click()
    w.proceed_button.click()
    assert world_view.message_view.open_block() is None


def test_intervene_text_cleared_after_success(qtbot, world_view, actions, fake_session):
    actions.intervene_button.click()
    actions.intervene_edit.setPlainText("The king dies.")
    actions.intervene_proceed.click()
    actions.proceed_button.click()
    qtbot.waitUntil(lambda: any(c[0] == "intervene" for c in fake_session.calls)
                    and not world_view.runner.busy and actions.isVisible())
    assert actions.intervene_edit.toPlainText() == ""


def _span_with_neighbour(qtbot):
    from PySide6.QtWidgets import QLineEdit, QVBoxLayout, QWidget
    box = QWidget()
    s, other = SpanInput(), QLineEdit()
    s._box = box   # keeps the window alive
    layout = QVBoxLayout(box)
    layout.addWidget(s)
    layout.addWidget(other)
    qtbot.addWidget(box)
    box.show()
    return s, other


def test_untouched_zero_is_removed_when_the_user_leaves(qtbot):
    s, other = _span_with_neighbour(qtbot)
    qtbot.mouseClick(s.years_edit, Qt.LeftButton)
    qtbot.mouseClick(s.months_edit, Qt.LeftButton)
    qtbot.mouseClick(other, Qt.LeftButton)
    assert s.years_edit.text() == "" and s.months_edit.text() == ""
    assert not s.months_edit.isVisible() and not s.days_edit.isVisible()
    assert s.span() is None and s.proceed_text() == "Let the Chronicler decide"


def test_leaving_by_focus_alone_also_removes_the_zero(qtbot):
    s, other = _span_with_neighbour(qtbot)
    qtbot.mouseClick(s.years_edit, Qt.LeftButton)
    s._focus_changed(s.years_edit, other)
    assert s.years_edit.text() == "" and s.span() is None


def test_zero_stays_while_the_user_moves_between_the_fields(qtbot):
    s, other = _span_with_neighbour(qtbot)
    qtbot.mouseClick(s.years_edit, Qt.LeftButton)
    s._focus_changed(s.years_edit, s.months_edit)
    qtbot.mouseClick(s.months_edit, Qt.LeftButton)
    qtbot.mouseClick(s.days_edit, Qt.LeftButton)
    assert (s.years_edit.text(), s.months_edit.text(), s.days_edit.text()) == ("0", "0", "")
    assert s.months_edit.isVisible() and s.days_edit.isVisible()


def test_a_typed_zero_is_kept(qtbot):
    s, other = _span_with_neighbour(qtbot)
    qtbot.mouseClick(s.years_edit, Qt.LeftButton)
    qtbot.keyClicks(s.years_edit, "0")
    qtbot.mouseClick(other, Qt.LeftButton)
    assert s.years_edit.text() == "0" and s.span() == Span(0, 0, 0)


def test_months_without_years_is_a_valid_span(qtbot):
    s, other = _span_with_neighbour(qtbot)
    qtbot.mouseClick(s.years_edit, Qt.LeftButton)
    qtbot.mouseClick(s.months_edit, Qt.LeftButton)
    qtbot.keyClicks(s.months_edit, "3")
    qtbot.mouseClick(other, Qt.LeftButton)
    assert s.years_edit.text() == "" and s.months_edit.text() == "3" and s.span() == Span(0, 3, 0)


def test_back_clears_the_span_input(qtbot, actions):
    actions.observe_button.click()
    qtbot.mouseClick(actions.span_input.years_edit, Qt.LeftButton)
    actions.back_button.click()
    actions.observe_button.click()
    si = actions.span_input
    assert si.years_edit.text() == "" and not si.months_edit.isVisible() and si.span() is None


def test_back_to_the_description_clears_the_span_input(qtbot, actions):
    actions.intervene_button.click()
    actions.intervene_edit.setPlainText("The king dies.")
    actions.intervene_proceed.click()
    qtbot.mouseClick(actions.span_input.years_edit, Qt.LeftButton)
    actions.back_button.click()
    actions.intervene_proceed.click()
    assert actions.span_input.years_edit.text() == "" and actions.span_input.span() is None


def test_action_buttons_are_one_row_of_four(qtbot, window, actions):
    from PySide6.QtCore import QPoint
    names = ("observe", "intervene", "explore", "undo")
    buttons = [getattr(actions, f"{n}_button") for n in names]
    assert [b.text() for b in buttons] == ["Observe", "Intervene", "Explore", "Undo"]
    ys = {b.mapTo(actions, QPoint(0, 0)).y() for b in buttons}
    xs = [b.mapTo(actions, QPoint(0, 0)).x() for b in buttons]
    assert len(ys) == 1 and xs == sorted(xs) and len(set(xs)) == 4
    assert not hasattr(actions, "radios")


def test_buttons_disabled_while_paused(qtbot, actions, fake_session):
    fake_session.status_value = Status("X", [], True, False, False)
    actions.refresh()
    assert not actions.observe_button.isEnabled() and not actions.intervene_button.isEnabled()
    assert actions.explore_button.isEnabled() and not actions.undo_button.isEnabled()


def test_leaving_without_a_zero_to_take_back_changes_nothing(qtbot):
    s, other = _span_with_neighbour(qtbot)
    seen = []
    s.changed.connect(lambda: seen.append(1))
    s._focus_changed(None, other)
    qtbot.mouseClick(other, Qt.LeftButton)
    assert seen == []


def test_fields_collapse_when_the_typed_digits_are_deleted_and_the_user_leaves(qtbot):
    s, other = _span_with_neighbour(qtbot)
    qtbot.mouseClick(s.years_edit, Qt.LeftButton)
    qtbot.keyClicks(s.years_edit, "5")
    s.years_edit.clear()
    s._focus_changed(s.years_edit, other)
    assert not s.months_edit.isVisible() and not s.days_edit.isVisible() and s.span() is None
