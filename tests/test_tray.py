import shutil
import subprocess

import pytest
from gi.repository import Gio, GLib

from xps_battery.battery import BatteryState
from xps_battery.tray import (
    ITEM_PATH,
    MENU_PATH,
    Tray,
    build_menu,
    layout_variant,
    mode_icon,
)

STATE = BatteryState(
    mode="Custom",
    available_modes=("Trickle", "Fast", "Standard", "Adaptive", "Custom"),
    status="Discharging",
    capacity=72,
    start=55,
    end=85,
    voltage=15.0,
    current=0.5,
)


def noop(*_):
    pass


def menu(state=STATE, **kw):
    callbacks = {"set_mode": noop, "open_window": noop, "quit_app": noop, **kw}
    return build_menu(state, **callbacks)


def test_menu_items():
    items = menu()
    labels = [i.label for i in items if not i.separator]
    assert labels == [
        "72%, discharging at 7.5 W",
        "Standard", "ExpressCharge", "Adaptive", "Trickle", "Custom (55–85%)",
        "Open XPS Battery", "Quit",
    ]
    checked = [i.label for i in items if i.radio and i.checked]
    assert checked == ["Custom (55–85%)"]
    assert items[0].enabled is False


def test_menu_disables_modes_the_firmware_lacks():
    state = BatteryState("Standard", ("Standard", "Custom"), "Full", 100, 50, 80)
    enabled = {i.label: i.enabled for i in menu(state) if i.radio}
    assert enabled["Standard"] and enabled["Custom (50–80%)"]
    assert not enabled["ExpressCharge"]


def test_menu_without_battery():
    items = menu(None)
    assert items[0].label == "No battery found"
    assert not any(i.checked for i in items)


def test_menu_ids_are_unique_and_stable():
    a = [i.id for i in menu()]
    b = [i.id for i in menu(None)]
    assert a == b
    assert len(set(a)) == len(a)


def test_item_properties():
    items = menu()
    sep = next(i for i in items if i.separator)
    assert sep.properties() == {"type": GLib.Variant("s", "separator")}
    custom = next(i for i in items if i.label.startswith("Custom"))
    props = custom.properties()
    assert props["toggle-type"].unpack() == "radio"
    assert props["toggle-state"].unpack() == 1


def test_layout_variant_type_checks():
    variant = GLib.Variant("(u(ia{sv}av))", (1, layout_variant(menu())))
    _revision, (root_id, root_props, children) = variant.unpack()
    assert root_id == 0
    assert root_props["children-display"] == "submenu"
    assert len(children) == len(menu())


def test_mode_icon():
    assert mode_icon("Fast") == "xps-battery-fast-symbolic"
    assert mode_icon(None) == "xps-battery-unknown-symbolic"


# -- over a private D-Bus ---------------------------------------------------

BUS_CONFIG = """<busconfig>
  <type>session</type>
  <listen>unix:dir={dir}</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
    <allow own="*"/>
  </policy>
</busconfig>
"""


@pytest.fixture
def bus(tmp_path):
    """Two connections to a private dbus-daemon. (Not Gio.TestDBus: disposing
    it waits for GTK's session bus connection to be finalized, which it never
    is once the widget tests have initialized GTK.)"""
    if not shutil.which("dbus-daemon"):
        pytest.skip("needs dbus-daemon")
    config = tmp_path / "bus.conf"
    config.write_text(BUS_CONFIG.format(dir=tmp_path))
    daemon = subprocess.Popen(
        ["dbus-daemon", f"--config-file={config}", "--nofork", "--print-address=1"],
        stdout=subprocess.PIPE, text=True)
    address = daemon.stdout.readline().strip()
    flags = (Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
             | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION)
    server = Gio.DBusConnection.new_for_address_sync(address, flags, None, None)
    client = Gio.DBusConnection.new_for_address_sync(address, flags, None, None)
    yield server, client
    client.close_sync(None)
    server.close_sync(None)
    daemon.terminate()
    daemon.wait()


def call(client, server, path, iface, method, args, reply):
    """Call the tray from another connection, spinning the main loop so the
    server side can answer."""
    loop = GLib.MainLoop()
    result = {}

    def done(conn, res):
        try:
            result["value"] = conn.call_finish(res)
        except GLib.Error as e:
            result["error"] = e
        loop.quit()

    client.call(server.get_unique_name(), path, iface, method, args,
                GLib.VariantType(reply) if reply else None,
                Gio.DBusCallFlags.NONE, 5000, None, done)
    GLib.timeout_add(5000, loop.quit)
    loop.run()
    if "error" in result:
        raise result["error"]
    return result.get("value")


def flush():
    ctx = GLib.MainContext.default()
    while ctx.pending():
        ctx.iteration(False)


def test_tray_over_dbus(bus):
    server, client = bus
    clicked = []
    tray = Tray(server, icon_theme_path="/icons",
                set_mode=clicked.append, open_window=lambda: clicked.append("open"),
                quit_app=noop)
    tray.update(STATE)
    tray.show()
    try:
        (icon,) = call(client, server, ITEM_PATH, "org.freedesktop.DBus.Properties", "Get",
                       GLib.Variant("(ss)", ("org.kde.StatusNotifierItem", "IconName")),
                       "(v)").unpack()
        assert icon == "xps-battery-custom-symbolic"

        revision, layout = call(client, server, MENU_PATH, "com.canonical.dbusmenu",
                                "GetLayout", GLib.Variant("(iias)", (0, -1, [])),
                                "(u(ia{sv}av))").unpack()
        labels = [child[1].get("label") for child in layout[2]]
        assert "Trickle" in labels

        trickle = next(c[0] for c in layout[2] if c[1].get("label") == "Trickle")
        call(client, server, MENU_PATH, "com.canonical.dbusmenu", "Event",
             GLib.Variant("(isvu)", (trickle, "clicked", GLib.Variant("i", 0), 0)), None)
        call(client, server, ITEM_PATH, "org.kde.StatusNotifierItem", "Activate",
             GLib.Variant("(ii)", (0, 0)), None)
        flush()
        assert clicked == ["open", "Trickle"] or clicked == ["Trickle", "open"]

        tray.update(BatteryState("Fast", STATE.available_modes, "Charging", 73, 55, 85))
        assert tray.revision == revision + 1
    finally:
        tray.hide()
    assert not tray.shown
