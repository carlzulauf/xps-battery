"""A cairo chart of charge level (left axis) and power (right axis) over time."""

from __future__ import annotations

import bisect
import math
import time
from datetime import datetime

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("PangoCairo", "1.0")

from gi.repository import Adw, Gtk, Pango, PangoCairo

from .history import Point, clip, split_gaps, state_runs

# Adwaita palette
GREEN = {False: (0.15, 0.64, 0.41), True: (0.18, 0.76, 0.49)}  # green 5 / green 4
ORANGE = {False: (0.90, 0.38, 0.0), True: (1.0, 0.47, 0.0)}  # orange 4 / orange 3

MARGIN_LEFT, MARGIN_RIGHT, MARGIN_TOP, MARGIN_BOTTOM = 44, 48, 14, 28


def nice_ceiling(value: float) -> float:
    """Round a power axis maximum up to a readable number."""
    for step in (5, 10, 15, 20, 30, 40, 50, 60, 80, 100, 150, 200):
        if value <= step:
            return step
    return math.ceil(value / 100) * 100


def time_ticks(start: float, end: float) -> tuple[list[float], str]:
    """Tick times between start and end, aligned to local clock boundaries,
    and the strftime format for their labels."""
    span = end - start
    if span <= 2 * 3600:
        step, fmt = 15 * 60, "%H:%M"
    elif span <= 8 * 3600:
        step, fmt = 3600, "%H:%M"
    elif span <= 36 * 3600:
        step, fmt = 4 * 3600, "%H:%M"
    else:
        step, fmt = 24 * 3600, "%a"
    offset = datetime.fromtimestamp(start).astimezone().utcoffset().total_seconds()
    first = math.ceil((start + offset) / step) * step - offset
    ticks = []
    t = first
    while t <= end:
        ticks.append(t)
        t += step
    return ticks, fmt


def value_at(points: list[Point], t: float, interpolate: bool) -> Point | None:
    if not points or t < points[0].time or t > points[-1].time:
        return None
    times = [p.time for p in points]
    i = bisect.bisect_right(times, t)
    if i >= len(points):
        return points[-1]
    a, b = points[i - 1], points[i]
    if not interpolate or b.time == a.time:
        return a
    f = (t - a.time) / (b.time - a.time)
    return Point(t, a.value + f * (b.value - a.value), b.state)


