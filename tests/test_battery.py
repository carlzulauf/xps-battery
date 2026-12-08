import os

import pytest

from xps_battery.battery import (
    MODES,
    BatteryError,
    BatteryState,
    PermissionProblem,
    parse_charge_types,
    threshold_writes,
    validate_custom,
)

from .conftest import FakeDellBattery, make_sysfs


def test_parse_charge_types():
    assert parse_charge_types("Trickle Fast [Standard] Adaptive Custom") == (
        "Standard", ("Trickle", "Fast", "Standard", "Adaptive", "Custom"))
    assert parse_charge_types("Standard Custom") == (None, ("Standard", "Custom"))
    assert parse_charge_types("") == (None, ())


def test_modes_cover_the_cli_subcommands():
    assert [m.cli for m in MODES] == ["max", "turbo", "adaptive", "trickle", "custom"]
    assert [m.name for m in MODES] == ["Standard", "Fast", "Adaptive", "Trickle", "Custom"]


def test_read(battery):
    state = battery.read()
    assert battery.present()
    assert state.mode == "Standard"
    assert state.available_modes == ("Trickle", "Fast", "Standard", "Adaptive", "Custom")
    assert state.capacity == 81
    assert (state.start, state.end) == (50, 80)
    assert state.cycles == 267
    assert state.temperature == pytest.approx(34.0)
    assert state.watts == pytest.approx(15.8 * 0.48)
    assert state.health_percent == pytest.approx(97.1, abs=0.05)
    assert state.chargers == ()
    assert state.plugged_in is False
    assert state.summary() == "81%, discharging at 7.6 W"
    assert state.mode_label() == "Standard"


def test_read_with_charger(tmp_path):
    root = make_sysfs(tmp_path / "psy", {"status": "Charging"}, chargers=[(20, 3.25)])
    state = FakeDellBattery(root).read()
    assert len(state.chargers) == 1
    assert state.chargers[0].watts == pytest.approx(65)
    assert state.plugged_in


def test_read_tolerates_missing_files(tmp_path):
    root = make_sysfs(tmp_path / "psy", {"temp": None, "cycle_count": None,
                                         "charge_full_design": None})
    state = FakeDellBattery(root).read()
    assert state.temperature is None
    assert state.cycles is None
    assert state.health_percent is None


def test_missing_battery(tmp_path):
    assert not FakeDellBattery(tmp_path).present()


def test_summary_when_full():
    state = BatteryState("Custom", ("Custom",), "Not charging", 80, 50, 80)
    assert state.summary() == "80%, not charging"
    assert state.mode_label() == "Custom (50–80%)"


def test_set_mode(battery):
    battery.set_mode("Fast")
    assert battery.current_mode() == "Fast"
    assert battery.writes == [("charge_types", "Fast")]


def test_set_mode_unknown(battery):
    with pytest.raises(BatteryError, match="Unknown mode"):
        battery.set_mode("Ludicrous")


def test_set_mode_refused(sysfs):
    battery = FakeDellBattery(sysfs, refuse={"Trickle"})
    with pytest.raises(BatteryError, match="refused Trickle mode; still in Standard"):
        battery.set_mode("Trickle")


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write read-only files")
def test_set_mode_without_permission(battery):
    (battery.path / "charge_types").chmod(0o444)
    assert not battery.writable()
    with pytest.raises(PermissionProblem, match="programs.xps-battery"):
        battery.set_mode("Fast")


@pytest.mark.parametrize(("start", "end"), [(49, 80), (96, 100), (60, 54), (60, 101), (70, 74)])
def test_validate_custom_rejects(start, end):
    with pytest.raises(ValueError):
        validate_custom(start, end)


@pytest.mark.parametrize(("start", "end"), [(50, 55), (95, 100), (60, 80)])
def test_validate_custom_accepts(start, end):
    validate_custom(start, end)


def test_threshold_writes_order():
    # New start fits under the old end: start first.
    assert threshold_writes(80, 60, 90) == [("start", 60), ("end", 90)]
    # New start would collide with the old end: raise the end first.
    assert threshold_writes(60, 70, 90) == [("end", 90), ("start", 70)]


@pytest.mark.parametrize("initial", [(50, 55), (50, 100), (70, 80), (90, 95)])
@pytest.mark.parametrize("target", [(50, 55), (55, 60), (75, 80), (90, 95), (95, 100), (50, 100)])
def test_set_custom_lands_exactly(tmp_path, initial, target):
    """Whatever the starting limits, the driver's clamping never shifts the
    values we asked for."""
    root = make_sysfs(tmp_path / "psy", {
        "charge_control_start_threshold": str(initial[0]),
        "charge_control_end_threshold": str(initial[1]),
    })
    battery = FakeDellBattery(root)
    battery.set_custom(*target)
    state = battery.read()
    assert (state.start, state.end) == target
    assert state.mode == "Custom"


def test_set_custom_invalid(battery):
    with pytest.raises(BatteryError, match="at least 5%"):
        battery.set_custom(80, 82)
    assert battery.writes == []
