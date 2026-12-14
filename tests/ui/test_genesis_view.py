import threading

from PySide6.QtGui import QCloseEvent, QImage
from PySide6.QtWidgets import QFileDialog, QMessageBox

from src.calendar import STANDARD_MONTHS, STANDARD_SEASONS
from src.genesis import GenesisFailed, Question, Sheet
from src.session import SessionError
from src.ui import texts
from src.ui.genesis_view import SHEET_ROWS, calendar_text
from tests.ui.fake_flow import SHEET


def test_calendar_text_is_short():
    standard = {"months": [{"name": n, "days": d} for n, d in STANDARD_MONTHS],
                "seasons": [{"name": n, "months": list(m)} for n, m in STANDARD_SEASONS],
                "start_date": "431-06-12"}
    assert calendar_text(standard) == "Standard\nStart date: 431-06-12"
    even = {"months": [{"name": "A", "days": 36}, {"name": "B", "days": 36}],
            "seasons": [{"name": "Cold", "months": ["A"]}], "start_date": "1-01-01"}
    assert calendar_text(even) == "2 months of 36 days: A, B\nCold: A\nStart date: 1-01-01"
    uneven = dict(even, months=[{"name": "A", "days": 30}, {"name": "B", "days": 31}])
    assert calendar_text(uneven).startswith("A: 30 days\nB: 31 days\n")


def _fill(g, name="Valdoria", text="A grain world."):
    g.name_edit.setText(name)
    g.description_edit.setPlainText(text)


def test_premise_page(qtbot, window):
    g = window.show_genesis()
    assert g.name_edit.toolTip() == "World name cannot be changed" and not g.send_button.isEnabled()
    g.name_edit.setText("Valdoria"); g.description_edit.setPlainText("A grain world.")
    assert g.send_button.isEnabled()
    g.description_edit.setPlainText("  ")
    assert not g.send_button.isEnabled()


def test_question_then_sheet_then_deny(qtbot, window, fake_flow):
    fake_flow.steps = [Question("How long are ticks?"), Sheet(SHEET), Sheet({**SHEET, "magic_notes": "Grim."})]
    g = window.show_genesis()
    g.name_edit.setText("Valdoria"); g.description_edit.setPlainText("A grain world.")
    g.send_button.click()
    qtbot.waitUntil(lambda: g.current() == "question")
    assert g.question_label.text() == "How long are ticks?"
    assert not g.answer_send.isEnabled()
    g.answer_edit.setPlainText("Default."); g.answer_send.click()
    qtbot.waitUntil(lambda: g.current() == "sheet")
    assert g.sheet_fields["prolog"].text() == SHEET["prolog"]
    assert g.sheet_fields["world_notes"].text() == "Keep the tone gentle.\nFew wars."
    assert "Sowing" in g.sheet_fields["calendar"].text() and "431-01-01" in g.sheet_fields["calendar"].text()
    g.deny_button.click()
    assert g.changes_label.text() == "Things to change" and g.changes_edit.isVisible()
    assert not g.changes_send.isEnabled()
    g.changes_edit.setPlainText("Grimmer."); g.changes_send.click()
    qtbot.waitUntil(lambda: g.sheet_fields["magic_notes"].text() == "Grim.")
    assert [c[:2] for c in fake_flow.calls] == [("start", "Valdoria"), ("answer", "Default."), ("deny", "Grimmer.")]
    assert not g.changes_edit.isVisible()


def test_thinking_shown(qtbot, window, fake_flow):
    fake_flow.block = threading.Event()
    g = window.show_genesis()
    g.name_edit.setText("V"); g.description_edit.setPlainText("d"); g.send_button.click()
    qtbot.waitUntil(lambda: g.current() == "thinking")
    assert g.thinking_label.text() == texts.waiting_text(None, "genesis") != "Thinking..."
    fake_flow.block.set()
    qtbot.waitUntil(lambda: g.current() == "sheet")


def test_value_error_shown_on_source_page(qtbot, window, fake_flow):
    fake_flow.steps = [ValueError("a world with the id 'valdoria' already exists")]
    g = window.show_genesis(); _fill(g); g.send_button.click()
    qtbot.waitUntil(lambda: "already exists" in g.error_label.text())
    assert g.current() == "premise" and "color" in g.error_label.styleSheet()


