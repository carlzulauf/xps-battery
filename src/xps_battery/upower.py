"""UPower over D-Bus: battery history and GNOME's Preserve Battery Health flag."""

from __future__ import annotations

from gi.repository import Gio, GLib

from .history import Point, from_upower

BUS_NAME = "org.freedesktop.UPower"
UPOWER_PATH = "/org/freedesktop/UPower"
DEVICE_IFACE = "org.freedesktop.UPower.Device"
TIMEOUT_MS = 3000
TYPE_BATTERY = 2


class UPower:
    def __init__(self, battery_name: str = "BAT0", bus: Gio.DBusConnection | None = None):
        self.battery_name = battery_name
        try:
            self.bus = bus or Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error:
            self.bus = None
        self._path: str | None = None

    @property
    def available(self) -> bool:
        return self.device_path is not None

    @property
    def device_path(self) -> str | None:
        if self._path is None and self.bus is not None:
            self._path = self._find_device()
        return self._path

    def _call(self, path, iface, method, args=None, reply=None):
        if self.bus is None:
            raise GLib.Error("no system bus")
        return self.bus.call_sync(
            BUS_NAME, path, iface, method, args,
            GLib.VariantType(reply) if reply else None,
            Gio.DBusCallFlags.NONE, TIMEOUT_MS, None,
        )

    def _find_device(self) -> str | None:
        try:
            (paths,) = self._call(
                UPOWER_PATH, "org.freedesktop.UPower", "EnumerateDevices", None, "(ao)"
            ).unpack()
        except GLib.Error:
            return None
        for path in paths:
            if self._get(path, "NativePath") == self.battery_name:
                return path
        for path in paths:
            if self._get(path, "Type") == TYPE_BATTERY and self._get(path, "PowerSupply"):
                return path
        return None

    def _get(self, path: str, prop: str):
        try:
            (value,) = self._call(
                path, "org.freedesktop.DBus.Properties", "Get",
                GLib.Variant("(ss)", (DEVICE_IFACE, prop)), "(v)",
            ).unpack()
            return value
        except GLib.Error:
            return None

    def history(self, kind: str, timespan: int, resolution: int) -> list[Point]:
        """kind is "charge" (percent) or "rate" (watts)."""
        if not self.device_path:
            return []
        try:
            (entries,) = self._call(
                self.device_path, DEVICE_IFACE, "GetHistory",
                GLib.Variant("(suu)", (kind, timespan, resolution)), "(a(udu))",
            ).unpack()
        except GLib.Error:
            return []
        return from_upower(entries)

    def preserve_supported(self) -> bool:
        return bool(self.device_path and self._get(self.device_path, "ChargeThresholdSupported"))

    def preserve_enabled(self) -> bool:
        """GNOME's "Preserve Battery Health": while on, UPower puts the battery
        back in Custom mode with its own limits at every boot."""
        return bool(self.device_path and self._get(self.device_path, "ChargeThresholdEnabled"))

    def set_preserve(self, enabled: bool) -> None:
        """Raises GLib.Error if polkit says no."""
        if not self.device_path:
            raise GLib.Error("UPower has no battery device")
        self.bus.call_sync(
            BUS_NAME, self.device_path, DEVICE_IFACE, "EnableChargeThreshold",
            GLib.Variant("(b)", (enabled,)), None,
            Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION, 60_000, None,
        )
