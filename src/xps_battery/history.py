"""Charge and power history, as recorded by UPower.

UPower logs the battery's charge level and charge/discharge rate as they
change, keeping about a week of it in /var/lib/upower. These helpers turn its
GetHistory replies into points and summaries; nothing here touches D-Bus.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise

# UPower device states
UNKNOWN, CHARGING, DISCHARGING, EMPTY, FULL, PENDING_CHARGE, PENDING_DISCHARGE = range(7)
CHARGING_STATES = {CHARGING, FULL, PENDING_CHARGE}
DISCHARGING_STATES = {DISCHARGING, EMPTY, PENDING_DISCHARGE}


@dataclass(frozen=True)
class Range:
    key: str
    label: str
    seconds: int
    resolution: int  # points to ask UPower for


RANGES = (
    Range("hour", "Hour", 3600, 120),
    Range("6h", "6 Hours", 6 * 3600, 240),
    Range("day", "Day", 24 * 3600, 360),
    Range("week", "Week", 7 * 24 * 3600, 500),
)
RANGES_BY_KEY = {r.key: r for r in RANGES}
DEFAULT_RANGE = "day"


@dataclass(frozen=True)
class Point:
    time: float  # unix seconds
    value: float  # percent for charge, watts for rate
    state: int = UNKNOWN

    @property
    def charging(self) -> bool:
        return self.state in CHARGING_STATES

    @property
    def discharging(self) -> bool:
        return self.state in DISCHARGING_STATES


def from_upower(entries) -> list[Point]:
    """Convert GetHistory's a(udu), newest first, into points oldest first.

    UPower sometimes logs a 0 with an unknown state around boot or shutdown;
    those aren't readings, so they're dropped.
    """
    points = [
        Point(float(t), float(v), int(s))
        for t, v, s in entries
        if t and not (s == UNKNOWN and v == 0)
    ]
    points.sort(key=lambda p: p.time)
    return points


def clip(points: list[Point], start: float, end: float) -> list[Point]:
    """Points within [start, end], plus the last point before start pinned to
    start so a line can begin at the left edge."""
    inside = [p for p in points if start <= p.time <= end]
    before = [p for p in points if p.time < start]
    if before:
        last = before[-1]
        inside.insert(0, Point(start, last.value, last.state))
    return inside


def split_gaps(points: list[Point], max_gap: float) -> list[list[Point]]:
    """Split where consecutive points are more than max_gap seconds apart
    (the laptop was off or asleep), so lines don't bridge the gap."""
    runs: list[list[Point]] = []
    for p in points:
        if runs and p.time - runs[-1][-1].time <= max_gap:
            runs[-1].append(p)
        else:
            runs.append([p])
    return runs


def state_runs(points: list[Point]) -> list[tuple[bool, list[Point]]]:
    """Group consecutive points by whether the battery was charging.

    Neighbouring runs share their boundary point, so drawn segments join up.
    A point's state describes the interval that ends at it.
    """
    runs: list[tuple[bool, list[Point]]] = []
    for p in points:
        charging = p.charging
        if runs and runs[-1][0] == charging:
            runs[-1][1].append(p)
        elif runs:
            runs.append((charging, [runs[-1][1][-1], p]))
        else:
            runs.append((charging, [p]))
    return runs


@dataclass(frozen=True)
class Summary:
    on_battery: float = 0  # seconds
    plugged_in: float = 0  # seconds
    average_discharge: float | None = None  # watts
    peak_discharge: float | None = None  # watts
    average_charge: float | None = None  # watts
    lowest: float | None = None  # percent
    highest: float | None = None  # percent
    used: float = 0  # percent drained, summed
    charged: float = 0  # percent gained, summed


def summarize(charge: list[Point], rate: list[Point], max_gap: float) -> Summary:
    """Totals for a window of history. Intervals longer than max_gap are
    treated as time off and left out of the on battery / plugged in times."""
    on_battery = plugged_in = used = charged = 0.0
    for a, b in pairwise(charge):
        dt = b.time - a.time
        delta = b.value - a.value
        if delta < 0:
            used -= delta
        else:
            charged += delta
        if dt > max_gap:
            continue
        if b.discharging:
            on_battery += dt
        elif b.charging:
            plugged_in += dt

    discharge = [p.value for p in rate if p.discharging and p.value > 0]
    charge_w = [p.value for p in rate if p.state == CHARGING and p.value > 0]
    levels = [p.value for p in charge]
    return Summary(
        on_battery=on_battery,
        plugged_in=plugged_in,
        average_discharge=sum(discharge) / len(discharge) if discharge else None,
        peak_discharge=max(discharge) if discharge else None,
        average_charge=sum(charge_w) / len(charge_w) if charge_w else None,
        lowest=min(levels) if levels else None,
        highest=max(levels) if levels else None,
        used=used,
        charged=charged,
    )


def format_duration(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} h {minutes} min" if minutes else f"{hours} h"
    days, hours = divmod(hours, 24)
    return f"{days} d {hours} h" if hours else f"{days} d"
