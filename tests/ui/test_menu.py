import threading
from dataclasses import replace

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QMessageBox

from chronicler.prefs import load_tone, load_units, prefs_path

TEXTS = ["To main menu", "Settings", "Exit"]


def _texts(menu) -> list[str]:
    return [menu.to_main_button.text(), menu.settings_button.text(), menu.exit_button.text()]


def _answer(monkeypatch, button):
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a) or button)
    return asked


def _send_premise(g):
    g.name_edit.setText("Valdoria")
    g.description_edit.setPlainText("A grain world.")
    g.send_button.click()


def test_menu_button_opens_the_overlay_on_the_world_and_genesis_screens(qtbot, window, world_view):
    assert world_view.menu_button.toolTip() == "Menu"
    world_view.menu_button.click()
    assert window.menu.isVisible() and _texts(window.menu) == TEXTS
    window.hide_menu()
    g = window.show_genesis()
    g.menu_button.click()
    assert window.menu.isVisible() and _texts(window.menu) == TEXTS


def test_escape_closes_the_overlay(qtbot, window, world_view):
    window.show_menu()
    qtbot.keyClick(window.menu, Qt.Key_Escape)
    assert not window.menu.isVisible()


def test_click_outside_the_panel_closes_the_overlay_but_inside_does_not(qtbot, window, world_view):
    window.resize(900, 600)
    window.show_menu()
    window.menu.settings_button.click()
    qtbot.mouseClick(window.menu, Qt.LeftButton, pos=window.menu.panel.geometry().center())
    assert window.menu.isVisible()
    qtbot.mouseClick(window.menu, Qt.LeftButton, pos=QPoint(2, 2))
    assert not window.menu.isVisible()


def test_back_steps_from_settings_to_the_menu_and_from_the_menu_to_the_screen_on_genesis(qtbot, window, fake_flow):
    window.show_genesis()
    window.show_menu()
    window.menu.settings_button.click()
    window.menu.back_button.click()
    assert window.menu.isVisible() and window.menu.to_main_button.isVisible()
    window.menu.close_button.click()
    assert not window.menu.isVisible()


def test_to_main_menu_closes_the_session(qtbot, window, world_view, fake_session):
    window.show_menu()
    window.menu.to_main_button.click()
    assert fake_session.closed and window.session is None
    assert window.stack.currentWidget() is window.start and not window.menu.isVisible()


def test_to_main_menu_while_working_asks(qtbot, window, world_view, fake_session, monkeypatch):
    window.runner.start(lambda: window.runner.ask(1))
    qtbot.waitUntil(lambda: window.runner.busy)
    asked = _answer(monkeypatch, QMessageBox.No)
    window.show_menu()
    window.menu.to_main_button.click()
    assert len(asked) == 1 and window.session is fake_session and not fake_session.closed
    _answer(monkeypatch, QMessageBox.Yes)
    window.menu.to_main_button.click()
    qtbot.waitUntil(lambda: not window.runner.busy)
    assert ("stop",) in fake_session.calls and fake_session.closed
    assert window.stack.currentWidget() is window.start


def test_leaving_genesis_while_it_works_stops_the_flow(qtbot, window, fake_flow, monkeypatch):
    fake_flow.block = threading.Event()
    g = window.show_genesis()
    _send_premise(g)
    qtbot.waitUntil(lambda: window.runner.busy)
    stop = window.genesis_stop
    _answer(monkeypatch, QMessageBox.Yes)
    threading.Timer(0.2, fake_flow.block.set).start()
    window.to_main_menu()
    assert stop.is_set() and window.stack.currentWidget() is window.start


def test_units_combo_starts_on_the_saved_value(qtbot, window, world_view):
    window.settings = replace(window.settings, units="US")
    window.show_menu()
    window.menu.settings_button.click()
    assert [window.menu.units_combo.itemText(i) for i in range(2)] == ["US", "SI"]
    assert window.menu.units_combo.currentText() == "US"


def test_settings_page_saves_units_for_the_world(qtbot, window, world_view, fake_session):
    window.show_menu()
    window.menu.settings_button.click()
    window.menu.units_combo.setCurrentText("US")
    assert window.settings.units == "US" and fake_session.units == "US"
    assert load_units(prefs_path()) == "US"
    window.menu.back_button.click()
    assert window.menu.to_main_button.isVisible()


def test_settings_page_saves_units_for_genesis(qtbot, window, fake_flow):
    g = window.show_genesis()
    _send_premise(g)
    qtbot.waitUntil(lambda: g.current() == "sheet")
    window.show_menu()
    window.menu.settings_button.click()
    window.menu.units_combo.setCurrentText("US")
    assert fake_flow.units == "US" and load_units(prefs_path()) == "US"


def test_exit_button_closes_the_window(qtbot, window, monkeypatch):
    closed = []
    monkeypatch.setattr(window, "close", lambda: closed.append(1))
    window.show_menu()
    window.menu.exit_button.click()
    assert closed == [1]


