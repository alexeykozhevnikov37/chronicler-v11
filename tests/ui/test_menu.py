import json
import threading
from dataclasses import replace

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QMessageBox

from src.config import Limits, world_config
from src.prefs import load_register, load_units, prefs_path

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
    import src.ui.app as app_module

    def broken(path, units):
        raise OSError("read-only home")
    monkeypatch.setattr(app_module, "save_units", broken)
    window.set_units("US")
    assert window.settings.units == "US" and fake_session.units == "US"


def test_settings_hold_units_and_the_register_slider(window, qtbot, world_view, fake_session):
    window.show_menu()
    window.menu.settings_button.click()
    menu = window.menu
    assert not [name for name in vars(menu) if "tone" in name]
    slider = menu.register_slider
    assert (slider.minimum(), slider.maximum(), slider.singleStep(), slider.pageStep()) == (0, 100, 10, 10)
    assert slider.orientation() == Qt.Horizontal and slider.value() == 50
    assert (menu.realistic_label.text(), menu.mythic_label.text()) == ("Realistic", "Mythic")
    assert menu.realistic_label.x() < slider.x() < menu.mythic_label.x()
    slider.setValue(80)
    assert json.loads(prefs_path().read_text(encoding="utf-8")) == {"register": 80}
    assert fake_session.calls == [("set_register", 80)] and window.settings.register == 80


def test_register_slider_keeps_to_its_steps(qtbot, window, world_view, fake_session):
    window.show_menu()
    window.menu.register_slider.setValue(67)
    assert window.menu.register_slider.value() == 70
    assert fake_session.calls == [("set_register", 70)] and load_register(prefs_path(), Limits()) == 70


def test_register_slider_starts_on_the_saved_value(qtbot, window, world_view, fake_session):
    window.settings = replace(window.settings, register=30)
    window.show_menu()
    assert window.menu.register_slider.value() == 30 and fake_session.calls == []


def test_settings_page_saves_the_register_for_genesis(qtbot, window, fake_flow):
    g = window.show_genesis()
    _send_premise(g)
    qtbot.waitUntil(lambda: g.current() == "sheet")
    window.show_menu()
    window.menu.register_slider.setValue(20)
    assert fake_flow.register == 20 and load_register(prefs_path(), Limits()) == 20


def test_register_is_a_setting_of_any_world_and_new_sessions_get_it(qtbot, window):
    window.set_register(90)
    assert world_config(window.settings, "testia").register == 90


def test_register_is_applied_even_if_saving_it_fails(qtbot, window, world_view, fake_session, monkeypatch):
    import src.ui.app as app_module

    def broken(path, value):
        raise OSError("read-only home")
    monkeypatch.setattr(app_module, "save_register", broken)
    window.set_register(10)
    assert window.settings.register == 10 and fake_session.register == 10