def test_failed_confirm_returns_to_the_sheet_with_the_reason(qtbot, window, fake_flow):
    fake_flow.steps = [Sheet(SHEET)]; fake_flow.confirm_error = GenesisFailed("The model API failed: overloaded")
    g = window.show_genesis()
    g.name_edit.setText("Valdoria"); g.description_edit.setPlainText("x"); g.send_button.click()
    qtbot.waitUntil(lambda: g.current() == "sheet")
    g.confirm_button.click()
    qtbot.waitUntil(lambda: "overloaded" in g.error_label.text())
    assert g.current() == "sheet"


def test_confirm_opens_world(qtbot, window, opened):
    g = window.show_genesis(); _fill(g); g.send_button.click()
    qtbot.waitUntil(lambda: g.current() == "sheet")
    g.confirm_button.click()
    qtbot.waitUntil(lambda: window.stack.currentWidget() is window.world_view)
    assert opened == ["valdoria"]


def test_confirm_open_failure_shown(qtbot, window):
    def boom(*a):
        raise RuntimeError("cannot open")
    window.session_factory = boom
    g = window.show_genesis(); _fill(g); g.send_button.click()
    qtbot.waitUntil(lambda: g.current() == "sheet")
    g.confirm_button.click()
    qtbot.waitUntil(lambda: "cannot open" in g.error_label.text())
    assert g.current() == "sheet" and window.stack.currentWidget() is g


def test_back_returns_to_start(qtbot, window):
    g = window.show_genesis(); g.back_button.click()
    assert window.stack.currentWidget() is window.start


def test_map_picked(qtbot, window, fake_flow, monkeypatch, tmp_path):
    png = tmp_path / "m.png"
    img = QImage(600, 400, QImage.Format_RGB32)
    img.fill(0xff0000)
    img.save(str(png))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(png), ""))
    seen = []
    orig = fake_flow.start
    fake_flow.start = lambda p: (seen.append(p.image), orig(p))[1]
    g = window.show_genesis(); _fill(g)
    g.map_button.click()
    pm = g.map_preview.pixmap()
    assert pm is not None and not pm.isNull() and pm.width() <= window.settings.limits.map_preview_px
    g.send_button.click()
    qtbot.waitUntil(lambda: g.current() == "sheet")
    assert seen[0][0] == "image/png" and seen[0][1] == png.read_bytes()


def test_close_during_genesis_call_stops_flow(qtbot, window, fake_flow, monkeypatch):
    fake_flow.block = threading.Event()
    g = window.show_genesis(); _fill(g); g.send_button.click()
    qtbot.waitUntil(lambda: g.current() == "thinking")
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    ev = QCloseEvent(); window.closeEvent(ev)
    assert ev.isAccepted() and window.genesis_stop.is_set()
    fake_flow.block.set()


def test_open_failure_retry_does_not_confirm_again(qtbot, window, fake_flow, opened):
    real = window.session_factory
    attempts = []
    def flaky(*a):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("cannot open")
        return real(*a)
    window.session_factory = flaky
    g = window.show_genesis(); _fill(g); g.send_button.click()
    qtbot.waitUntil(lambda: g.current() == "sheet")
    g.confirm_button.click()
    qtbot.waitUntil(lambda: "cannot open" in g.error_label.text())
    g.confirm_button.click()
    qtbot.waitUntil(lambda: window.stack.currentWidget() is window.world_view)
    assert fake_flow.calls.count(("confirm",)) == 1 and opened == ["valdoria"]


def _sheet_page(qtbot, window, fake_flow, sheet=None):
    fake_flow.steps = [Sheet(sheet or SHEET)]
    g = window.show_genesis(); _fill(g); g.send_button.click()
    qtbot.waitUntil(lambda: g.current() == "sheet")
    return g


def _y(g, w):
    from PySide6.QtCore import QPoint
    return w.mapTo(g, QPoint(0, 0)).y()


def test_confirm_and_deny_share_one_row(qtbot, window, fake_flow):
    g = _sheet_page(qtbot, window, fake_flow)
    assert g.confirm_button.isVisible() and g.deny_button.isVisible()
    assert _y(g, g.confirm_button) == _y(g, g.deny_button)
    assert g.confirm_button.x() != g.deny_button.x()


def test_changes_block_is_below_the_sheet(qtbot, window, fake_flow):
    g = _sheet_page(qtbot, window, fake_flow)
    g.deny_button.click()
    assert _y(g, g.changes_edit) >= _y(g, g.sheet_scroll) + g.sheet_scroll.height()


