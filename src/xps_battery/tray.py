"""Top bar icon: a StatusNotifierItem with a com.canonical.dbusmenu menu.

GNOME shows these through the AppIndicator extension
(appindicatorsupport@rgcjonas.gmail.com). The item lives on the app's own
session bus connection, so it needs no GTK3 or libappindicator, which can't
share a process with GTK4.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from gi.repository import Gio, GLib

from .battery import MODES, BatteryState

ITEM_PATH = "/StatusNotifierItem"
MENU_PATH = "/StatusNotifierItem/Menu"
WATCHER_NAME = "org.kde.StatusNotifierWatcher"
WATCHER_PATH = "/StatusNotifierWatcher"

ITEM_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="i" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconThemePath" type="s" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <method name="ContextMenu"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
    <method name="Activate"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
    <method name="SecondaryActivate"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
    <method name="Scroll"><arg name="delta" type="i" direction="in"/><arg name="orientation" type="s" direction="in"/></method>
    <signal name="NewTitle"/>
    <signal name="NewIcon"/>
    <signal name="NewToolTip"/>
    <signal name="NewStatus"><arg name="status" type="s"/></signal>
  </interface>
</node>
"""

MENU_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg name="parentId" type="i" direction="in"/>
      <arg name="recursionDepth" type="i" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="revision" type="u" direction="out"/>
      <arg name="layout" type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="properties" type="a(ia{sv})" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg name="id" type="i" direction="in"/>
      <arg name="name" type="s" direction="in"/>
      <arg name="value" type="v" direction="out"/>
    </method>
    <method name="Event">
      <arg name="id" type="i" direction="in"/>
      <arg name="eventId" type="s" direction="in"/>
      <arg name="data" type="v" direction="in"/>
      <arg name="timestamp" type="u" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg name="events" type="a(isvu)" direction="in"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>
    <method name="AboutToShow">
      <arg name="id" type="i" direction="in"/>
      <arg name="needUpdate" type="b" direction="out"/>
    </method>
    <method name="AboutToShowGroup">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="updatesNeeded" type="ai" direction="out"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>
    <signal name="ItemsPropertiesUpdated">
      <arg name="updatedProps" type="a(ia{sv})"/>
      <arg name="removedProps" type="a(ias)"/>
    </signal>
    <signal name="LayoutUpdated">
      <arg name="revision" type="u"/>
      <arg name="parent" type="i"/>
    </signal>
    <signal name="ItemActivationRequested">
      <arg name="id" type="i"/>
      <arg name="timestamp" type="u"/>
    </signal>
  </interface>
</node>
"""


@dataclass
class MenuItem:
    id: int
    label: str = ""
    separator: bool = False
    radio: bool = False
    checked: bool = False
    enabled: bool = True
    on_click: Callable[[], None] | None = field(default=None, compare=False, repr=False)

    def properties(self) -> dict[str, GLib.Variant]:
        if self.separator:
            return {"type": GLib.Variant("s", "separator")}
        props = {
            "label": GLib.Variant("s", self.label),
            "enabled": GLib.Variant("b", self.enabled),
        }
        if self.radio:
            props["toggle-type"] = GLib.Variant("s", "radio")
            props["toggle-state"] = GLib.Variant("i", 1 if self.checked else 0)
        return props


def mode_icon(mode: str | None) -> str:
    return f"xps-battery-{(mode or 'unknown').lower()}-symbolic"


def build_menu(
    state: BatteryState | None,
    *,
    set_mode: Callable[[str], None],
    open_window: Callable[[], None],
    quit_app: Callable[[], None],
) -> list[MenuItem]:
    """The menu's items, top to bottom. Ids are stable across rebuilds."""
    items = [
        MenuItem(1, state.summary() if state else "No battery found", enabled=False),
        MenuItem(2, separator=True),
    ]
    available = state.available_modes if state else ()
    for i, mode in enumerate(MODES):
        label = mode.title
        if mode.name == "Custom" and state and state.start is not None:
            label = f"Custom ({state.start}–{state.end}%)"
        items.append(MenuItem(
            10 + i, label, radio=True,
            checked=bool(state and state.mode == mode.name),
            enabled=mode.name in available,
            on_click=lambda name=mode.name: set_mode(name),
        ))
    items += [
        MenuItem(20, separator=True),
        MenuItem(21, "Open XPS Battery", on_click=open_window),
        MenuItem(22, "Quit", on_click=quit_app),
    ]
    return items


