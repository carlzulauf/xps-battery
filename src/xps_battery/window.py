"""The main window: battery status and charge mode, and charge history."""

from __future__ import annotations

import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk

from . import history
from .battery import (
    END_MAX,
    END_MIN,
    GAP,
    MODES,
    START_MAX,
    START_MIN,
    BatteryError,
    BatteryState,
)
from .chart import GREEN, ORANGE, HistoryChart
from .history import RANGES, RANGES_BY_KEY, format_duration, summarize


def property_row(title: str) -> Adw.ActionRow:
    row = Adw.ActionRow(title=title)
    row.add_css_class("property")
    row.set_subtitle_selectable(True)
    return row


def legend_dot(rgb, label: str) -> Gtk.Box:
    box = Gtk.Box(spacing=6)
    dot = Gtk.DrawingArea(content_width=10, content_height=10, valign=Gtk.Align.CENTER)

    def draw(area, cr, w, h):
        color = rgb() if callable(rgb) else rgb
        cr.set_source_rgb(*color)
        cr.arc(w / 2, h / 2, min(w, h) / 2, 0, 6.2832)
        cr.fill()

    dot.set_draw_func(draw)
    Adw.StyleManager.get_default().connect("notify::dark", lambda *_: dot.queue_draw())
    box.append(dot)
    box.append(Gtk.Label(label=label, css_classes=["caption"]))
    return box