def test_deny_hides_confirm_and_deny(qtbot, window, fake_flow):
    g = _sheet_page(qtbot, window, fake_flow)
    g.deny_button.click()
    assert not g.confirm_button.isVisible() and not g.deny_button.isVisible()
    assert g.changes_edit.isVisible() and g.changes_label.isVisible()


def test_new_sheet_restores_the_buttons(qtbot, window, fake_flow):
    g = _sheet_page(qtbot, window, fake_flow)
    fake_flow.steps = [Sheet({**SHEET, "magic_notes": "Epic."})]
    g.deny_button.click()
    g.changes_edit.setPlainText("Grimmer."); g.changes_send.click()
    qtbot.waitUntil(lambda: g.sheet_fields["magic_notes"].text() == "Epic.")
    assert g.confirm_button.isVisible() and g.deny_button.isVisible()
    assert not g.changes_edit.isVisible() and g.changes_edit.toPlainText() == ""


def test_failed_changes_call_keeps_text_and_send(qtbot, window, fake_flow):
    g = _sheet_page(qtbot, window, fake_flow)
    fake_flow.steps = [ValueError("no good")]
    g.deny_button.click()
    g.changes_edit.setPlainText("Grimmer."); g.changes_send.click()
    qtbot.waitUntil(lambda: "no good" in g.error_label.text())
    assert g.current() == "sheet" and g.changes_edit.toPlainText() == "Grimmer."
    assert g.changes_send.isEnabled() and g.changes_edit.isVisible()
    assert not g.confirm_button.isVisible() and not g.deny_button.isVisible()


def test_failed_confirm_shows_the_buttons(qtbot, window, fake_flow):
    fake_flow.confirm_error = GenesisFailed("Canon too long.")
    g = _sheet_page(qtbot, window, fake_flow)
    g.confirm_button.click()
    qtbot.waitUntil(lambda: "Canon too long." in g.error_label.text())
    assert g.current() == "sheet" and g.confirm_button.isVisible() and g.deny_button.isVisible()
    assert not g.changes_edit.isVisible()


def test_long_prolog_scrolls_and_buttons_stay(qtbot, window, fake_flow):
    window.resize(500, 400)
    g = _sheet_page(qtbot, window, fake_flow, {**SHEET, "prolog": "\n".join(f"Line {i}." for i in range(200))})
    assert g.sheet_scroll.verticalScrollBar().maximum() > 0
    assert g.confirm_button.isVisible() and _y(g, g.deny_button) + g.deny_button.height() <= g.height()


def test_long_question_scrolls(qtbot, window, fake_flow):
    window.resize(500, 400)
    fake_flow.steps = [Question("\n".join(f"Part {i}?" for i in range(200)))]
    g = window.show_genesis(); _fill(g); g.send_button.click()
    qtbot.waitUntil(lambda: g.current() == "question")
    assert g.question_scroll.verticalScrollBar().maximum() > 0
    assert g.answer_send.isVisible() and _y(g, g.answer_send) + g.answer_send.height() <= g.height()


def test_waiting_text_follows_the_progress(qtbot, window, fake_flow):
    fake_flow.block = threading.Event()
    g = window.show_genesis(); _fill(g); g.send_button.click()
    qtbot.waitUntil(lambda: g.current() == "thinking")
    window.runner.progress.emit({"kind": "tool", "tool": "history_add", "paths": []})
    window.runner.progress.emit({"kind": "message", "id": 1})
    assert g.thinking_label.text() == "Writing the history of the world..."
    fake_flow.block.set()
    qtbot.waitUntil(lambda: g.current() == "sheet")


def test_premise_page_has_no_tone_selector(qtbot, window, fake_flow):
    g = window.show_genesis()
    assert not hasattr(g, "tone_box") and not hasattr(g, "tone_note_edit")
    assert "tone" not in dict(SHEET_ROWS)


def test_send_premise_carries_the_name_the_description_and_the_map(qtbot, window, fake_flow):
    seen = []
    orig = fake_flow.start
    fake_flow.start = lambda p: (seen.append(p), orig(p))[1]
    g = window.show_genesis(); _fill(g)
    g.send_button.click()
    qtbot.waitUntil(lambda: g.current() == "sheet")
    assert (seen[0].name, seen[0].description, seen[0].image) == ("Valdoria", "A grain world.", None)
    assert not hasattr(seen[0], "tone")


