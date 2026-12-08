import pytest

from xps_battery.history import (
    CHARGING,
    DISCHARGING,
    FULL,
    UNKNOWN,
    Point,
    clip,
    format_duration,
    from_upower,
    split_gaps,
    state_runs,
    summarize,
)


def test_from_upower_sorts_and_drops_bogus_zeros():
    entries = [(300, 80.0, DISCHARGING), (200, 0.0, UNKNOWN), (100, 81.0, DISCHARGING),
               (0, 50.0, CHARGING)]
    assert from_upower(entries) == [
        Point(100, 81.0, DISCHARGING),
        Point(300, 80.0, DISCHARGING),
    ]


def test_clip_pins_the_previous_point_to_the_start():
    points = [Point(0, 90, DISCHARGING), Point(50, 85, DISCHARGING), Point(150, 80, DISCHARGING)]
    assert clip(points, 100, 200) == [Point(100, 85, DISCHARGING), Point(150, 80, DISCHARGING)]
    assert clip(points, 300, 400) == [Point(300, 80, DISCHARGING)]
    assert clip([], 0, 10) == []


def test_split_gaps():
    points = [Point(t, 50) for t in (0, 10, 20, 500, 510)]
    runs = split_gaps(points, max_gap=60)
    assert [[p.time for p in run] for run in runs] == [[0, 10, 20], [500, 510]]


def test_state_runs_share_boundaries():
    points = [
        Point(0, 50, DISCHARGING),
        Point(10, 49, DISCHARGING),
        Point(20, 55, CHARGING),
        Point(30, 60, FULL),
        Point(40, 59, DISCHARGING),
    ]
    runs = state_runs(points)
    assert [(c, [p.time for p in run]) for c, run in runs] == [
        (False, [0, 10]),
        (True, [10, 20, 30]),
        (False, [30, 40]),
    ]


def test_summarize():
    charge = [
        Point(0, 90, DISCHARGING),
        Point(600, 80, DISCHARGING),  # 10 min on battery, -10%
        Point(1200, 70, DISCHARGING),  # 10 min on battery, -10%
        Point(1800, 85, CHARGING),  # 10 min charging, +15%
        Point(90000, 85, DISCHARGING),  # long gap: off, not counted
    ]
    rate = [
        Point(0, 6.0, DISCHARGING),
        Point(600, 10.0, DISCHARGING),
        Point(1800, 30.0, CHARGING),
    ]
    s = summarize(charge, rate, max_gap=3600)
    assert s.on_battery == 1200
    assert s.plugged_in == 600
    assert s.used == 20
    assert s.charged == 15
    assert s.average_discharge == pytest.approx(8.0)
    assert s.peak_discharge == 10.0
    assert s.average_charge == 30.0
    assert (s.lowest, s.highest) == (70, 90)


def test_summarize_empty():
    s = summarize([], [], max_gap=60)
    assert s.on_battery == 0
    assert s.average_discharge is None
    assert s.lowest is None


@pytest.mark.parametrize(("seconds", "text"), [
    (0, "0 min"), (59 * 60, "59 min"), (3600, "1 h"), (5400, "1 h 30 min"),
    (86400, "1 d"), (90000, "1 d 1 h"),
])
def test_format_duration(seconds, text):
    assert format_duration(seconds) == text
