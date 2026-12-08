"""Render the window to a PNG (for the README), without a compositor.

Run under a headless Broadway server so nothing appears on screen:
bin/screenshots does this.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Graphene", "1.0")

from gi.repository import Adw, Gdk, GLib, Graphene, Gtk

SETTLE_MS = 1500


def background(dark: bool) -> Gdk.RGBA:
    # libadwaita's window_bg_color. The window draws it itself, outside the
    # content widget, so it has to be put back under the content.
    color = Gdk.RGBA()
    color.parse("#222226" if dark else "#fafafb")
    return color


def render(widget: Gtk.Widget, path: str, dark: bool) -> None:
    width, height = widget.get_width(), widget.get_height()
    paintable = Gtk.WidgetPaintable.new(widget)
    snapshot = Gtk.Snapshot.new()
    snapshot.append_color(background(dark), Graphene.Rect().init(0, 0, width, height))
    paintable.snapshot(snapshot, width, height)
    node = snapshot.to_node()
    if node is None:
        raise RuntimeError("nothing was drawn")
    bounds = Graphene.Rect().init(0, 0, width, height)
    texture = widget.get_native().get_renderer().render_texture(node, bounds)
    texture.save_to_png(path)


def take(app, path: str, page: str = "battery", history_range: str | None = None, *,
         dark: bool = True,
         size: tuple[int, int] = (720, 768), hover: float | None = 0.8) -> None:
    app.hold()
    if history_range:
        app.settings.history_range = history_range
    Adw.StyleManager.get_default().set_color_scheme(
        Adw.ColorScheme.FORCE_DARK if dark else Adw.ColorScheme.FORCE_LIGHT)
    app.present_window(page)
    window = app.window
    window.set_default_size(*size)
    # Set before the first frame: the headless display doesn't draw again.
    window.history_page.chart.hover_fraction = hover

    def finish():
        try:
            render(window.get_content(), path, dark)
            print(f"wrote {path}")
        finally:
            app.release()
            app.quit()
        return False

    GLib.timeout_add(SETTLE_MS, finish)
