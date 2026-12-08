"""The Adw.Application: owns the battery state, the window and the tray icon."""

from __future__ import annotations

import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, GLib, Gtk

from . import settings as prefs
from .battery import Battery, BatteryError, BatteryState
from .tray import Tray
from .upower import UPower

POLL_SECONDS = 5
HISTORY_SECONDS = 60


def _data_dir(installed: str, checkout: str, marker: str) -> str:
    """A data dir of the installed package, or of a checkout."""
    here = Path(__file__).resolve().parent
    candidates = [
        here.parents[3] / "share" / installed,  # $out/lib/python3.x/site-packages/xps_battery
        here.parents[1] / "data" / checkout,  # src/xps_battery in a checkout
    ]
    for path in candidates:
        if (path / marker).exists():
            return str(path)
    return str(candidates[-1])


def icon_theme_dir() -> str:
    """share/icons, holding the app icon."""
    return _data_dir("icons", "icons", "hicolor")


def tray_icon_dir() -> str:
    """The top bar icons, as loose files: the AppIndicator extension looks up
    IconThemePath icons in a theme of their own, where a hicolor/index.theme
    would be needed (and would clash with the system's) for themed lookup."""
    return _data_dir("xps-battery/tray", "tray", "xps-battery-standard-symbolic.svg")