class BatteryPage(Adw.Bin):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self._updating = False

        page = Adw.PreferencesPage()

        # status
        status = Adw.PreferencesGroup(title="Battery")
        self.charge_row = property_row("Charge")
        self.level = Gtk.LevelBar(
            min_value=0, max_value=100, valign=Gtk.Align.CENTER, width_request=140)
        self.charge_row.add_suffix(self.level)
        self.source_row = property_row("Power Source")
        self.health_row = property_row("Health")
        self.temp_row = property_row("Temperature")
        for row in (self.charge_row, self.source_row, self.health_row, self.temp_row):
            status.add(row)
        page.add(status)

        # mode
        modes = Adw.PreferencesGroup(
            title="Charge Mode",
            description="Set in the Dell firmware, so it applies while the laptop is "
                        "off or asleep too.",
        )
        self.mode_checks: dict[str, Gtk.CheckButton] = {}
        self.mode_rows: dict[str, Adw.ActionRow] = {}
        group = None
        for mode in MODES:
            check = Gtk.CheckButton(valign=Gtk.Align.CENTER)
            if group is None:
                group = check
            else:
                check.set_group(group)
            check.connect("toggled", self._on_mode_toggled, mode.name)
            row = Adw.ActionRow(title=mode.title, subtitle=mode.description)
            row.add_prefix(check)
            row.set_activatable_widget(check)
            modes.add(row)
            self.mode_checks[mode.name] = check
            self.mode_rows[mode.name] = row
        page.add(modes)

        # custom limits
        custom = Adw.PreferencesGroup(
            title="Custom Limits",
            description=f"Custom mode starts charging below the start level and stops "
                        f"at the end level, at least {GAP}% apart.",
        )
        self.apply_button = Gtk.Button(
            label="Apply", valign=Gtk.Align.CENTER, css_classes=["suggested-action"])
        self.apply_button.connect("clicked", self._on_apply)
        custom.set_header_suffix(self.apply_button)
        self.start_row = Adw.SpinRow.new_with_range(START_MIN, START_MAX, 1)
        self.start_row.set_title("Start Charging Below")
        self.start_row.set_subtitle(f"{START_MIN}–{START_MAX}%")
        self.end_row = Adw.SpinRow.new_with_range(END_MIN, END_MAX, 1)
        self.end_row.set_title("Stop Charging At")
        self.end_row.set_subtitle(f"{END_MIN}–{END_MAX}%")
        self.start_row.set_value(50)
        self.end_row.set_value(80)
        self.start_row.connect("notify::value", self._on_start_changed)
        self.end_row.connect("notify::value", self._on_end_changed)
        custom.add(self.start_row)
        custom.add(self.end_row)
        page.add(custom)

        # banners
        self.permission_banner = Adw.Banner(
            title="Charge mode files aren't writable: enable programs.xps-battery "
                  "in your NixOS configuration")
        self.preserve_banner = Adw.Banner(
            title="GNOME's Preserve Battery Health is on: UPower will switch back to "
                  "Custom at the next boot",
            button_label="Turn Off",
        )
        self.preserve_banner.connect("button-clicked", lambda *_: self.app.turn_off_preserve())

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(self.permission_banner)
        box.append(self.preserve_banner)
        page.set_vexpand(True)
        box.append(page)
        self.set_child(box)

        self.state: BatteryState | None = None

    # -- updates ----------------------------------------------------------

    def update(self, state: BatteryState | None, writable: bool, preserve: bool):
        # Spin rows that still match the previous limits aren't being edited,
        # so they follow the firmware (e.g. a change made with the CLI).
        follow = not self._dirty_against(self.state)
        self.state = state
        self.permission_banner.set_revealed(state is not None and not writable)
        self.preserve_banner.set_revealed(preserve)

        if state is None:
            self.charge_row.set_subtitle("No battery found")
            for row in (self.source_row, self.health_row, self.temp_row):
                row.set_subtitle("—")
            return

        self._updating = True
        try:
            self.charge_row.set_subtitle(state.summary())
            self.level.set_value(state.capacity)

            if state.chargers:
                c = state.chargers[0]
                self.source_row.set_subtitle(
                    f"USB-C PD, {c.voltage:.0f} V at {c.current:.1f} A ({c.watts:.0f} W)")
            elif state.plugged_in:
                self.source_row.set_subtitle("AC adapter")
            else:
                self.source_row.set_subtitle("Battery")

            if state.health_percent is not None:
                detail = []
                if state.cycles is not None:
                    detail.append(f"{state.cycles} cycles")
                if state.health:
                    detail.append(f"firmware reports {state.health}")
                text = f"{state.health_percent:.1f}% of design capacity"
                if detail:
                    text += " · " + ", ".join(detail)
                self.health_row.set_subtitle(text)
            else:
                self.health_row.set_subtitle(state.health or "—")

            self.temp_row.set_subtitle(
                f"{state.temperature:.1f} °C" if state.temperature is not None else "—")

            for name, check in self.mode_checks.items():
                check.set_active(state.mode == name)
                self.mode_rows[name].set_sensitive(
                    writable and name in state.available_modes)

            # Show the firmware's limits, unless they're mid-edit.
            if follow and state.start is not None and state.end is not None:
                self.start_row.set_value(state.start)
                self.end_row.set_value(state.end)
            self.start_row.set_sensitive(writable)
            self.end_row.set_sensitive(writable)
        finally:
            self._updating = False
        self._update_apply()

    def _dirty_against(self, s: BatteryState | None) -> bool:
        if not s or s.start is None:
            return False
        return (int(self.start_row.get_value()), int(self.end_row.get_value())) != (s.start, s.end)

    @property
    def _custom_dirty(self) -> bool:
        return self._dirty_against(self.state)

    def _update_apply(self):
        s = self.state
        needed = bool(s) and (s.mode != "Custom" or self._custom_dirty)
        self.apply_button.set_sensitive(needed and self.start_row.get_sensitive())
        self.apply_button.set_label("Apply" if s and s.mode == "Custom" else "Use Custom")

    # -- handlers ---------------------------------------------------------

    def _on_mode_toggled(self, check, name):
        if self._updating or not check.get_active():
            return
        if name == "Custom":
            self._on_apply()
        else:
            self.app.set_mode(name)

    def _on_start_changed(self, row, _pspec):
        start = int(row.get_value())
        if not self._updating and self.end_row.get_value() < start + GAP:
            self.end_row.set_value(start + GAP)
        self._update_apply()

    def _on_end_changed(self, row, _pspec):
        end = int(row.get_value())
        if not self._updating and self.start_row.get_value() > end - GAP:
            self.start_row.set_value(max(START_MIN, end - GAP))
        self._update_apply()

    def _on_apply(self, *_):
        self.app.set_custom(int(self.start_row.get_value()), int(self.end_row.get_value()))