class HistoryChart(Gtk.DrawingArea):
    def __init__(self):
        super().__init__()
        self.set_content_height(260)
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_draw_func(self._draw)
        self.charge: list[Point] = []
        self.rate: list[Point] = []
        self.start = self.end = 0.0
        self.max_gap = 1800.0
        self.hover_x: float | None = None
        # A fixed hover position (0-1 across the plot), for screenshots.
        self.hover_fraction: float | None = None

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_motion)
        motion.connect("leave", self._on_leave)
        self.add_controller(motion)

        style = Adw.StyleManager.get_default()
        style.connect("notify::dark", lambda *_: self.queue_draw())
        style.connect("notify::accent-color", lambda *_: self.queue_draw())

    def set_data(self, charge: list[Point], rate: list[Point], seconds: float,
                 now: float | None = None) -> None:
        self.end = now or time.time()
        self.start = self.end - seconds
        # Gaps longer than this are the laptop being off or asleep.
        self.max_gap = max(seconds / 40, 20 * 60)
        self.charge = clip(charge, self.start, self.end)
        self.rate = clip(rate, self.start, self.end)
        self.queue_draw()

    # -- input ------------------------------------------------------------

    def _on_motion(self, controller, x, y):
        self.hover_x = x
        self.queue_draw()

    def _on_leave(self, controller):
        self.hover_x = None
        self.queue_draw()

    # -- drawing ----------------------------------------------------------

    def _draw(self, area, cr, width, height):
        style = Adw.StyleManager.get_default()
        dark = style.get_dark()
        fg = self.get_color()
        accent = style.get_accent_color_rgba()
        blue = (accent.red, accent.green, accent.blue)

        x0, x1 = MARGIN_LEFT, width - MARGIN_RIGHT
        y0, y1 = MARGIN_TOP, height - MARGIN_BOTTOM
        if x1 <= x0 or y1 <= y0 or self.end <= self.start:
            return

        def tx(t):
            return x0 + (t - self.start) / (self.end - self.start) * (x1 - x0)

        def ty(pct):
            return y1 - pct / 100 * (y1 - y0)

        rates = [p.value for p in self.rate]
        rate_max = nice_ceiling(max(rates) * 1.1) if rates and max(rates) > 0 else 20

        def tyr(w):
            return y1 - w / rate_max * (y1 - y0)

        layout = PangoCairo.create_layout(cr)
        layout.set_font_description(Pango.FontDescription.from_string("Sans 8"))

        def text(s, x, y, align="left", alpha=0.6):
            layout.set_text(s, -1)
            w, h = layout.get_pixel_size()
            if align == "right":
                x -= w
            elif align == "center":
                x -= w / 2
            cr.set_source_rgba(fg.red, fg.green, fg.blue, alpha)
            cr.move_to(x, y - h / 2)
            PangoCairo.show_layout(cr, layout)
            return w, h

        # grid and axes
        cr.set_line_width(1)
        for pct in (0, 25, 50, 75, 100):
            y = round(ty(pct)) + 0.5
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.10 if pct else 0.25)
            cr.move_to(x0, y)
            cr.line_to(x1, y)
            cr.stroke()
            text(f"{pct}%", x0 - 6, y, "right")
            text(f"{rate_max * pct / 100:g} W", x1 + 6, y)
        ticks, fmt = time_ticks(self.start, self.end)
        for t in ticks:
            x = round(tx(t)) + 0.5
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.10)
            cr.move_to(x, y0)
            cr.line_to(x, y1)
            cr.stroke()
            text(datetime.fromtimestamp(t).strftime(fmt), x, y1 + 14, "center")

        if not self.charge and not self.rate:
            text("No history from UPower yet", (x0 + x1) / 2, (y0 + y1) / 2, "center", 0.5)
            return

        cr.save()
        cr.rectangle(x0, y0 - 2, x1 - x0, y1 - y0 + 4)
        cr.clip()

        # power, behind the charge level
        cr.set_line_width(1.25)
        r, g, b = ORANGE[dark]
        for run in split_gaps(self.rate, self.max_gap):
            if len(run) < 2:
                continue
            cr.move_to(tx(run[0].time), tyr(run[0].value))
            for p in run[1:]:
                cr.line_to(tx(p.time), tyr(p.value))
            cr.set_source_rgba(r, g, b, 0.75)
            cr.stroke()

        # charge level, filled, colored by charging/discharging
        for charging, run in state_runs(self.charge):
            if len(run) < 2:
                continue
            r, g, b = GREEN[dark] if charging else blue
            cr.move_to(tx(run[0].time), y1)
            for p in run:
                cr.line_to(tx(p.time), ty(p.value))
            cr.line_to(tx(run[-1].time), y1)
            cr.close_path()
            cr.set_source_rgba(r, g, b, 0.22)
            cr.fill()
            cr.move_to(tx(run[0].time), ty(run[0].value))
            for p in run[1:]:
                cr.line_to(tx(p.time), ty(p.value))
            cr.set_source_rgba(r, g, b, 1)
            cr.set_line_width(2)
            cr.set_line_join(1)  # round
            cr.stroke()
        cr.restore()

        if self.hover_x is None and self.hover_fraction is not None:
            self.hover_x = x0 + self.hover_fraction * (x1 - x0)
        if self.hover_x is not None and x0 <= self.hover_x <= x1:
            self._draw_hover(cr, layout, fg, blue, dark, tx, ty, tyr, x0, x1, y0, y1)

    def _draw_hover(self, cr, layout, fg, blue, dark, tx, ty, tyr, x0, x1, y0, y1):
        t = self.start + (self.hover_x - x0) / (x1 - x0) * (self.end - self.start)
        charge = value_at(self.charge, t, interpolate=True)
        rate = value_at(self.rate, t, interpolate=False)
        if rate and t - rate.time > self.max_gap:
            rate = None
        if not charge and not rate:
            return

        x = round(self.hover_x) + 0.5
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.4)
        cr.set_line_width(1)
        cr.move_to(x, y0)
        cr.line_to(x, y1)
        cr.stroke()

        parts = [datetime.fromtimestamp(t).strftime("%a %H:%M")]
        if charge:
            color = GREEN[dark] if charge.charging else blue
            cr.set_source_rgb(*color)
            cr.arc(x, ty(charge.value), 4, 0, 2 * math.pi)
            cr.fill()
            parts.append(f"{charge.value:.0f}%")
            parts.append("charging" if charge.charging else "on battery")
        if rate:
            cr.set_source_rgb(*ORANGE[dark])
            cr.arc(x, tyr(rate.value), 3, 0, 2 * math.pi)
            cr.fill()
            parts.append(f"{rate.value:.1f} W")

        layout.set_text("  ·  ".join(parts), -1)
        w, h = layout.get_pixel_size()
        bx = min(max(x - w / 2 - 8, x0), x1 - w - 16)
        by = y0
        bg = 0.2 if dark else 0.98
        cr.set_source_rgba(bg, bg, bg, 0.92)
        _rounded(cr, bx, by, w + 16, h + 8, 6)
        cr.fill()
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.9)
        cr.move_to(bx + 8, by + 4)
        PangoCairo.show_layout(cr, layout)


def _rounded(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()