class Application(Adw.Application):
    def __init__(self, battery: Battery | None = None, upower: UPower | None = None):
        super().__init__(
            application_id=prefs.APP_ID,
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self.battery = battery or Battery()
        self.upower = upower or UPower()
        self.settings = prefs.Settings.load()
        self.state: BatteryState | None = None
        self.preserve = False
        self.window = None
        self.tray: Tray | None = None
        self._held = False
        self._poll_id = 0
        self._history_id = 0
        self._preferences = None

        self.add_main_option(
            "background", ord("b"), GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
            "Start with only the top bar icon (no window)", None)
        self.add_main_option(
            "screenshot", 0, GLib.OptionFlags.HIDDEN, GLib.OptionArg.FILENAME,
            "Save a PNG of the window and exit", "FILE")
        self.add_main_option(
            "page", 0, GLib.OptionFlags.HIDDEN, GLib.OptionArg.STRING,
            "Page to open: battery or history", "PAGE")
        self.add_main_option(
            "range", 0, GLib.OptionFlags.HIDDEN, GLib.OptionArg.STRING,
            "History range for --screenshot: hour, 6h, day or week", "RANGE")

        for name, callback in (
            ("preferences", self._show_preferences),
            ("about", self._show_about),
            ("quit", lambda *_: self.quit()),
            ("show", lambda *_: self.present_window()),
        ):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)
        self.set_accels_for_action("app.quit", ["<Control>q"])
        self.set_accels_for_action("window.close", ["<Control>w"])

    # -- startup ----------------------------------------------------------

    def do_startup(self):
        Adw.Application.do_startup(self)
        Gtk.IconTheme.get_for_display(self._display()).add_search_path(icon_theme_dir())
        self.refresh()
        self._poll_id = GLib.timeout_add_seconds(POLL_SECONDS, self._poll)
        self._history_id = GLib.timeout_add_seconds(HISTORY_SECONDS, self._poll_history)
        if self.settings.tray:
            self.set_tray(True)

    def _display(self):
        from gi.repository import Gdk
        return Gdk.Display.get_default()

    def do_command_line(self, command_line):
        options = command_line.get_options_dict().end().unpack()
        if "screenshot" in options:
            path = options["screenshot"]
            if isinstance(path, (bytes, bytearray, list)):
                path = bytes(path).rstrip(b"\0").decode()
            from .screenshot import take
            take(self, path, options.get("page", "battery"), options.get("range"))
            return 0
        if options.get("background"):
            if not self.settings.tray:
                # Nothing to show in the background without the icon.
                self.present_window()
            return 0
        self.present_window(options.get("page"))
        return 0

    def do_shutdown(self):
        if self.tray:
            self.tray.hide()
        Adw.Application.do_shutdown(self)

    # -- window -----------------------------------------------------------

    def present_window(self, page: str | None = None):
        from .window import MainWindow
        if self.window is None:
            self.window = MainWindow(self)
            self.window.connect("close-request", self._on_close)
            self.window.update(self.state, self.battery.writable(), self.preserve)
        if page in ("battery", "history"):
            self.window.stack.set_visible_child_name(page)
        self.window.present()

    def _on_close(self, window):
        # With the tray icon on, the hold keeps the app running.
        self.window = None
        return False

    def _show_preferences(self, *_):
        from .window import PreferencesDialog
        self.present_window()
        self._preferences = PreferencesDialog(self)
        self._preferences.connect("closed", lambda *_: setattr(self, "_preferences", None))
        self._preferences.present(self.window)

    def _show_about(self, *_):
        from importlib.metadata import PackageNotFoundError, version
        try:
            ver = version("xps-battery")
        except PackageNotFoundError:
            ver = "dev"
        about = Adw.AboutDialog(
            application_name="XPS Battery",
            application_icon=prefs.APP_ID,
            developer_name="Carl Zulauf",
            version=ver,
            website="https://github.com/carlzulauf/xps-battery",
            comments="Dell XPS battery charge mode and charge history",
            license_type=Gtk.License.GPL_3_0,
            copyright="© 2026 Carl Zulauf",
        )
        about.present(self.window)

    # -- state ------------------------------------------------------------

    def refresh(self) -> None:
        self.state = self.battery.read() if self.battery.present() else None
        self.preserve = self.upower.preserve_enabled()
        if self.window:
            self.window.update(self.state, self.battery.writable(), self.preserve)
        if self.tray:
            self.tray.update(self.state)

    def _poll(self):
        self.refresh()
        return GLib.SOURCE_CONTINUE

    def _poll_history(self):
        if self.window and self.window.stack.get_visible_child_name() == "history":
            self.window.history_page.reload()
        return GLib.SOURCE_CONTINUE

    def _report(self, error: Exception):
        print(f"xps-battery: {error}", file=sys.stderr)
        if self.window:
            self.window.toast(str(error))
        else:
            note = Gio.Notification.new("Couldn't change the charge mode")
            note.set_body(str(error))
            self.send_notification("error", note)

    def set_mode(self, mode: str) -> None:
        try:
            self.battery.set_mode(mode)
        except BatteryError as e:
            self._report(e)
        self.refresh()

    def set_custom(self, start: int, end: int) -> None:
        try:
            self.battery.set_custom(start, end)
        except BatteryError as e:
            self._report(e)
        self.refresh()

    def turn_off_preserve(self) -> None:
        try:
            self.upower.set_preserve(False)
        except GLib.Error as e:
            self._report(BatteryError(f"UPower refused: {e.message}"))
        self.refresh()

    # -- tray -------------------------------------------------------------

    def set_tray(self, enabled: bool) -> None:
        if self.settings.tray != enabled:
            self.settings.tray = enabled
            self.settings.save()
        if enabled:
            if self.tray is None:
                self.tray = Tray(
                    self.get_dbus_connection(),
                    icon_theme_path=tray_icon_dir(),
                    set_mode=self._tray_set_mode,
                    open_window=self.present_window,
                    quit_app=self.quit,
                    on_host_changed=self._on_tray_host,
                )
            self.tray.update(self.state)
            self.tray.show()
            if not self._held:
                self.hold()
                self._held = True
        else:
            if self.tray:
                self.tray.hide()
            if self._held:
                self.release()
                self._held = False

    def _tray_set_mode(self, mode: str) -> None:
        if mode == "Custom":
            s = self.state
            if s and s.start is not None and s.end is not None:
                self.set_custom(s.start, s.end)
            else:
                self.set_custom(50, 80)
        else:
            self.set_mode(mode)

    def _on_tray_host(self, present: bool) -> None:
        if self._preferences:
            self._preferences.refresh()

    def tray_host_present(self) -> bool:
        return bool(self.tray and self.tray.host_present)

    def autostart_enabled(self) -> bool:
        return prefs.autostart_enabled()

    def autostart_usable(self) -> bool:
        return prefs.installed_on_path()

    def set_autostart(self, enabled: bool) -> None:
        prefs.set_autostart(enabled)


def main(argv: list[str] | None = None) -> int:
    GLib.set_application_name("XPS Battery")
    app = Application()
    return app.run(argv if argv is not None else sys.argv)