class HistoryPage(Adw.Bin):
    def __init__(self, app):
        super().__init__()
        self.app = app

        self.ranges = Adw.ToggleGroup(halign=Gtk.Align.START, css_classes=["round"])
        for r in RANGES:
            self.ranges.add(Adw.Toggle(name=r.key, label=r.label))
        self.ranges.set_active_name(app.settings.history_range)
        self.ranges.connect("notify::active-name", self._on_range)

        accent = lambda: tuple(
            getattr(Adw.StyleManager.get_default().get_accent_color_rgba(), c)
            for c in ("red", "green", "blue"))
        dark = lambda: Adw.StyleManager.get_default().get_dark()
        legend = Gtk.Box(spacing=14, halign=Gtk.Align.END, hexpand=True)
        legend.append(legend_dot(lambda: GREEN[dark()], "Charging"))
        legend.append(legend_dot(accent, "On battery"))
        legend.append(legend_dot(lambda: ORANGE[dark()], "Power"))

        top = Gtk.Box(spacing=12)
        top.append(self.ranges)
        top.append(legend)

        self.chart = HistoryChart()
        frame = Gtk.Box(css_classes=["card"])
        self.chart.set_margin_top(10)
        self.chart.set_margin_bottom(6)
        self.chart.set_margin_start(6)
        self.chart.set_margin_end(6)
        frame.append(self.chart)

        summary = Adw.PreferencesGroup(title="Summary")
        self.battery_row = property_row("On Battery")
        self.plugged_row = property_row("Plugged In")
        self.discharge_row = property_row("Discharge Power")
        self.charge_power_row = property_row("Charge Power")
        self.levels_row = property_row("Charge Level")
        for row in (self.battery_row, self.plugged_row, self.discharge_row,
                    self.charge_power_row, self.levels_row):
            summary.add(row)

        self.note = Gtk.Label(
            label="History comes from UPower, which keeps about a week of it.",
            css_classes=["dim-label", "caption"], wrap=True, xalign=0)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(24 if side in ("top", "bottom") else 12)
        box.append(top)
        box.append(frame)
        box.append(summary)
        box.append(self.note)

        clamp = Adw.Clamp(maximum_size=960, child=box)
        self.set_child(Gtk.ScrolledWindow(
            child=clamp, hscrollbar_policy=Gtk.PolicyType.NEVER))

        self.charge: list[history.Point] = []
        self.rate: list[history.Point] = []

    @property
    def range(self) -> history.Range:
        return RANGES_BY_KEY.get(self.ranges.get_active_name()) or RANGES_BY_KEY["day"]

    def _on_range(self, *_):
        self.app.settings.history_range = self.range.key
        self.app.settings.save()
        self.reload()

    def reload(self, state: BatteryState | None = None):
        r = self.range
        now = time.time()
        self.charge = self.app.upower.history("charge", r.seconds, r.resolution)
        self.rate = self.app.upower.history("rate", r.seconds, r.resolution)
        state = state or self.app.state
        if state:
            # UPower only logs changes, so carry the line on to now.
            st = (history.CHARGING if state.status == "Charging"
                  else history.FULL if state.plugged_in else history.DISCHARGING)
            self.charge.append(history.Point(now, state.capacity, st))
            if state.watts is not None and state.status in ("Charging", "Discharging"):
                self.rate.append(history.Point(now, state.watts, st))
        self.chart.set_data(self.charge, self.rate, r.seconds, now)
        self._summarize()

    def _summarize(self):
        c, rt = self.chart.charge, self.chart.rate
        s = summarize(c, rt, self.chart.max_gap)
        self.battery_row.set_subtitle(
            f"{format_duration(s.on_battery)} · used {s.used:.0f}% of a charge")
        self.plugged_row.set_subtitle(
            f"{format_duration(s.plugged_in)} · charged {s.charged:.0f}%")
        self.discharge_row.set_subtitle(
            f"{s.average_discharge:.1f} W average, {s.peak_discharge:.1f} W peak"
            if s.average_discharge is not None else "—")
        self.charge_power_row.set_subtitle(
            f"{s.average_charge:.1f} W average" if s.average_charge is not None else "—")
        self.levels_row.set_subtitle(
            f"{s.lowest:.0f}% lowest, {s.highest:.0f}% highest"
            if s.lowest is not None else "—")


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="XPS Battery")
        self.set_default_size(720, 820)
        self.set_size_request(360, 400)

        self.battery_page = BatteryPage(app)
        self.history_page = HistoryPage(app)

        self.stack = Adw.ViewStack()
        self.stack.add_titled_with_icon(
            self.battery_page, "battery", "Battery", "battery-level-80-symbolic")
        self.stack.add_titled_with_icon(
            self.history_page, "history", "History", "document-open-recent-symbolic")

        switcher = Adw.ViewSwitcher(stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        header = Adw.HeaderBar(title_widget=switcher)

        menu = Gtk.Builder.new_from_string(MENU_UI, -1).get_object("menu")
        header.pack_end(Gtk.MenuButton(
            icon_name="open-menu-symbolic", menu_model=menu,
            primary=True, tooltip_text="Main Menu"))

        bar = Adw.ViewSwitcherBar(stack=self.stack)
        toolbar = Adw.ToolbarView(content=self.stack)
        toolbar.add_top_bar(header)
        toolbar.add_bottom_bar(bar)

        self.toasts = Adw.ToastOverlay(child=toolbar)
        self.set_content(self.toasts)

        # Swap the header's switcher for the bottom bar when narrow.
        bp = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 550sp"))
        bp.add_setter(bar, "reveal", True)
        bp.add_setter(switcher, "visible", False)
        self.add_breakpoint(bp)

        self.stack.connect("notify::visible-child-name", self._on_page)

    def _on_page(self, *_):
        if self.stack.get_visible_child_name() == "history":
            self.history_page.reload()

    def toast(self, message: str):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(message), timeout=6))

    def update(self, state, writable, preserve):
        self.battery_page.update(state, writable, preserve)