def test_deny_block_is_prefilled_and_send_passes_a_premise(qtbot, window, fake_flow):
    g = _sheet_page(qtbot, window, fake_flow)
    g.deny_button.click()
    assert g.deny_description_edit.toPlainText() == "A grain world."
    assert g.deny_map_button.isVisible() and not hasattr(g, "deny_tone_box")
    assert not g.changes_send.isEnabled()                # nothing changed, no text
    g.deny_description_edit.setPlainText("A river world.")
    assert g.changes_send.isEnabled()                    # a changed field is enough
    fake_flow.steps = [Sheet({**SHEET, "prolog": "Second."})]
    g.changes_send.click()
    qtbot.waitUntil(lambda: g.sheet_fields["prolog"].text() == "Second.")
    call = fake_flow.calls[-1]
    assert call[0] == "deny" and call[1] == ""
    p = call[2]
    assert (p.name, p.description) == ("Valdoria", "A river world.")
    g.deny_button.click()                                # the next Deny starts from the new premise
    assert g.deny_description_edit.toPlainText() == "A river world."


def test_failed_deny_keeps_the_changes_block_when_only_a_field_changed(qtbot, window, fake_flow):
    g = _sheet_page(qtbot, window, fake_flow)
    g.deny_button.click()
    g.deny_description_edit.setPlainText("A river world.")
    fake_flow.steps = [ValueError("no good")]
    g.changes_send.click()
    qtbot.waitUntil(lambda: "no good" in g.error_label.text())
    assert g.changes_edit.isVisible() and g.changes_send.isEnabled() and not g.deny_button.isVisible()


def test_sheet_shows_the_imagined_details_one_per_line(qtbot, window, fake_flow):
    g = _sheet_page(qtbot, window, fake_flow)
    assert g.sheet_fields["imagined"].text() == "The Reach has three river-kingdoms.\nSalt is traded by weight."


def test_sheet_shows_none_for_empty_imagined_details(qtbot, window, fake_flow):
    g = _sheet_page(qtbot, window, fake_flow, {**SHEET, "imagined": []})
    assert g.sheet_fields["imagined"].text() == "(none)"


def test_sheet_shows_known_world_yes_no_and_the_premise_name(qtbot, window, fake_flow):
    g = _sheet_page(qtbot, window, fake_flow)
    assert [key for key, _ in SHEET_ROWS][:2] == ["name", "known_world"]
    assert dict(SHEET_ROWS)["known_world"] == "Known world"
    assert g.sheet_fields["name"].text() == "Valdoria" and g.sheet_fields["known_world"].text() == "no"
    fake_flow.steps = [Sheet({**SHEET, "known_world": True, "imagined": []})]
    g.deny_button.click()
    g.changes_edit.setPlainText("It copies ours."); g.changes_send.click()
    qtbot.waitUntil(lambda: g.sheet_fields["known_world"].text() == "yes")
    assert g.sheet_fields["name"].text() == "Valdoria"


def test_confirm_starts_with_the_world_being_created(qtbot, window, fake_flow):
    g = _sheet_page(qtbot, window, fake_flow)
    release = threading.Event()
    fake_flow.confirm = lambda: (release.wait(5), "valdoria")[1]
    g.confirm_button.click()
    assert g.thinking_label.text() == "The world is being created"
    release.set()
    qtbot.waitUntil(lambda: window.stack.currentWidget() is window.world_view)
    assert window.world_view.notice_label.text() == ""


PUSH_WARNING = "The world is saved, but it could not be pushed to the remote: no route"


def test_push_warning_of_a_created_world_is_shown(qtbot, window, fake_flow):
    fake_flow.warning = PUSH_WARNING
    g = _sheet_page(qtbot, window, fake_flow)
    g.confirm_button.click()
    qtbot.waitUntil(lambda: window.stack.currentWidget() is window.world_view)
    assert window.world_view.notice_label.text() == PUSH_WARNING and window.world_view.notice_label.isVisible()


def test_push_warning_stays_when_the_created_world_does_not_open(qtbot, window, fake_flow):
    def boom(*a):
        raise SessionError("fetch failed: no route")
    window.session_factory = boom
    fake_flow.warning = PUSH_WARNING
    g = _sheet_page(qtbot, window, fake_flow)
    g.confirm_button.click()
    qtbot.waitUntil(lambda: "fetch failed" in g.error_label.text())
    assert PUSH_WARNING in g.error_label.text()
