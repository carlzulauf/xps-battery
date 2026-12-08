"""Widget tests. They need a display: the Nix build runs them on a headless
Broadway server, and they're skipped where GTK can't open one."""

import itertools
import time

import pytest

gi = pytest.importorskip("gi")
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

from xps_battery.history import CHARGING, DISCHARGING, Point

if not Gtk.init_check():
    pytest.skip("no display", allow_module_level=True)

Adw.init()


class FakeUPower:
    def __init__(self, preserve=False):
        self.preserve = preserve
        now = time.time()
        self.points = {
            "charge": [Point(now - 3000, 90, DISCHARGING), Point(now - 1000, 70, DISCHARGING),
                       Point(now - 500, 80, CHARGING)],
            "rate": [Point(now - 3000, 8.0, DISCHARGING), Point(now - 500, 25.0, CHARGING)],
        }

    def preserve_enabled(self):
        return self.preserve

    def history(self, kind, timespan, resolution):
        return list(self.points[kind])

    def set_preserve(self, enabled):
        self.preserve = enabled


_ids = itertools.count()


@pytest.fixture
def app(battery, config_home):
    from xps_battery.app import Application
    application = Application(battery=battery, upower=FakeUPower())
    # Don't hand off to (or become) a copy running on the desktop, and don't
    # collide with the previous test's app, which stays exported on the bus.
    application.set_flags(application.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
    application.set_application_id(f"io.github.carlzulauf.XpsBattery.Test{next(_ids)}")
    application.register(None)
    application.refresh()
    yield application
    if application.window:
        application.window.destroy()
    application.quit()


def spin():
    ctx = GLib.MainContext.default()
    while ctx.pending():
        ctx.iteration(False)


def test_window_shows_the_battery(app):
    from xps_battery.window import MainWindow
    window = MainWindow(app)
    window.update(app.state, True, False)
    page = window.battery_page
    assert page.charge_row.get_subtitle() == "81%, discharging at 7.6 W"
    assert page.mode_checks["Standard"].get_active()
    assert not page.mode_checks["Custom"].get_active()
    assert page.start_row.get_value() == 50
    assert page.end_row.get_value() == 80
    assert not page.permission_banner.get_revealed()
    window.destroy()


def test_choosing_a_mode_writes_it(app, battery):
    app.present_window()
    page = app.window.battery_page
    page.mode_checks["Trickle"].set_active(True)
    spin()
    assert battery.current_mode() == "Trickle"
    assert app.state.mode == "Trickle"


def test_custom_limits_apply(app, battery):
    app.present_window()
    page = app.window.battery_page
    page.start_row.set_value(60)
    page.end_row.set_value(85)
    assert page.apply_button.get_sensitive()
    page.apply_button.emit("clicked")
    spin()
    state = battery.read()
    assert (state.mode, state.start, state.end) == ("Custom", 60, 85)
    assert not page.apply_button.get_sensitive()  # nothing left to apply


def test_start_pushes_end_up(app):
    app.present_window()
    page = app.window.battery_page
    page.start_row.set_value(90)
    assert page.end_row.get_value() == 95


def test_external_change_is_picked_up(app, battery):
    app.present_window()
    battery.set_custom(65, 90)  # e.g. the CLI
    app.refresh()
    page = app.window.battery_page
    assert page.mode_checks["Custom"].get_active()
    assert (page.start_row.get_value(), page.end_row.get_value()) == (65, 90)


def test_banners(app):
    app.present_window()
    app.window.update(app.state, False, True)
    page = app.window.battery_page
    assert page.permission_banner.get_revealed()
    assert page.preserve_banner.get_revealed()


def test_history_page(app):
    app.present_window("history")
    page = app.window.history_page
    page.reload()
    assert len(page.chart.charge) >= 3
    assert "used 20%" in page.battery_row.get_subtitle()
    # 8.0 W from UPower, and the live 7.6 W reading
    assert page.discharge_row.get_subtitle() == "7.8 W average, 8.0 W peak"
    page.ranges.set_active_name("week")
    assert app.settings.history_range == "week"