MENU_UI = """
<interface>
  <menu id="menu">
    <section>
      <item><attribute name="label">Preferences</attribute><attribute name="action">app.preferences</attribute></item>
      <item><attribute name="label">About XPS Battery</attribute><attribute name="action">app.about</attribute></item>
    </section>
    <section>
      <item><attribute name="label">Quit</attribute><attribute name="action">app.quit</attribute></item>
    </section>
  </menu>
</interface>
"""


class PreferencesDialog(Adw.PreferencesDialog):
    def __init__(self, app):
        super().__init__(title="Preferences")
        self.app = app
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(title="Top Bar")

        self.tray_row = Adw.SwitchRow(title="Show Icon in Top Bar")
        self.tray_row.set_active(app.settings.tray)
        self.tray_row.connect("notify::active", self._on_tray)
        group.add(self.tray_row)

        self.autostart_row = Adw.SwitchRow(title="Start at Login")
        self.autostart_row.set_active(app.autostart_enabled())
        self.autostart_row.connect("notify::active", self._on_autostart)
        group.add(self.autostart_row)

        page.add(group)
        self.add(page)
        self.refresh()

    def refresh(self):
        tray = self.app.settings.tray
        if not tray:
            sub = "Switch charge modes from the top bar; keeps running after the window closes"
        elif self.app.tray_host_present():
            sub = "Shown. Closing the window leaves it running; quit from its menu"
        else:
            sub = ("Waiting for the AppIndicator extension "
                   "(appindicatorsupport@rgcjonas.gmail.com)")
        self.tray_row.set_subtitle(sub)
        self.autostart_row.set_sensitive(tray)
        if self.app.autostart_usable():
            self.autostart_row.set_subtitle("Start in the background, showing only the icon")
        else:
            self.autostart_row.set_subtitle(
                "Needs xps-battery-gui installed (on your PATH, not just nix run)")

    def _on_tray(self, row, _pspec):
        self.app.set_tray(row.get_active())
        if not row.get_active():
            self.autostart_row.set_active(False)
        self.refresh()

    def _on_autostart(self, row, _pspec):
        self.app.set_autostart(row.get_active())
        self.refresh()


def show_error(window: Gtk.Window | None, error: BatteryError):
    if isinstance(window, MainWindow):
        window.toast(str(error))