def test_changing_units_while_an_action_runs_does_not_fail(qtbot, window, world_view, fake_session):
    release, failed = threading.Event(), []
    window.runner.failed.connect(failed.append)
    window.runner.start(lambda: release.wait(5))
    qtbot.waitUntil(lambda: window.runner.busy)
    window.set_units("US")
    release.set()
    qtbot.waitUntil(lambda: not window.runner.busy)
    assert failed == [] and fake_session.units == "US"


def test_to_main_menu_keeps_the_session_when_the_work_does_not_stop(qtbot, window, world_view, fake_session,
                                                                    monkeypatch):
    release = threading.Event()
    window.runner.start(lambda: release.wait(5))
    qtbot.waitUntil(lambda: window.runner.busy)
    _answer(monkeypatch, QMessageBox.Yes)
    monkeypatch.setattr(window, "_stop_work", lambda: None)   # the join timed out: the worker still runs
    try:
        window.to_main_menu()
        assert window.session is fake_session and not fake_session.closed
        assert window.stack.currentWidget() is window.world_view
    finally:
        release.set()
        qtbot.waitUntil(lambda: not window.runner.busy)


def test_units_are_applied_even_if_saving_them_fails(qtbot, window, world_view, fake_session, monkeypatch):
    import chronicler.ui.app as app_module

    def broken(path, units):
        raise OSError("read-only home")
    monkeypatch.setattr(app_module, "save_units", broken)
    window.set_units("US")
    assert window.settings.units == "US" and fake_session.units == "US"


def test_tone_combo_starts_on_the_saved_value(qtbot, window, world_view):
    window.settings = replace(window.settings, tone="other", tone_note="Dry and grim")
    window.show_menu()
    window.menu.settings_button.click()
    assert [window.menu.tone_combo.itemText(i) for i in range(5)] == [
        "all-round", "epic", "realistic", "intrigue", "other"]
    assert window.menu.tone_combo.currentText() == "other" and window.menu.tone_note_edit.text() == "Dry and grim"
    assert window.menu.tone_note_edit.isVisibleTo(window.menu)
    assert window.menu.tone_note_edit.maxLength() == window.settings.limits.note_chars


def test_tone_note_shows_for_other_only(qtbot, window, world_view):
    window.show_menu()
    window.menu.settings_button.click()
    assert window.menu.tone_combo.currentText() == "all-round" and not window.menu.tone_note_edit.isVisibleTo(window.menu)
    window.menu.tone_combo.setCurrentText("other")
    assert window.menu.tone_note_edit.isVisibleTo(window.menu)
    window.menu.tone_combo.setCurrentText("epic")
    assert not window.menu.tone_note_edit.isVisibleTo(window.menu)


def test_settings_page_saves_the_tone_for_the_world(qtbot, window, world_view, fake_session):
    window.show_menu()
    window.menu.settings_button.click()
    window.menu.tone_combo.setCurrentText("epic")
    assert window.settings.tone == "epic" and fake_session.tone == ("epic", "")
    assert load_tone(prefs_path(), 200) == ("epic", "")
    window.menu.tone_combo.setCurrentText("other")
    window.menu.tone_note_edit.setText("Dry and grim")
    window.menu.tone_note_edit.editingFinished.emit()
    assert fake_session.tone == ("other", "Dry and grim") and window.settings.tone_note == "Dry and grim"
    assert load_tone(prefs_path(), 200) == ("other", "Dry and grim")
    assert load_units(prefs_path()) == "SI"       # the tone did not erase the units


def test_settings_page_saves_the_tone_for_genesis(qtbot, window, fake_flow):
    g = window.show_genesis()
    _send_premise(g)
    qtbot.waitUntil(lambda: g.current() == "sheet")
    window.show_menu()
    window.menu.settings_button.click()
    window.menu.tone_combo.setCurrentText("intrigue")
    assert fake_flow.tone == ("intrigue", "") and load_tone(prefs_path(), 200) == ("intrigue", "")


def test_tone_is_a_setting_of_any_world_and_new_sessions_get_it(qtbot, window):
    window.set_tone("realistic")
    from chronicler.config import world_config
    assert world_config(window.settings, "testia").tone == "realistic"


def test_tone_note_is_cleaned_and_capped_and_dropped_for_other_tones(qtbot, window, world_view, fake_session):
    window.set_tone("other", "  two\nlines " + "x" * 500)
    assert "\n" not in window.settings.tone_note and len(window.settings.tone_note) <= window.settings.limits.note_chars
    window.set_tone("epic", "ignored")
    assert window.settings.tone_note == "" and fake_session.tone == ("epic", "")


def test_tone_is_applied_even_if_saving_it_fails(qtbot, window, world_view, fake_session, monkeypatch):
    import chronicler.ui.app as app_module

    def broken(path, tone, note=""):
        raise OSError("read-only home")
    monkeypatch.setattr(app_module, "save_tone", broken)
    window.set_tone("epic")
    assert window.settings.tone == "epic" and fake_session.tone == ("epic", "")