def layout_variant(items: list[MenuItem]) -> tuple:
    """The (ia{sv}av) layout for GetLayout: a root (id 0) holding the items."""
    children = [
        GLib.Variant("(ia{sv}av)", (item.id, item.properties(), [])) for item in items
    ]
    root = {"children-display": GLib.Variant("s", "submenu")}
    return (0, root, children)


class Tray:
    """Exports the item and menu on `connection` while shown."""

    def __init__(
        self,
        connection: Gio.DBusConnection,
        *,
        icon_theme_path: str,
        set_mode: Callable[[str], None],
        open_window: Callable[[], None],
        quit_app: Callable[[], None],
        on_host_changed: Callable[[bool], None] | None = None,
    ):
        self.connection = connection
        self.icon_theme_path = icon_theme_path
        self.callbacks = {"set_mode": set_mode, "open_window": open_window, "quit_app": quit_app}
        self.on_host_changed = on_host_changed
        self.state: BatteryState | None = None
        self.items = build_menu(None, **self.callbacks)
        self.revision = 1
        self.host_present = False
        self._registrations: list[int] = []
        self._watch_id = 0

    # -- lifecycle --------------------------------------------------------

    @property
    def shown(self) -> bool:
        return bool(self._registrations)

    def show(self) -> None:
        if self.shown:
            return
        item_info = Gio.DBusNodeInfo.new_for_xml(ITEM_XML).interfaces[0]
        menu_info = Gio.DBusNodeInfo.new_for_xml(MENU_XML).interfaces[0]
        self._registrations = [
            self.connection.register_object(
                ITEM_PATH, item_info, self._item_call, self._item_get, None),
            self.connection.register_object(
                MENU_PATH, menu_info, self._menu_call, self._menu_get, None),
        ]
        # The watcher is the AppIndicator extension; register whenever it
        # (re)appears, e.g. after the extension is turned off and on.
        self._watch_id = Gio.bus_watch_name_on_connection(
            self.connection, WATCHER_NAME, Gio.BusNameWatcherFlags.NONE,
            self._watcher_appeared, self._watcher_vanished,
        )

    def hide(self) -> None:
        if self._watch_id:
            Gio.bus_unwatch_name(self._watch_id)
            self._watch_id = 0
        for reg in self._registrations:
            self.connection.unregister_object(reg)
        self._registrations = []
        self._set_host(False)

    def _watcher_appeared(self, connection, name, owner):
        connection.call(
            WATCHER_NAME, WATCHER_PATH, WATCHER_NAME, "RegisterStatusNotifierItem",
            GLib.Variant("(s)", (ITEM_PATH,)), None, Gio.DBusCallFlags.NONE, -1, None,
            self._registered,
        )

    def _registered(self, connection, result):
        try:
            connection.call_finish(result)
            self._set_host(True)
        except GLib.Error:
            self._set_host(False)

    def _watcher_vanished(self, connection, name):
        self._set_host(False)

    def _set_host(self, present: bool) -> None:
        if present != self.host_present:
            self.host_present = present
            if self.on_host_changed:
                self.on_host_changed(present)

    # -- state ------------------------------------------------------------

    def update(self, state: BatteryState | None) -> None:
        old = self.state
        self.state = state
        self.items = build_menu(state, **self.callbacks)
        if not self.shown:
            return
        self.revision += 1
        self._emit(MENU_PATH, "com.canonical.dbusmenu", "LayoutUpdated",
                   GLib.Variant("(ui)", (self.revision, 0)))
        if old is None or state is None or old.mode != state.mode:
            self._emit(ITEM_PATH, "org.kde.StatusNotifierItem", "NewIcon", None)
        self._emit(ITEM_PATH, "org.kde.StatusNotifierItem", "NewToolTip", None)

    def _emit(self, path, iface, signal, args):
        try:
            self.connection.emit_signal(None, path, iface, signal, args)
        except GLib.Error:
            pass

    def tooltip(self) -> tuple[str, str]:
        if not self.state:
            return "XPS Battery", "No battery found"
        return f"Charge mode: {self.state.mode_label()}", self.state.summary()

    # -- org.kde.StatusNotifierItem ---------------------------------------

    def _item_get(self, connection, sender, path, iface, prop):
        mode = self.state.mode if self.state else None
        title, body = self.tooltip()
        values = {
            "Category": GLib.Variant("s", "Hardware"),
            "Id": GLib.Variant("s", "xps-battery"),
            "Title": GLib.Variant("s", "XPS Battery"),
            "Status": GLib.Variant("s", "Active"),
            "WindowId": GLib.Variant("i", 0),
            "IconName": GLib.Variant("s", mode_icon(mode)),
            "IconThemePath": GLib.Variant("s", self.icon_theme_path),
            "ToolTip": GLib.Variant("(sa(iiay)ss)", (mode_icon(mode), [], title, body)),
            "ItemIsMenu": GLib.Variant("b", True),
            "Menu": GLib.Variant("o", MENU_PATH),
        }
        return values.get(prop)

    def _item_call(self, connection, sender, path, iface, method, params, invocation):
        if method in ("Activate", "SecondaryActivate"):
            self.callbacks["open_window"]()
        invocation.return_value(None)

    # -- com.canonical.dbusmenu -------------------------------------------

    def _menu_get(self, connection, sender, path, iface, prop):
        values = {
            "Version": GLib.Variant("u", 3),
            "TextDirection": GLib.Variant("s", "ltr"),
            "Status": GLib.Variant("s", "normal"),
            "IconThemePath": GLib.Variant("as", [self.icon_theme_path]),
        }
        return values.get(prop)

    def _find(self, item_id: int) -> MenuItem | None:
        return next((i for i in self.items if i.id == item_id), None)

    def _menu_call(self, connection, sender, path, iface, method, params, invocation):
        args = params.unpack()
        if method == "GetLayout":
            invocation.return_value(GLib.Variant(
                "(u(ia{sv}av))", (self.revision, layout_variant(self.items))))
        elif method == "GetGroupProperties":
            ids, _names = args
            wanted = [i for i in self.items if not ids or i.id in ids]
            invocation.return_value(GLib.Variant(
                "(a(ia{sv}))", ([(i.id, i.properties()) for i in wanted],)))
        elif method == "GetProperty":
            item_id, name = args
            item = self._find(item_id)
            value = item.properties().get(name) if item else None
            invocation.return_value(GLib.Variant("(v)", (value or GLib.Variant("s", ""),)))
        elif method == "Event":
            item_id, event, _data, _ts = args
            self._event(item_id, event)
            invocation.return_value(None)
        elif method == "EventGroup":
            (events,) = args
            errors = []
            for item_id, event, _data, _ts in events:
                if self._find(item_id) is None:
                    errors.append(item_id)
                else:
                    self._event(item_id, event)
            invocation.return_value(GLib.Variant("(ai)", (errors,)))
        elif method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
        elif method == "AboutToShowGroup":
            invocation.return_value(GLib.Variant("(aiai)", ([], [])))
        else:
            invocation.return_dbus_error(
                "org.freedesktop.DBus.Error.UnknownMethod", f"No method {method}")

    def _event(self, item_id: int, event: str) -> None:
        item = self._find(item_id)
        if event == "clicked" and item and item.enabled and item.on_click:
            # Let the menu close before doing anything slow.
            GLib.idle_add(lambda: item.on_click() and False)
