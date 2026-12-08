from __future__ import annotations

import os
from pathlib import Path

import pytest

from xps_battery.battery import END_MAX, END_MIN, GAP, START_MAX, START_MIN, Battery

DEFAULT_FILES = {
    "charge_types": "Trickle Fast [Standard] Adaptive Custom",
    "status": "Discharging",
    "capacity": "81",
    "charge_control_start_threshold": "50",
    "charge_control_end_threshold": "80",
    "charge_full": "3600000",
    "charge_full_design": "3707000",
    "cycle_count": "267",
    "health": "Good",
    "temp": "340",
    "voltage_now": "15800000",
    "current_now": "480000",
}


class FakeDellBattery(Battery):
    """A Battery over a plain directory that behaves like dell-laptop: mode
    writes move the [brackets], and threshold writes are clamped and pushed
    to stay GAP apart from the other threshold as it stands."""

    def __init__(self, root: Path, refuse: set[str] | None = None):
        super().__init__(root, "BAT0")
        self.refuse = refuse or set()
        self.writes: list[tuple[str, str]] = []

    def _write(self, name, value):
        value = str(value)
        self.writes.append((name, value))
        if not os.access(self.path / name, os.W_OK):
            return super()._write(name, value)  # raises PermissionProblem
        if name == "charge_types":
            if value in self.refuse:
                return
            words = (self.path / name).read_text().replace("[", "").replace("]", "").split()
            text = " ".join(f"[{w}]" if w == value else w for w in words)
            (self.path / name).write_text(text + "\n")
        elif name == "charge_control_start_threshold":
            end = int((self.path / "charge_control_end_threshold").read_text())
            start = max(START_MIN, min(START_MAX, int(value), end - GAP))
            (self.path / name).write_text(f"{start}\n")
        elif name == "charge_control_end_threshold":
            start = int((self.path / "charge_control_start_threshold").read_text())
            end = min(END_MAX, max(END_MIN, int(value), start + GAP))
            (self.path / name).write_text(f"{end}\n")
        else:
            super()._write(name, value)


def make_sysfs(root: Path, files: dict[str, str] | None = None, chargers=()) -> Path:
    bat = root / "BAT0"
    bat.mkdir(parents=True)
    for name, value in {**DEFAULT_FILES, **(files or {})}.items():
        if value is not None:
            (bat / name).write_text(value + "\n")
    ac = root / "AC"
    ac.mkdir()
    (ac / "type").write_text("Mains\n")
    (ac / "online").write_text("1\n" if chargers else "0\n")
    for i, (volts, amps) in enumerate(chargers):
        psy = root / f"ucsi-source-psy-USBC000:00{i + 1}"
        psy.mkdir()
        (psy / "online").write_text("1\n")
        (psy / "voltage_now").write_text(f"{int(volts * 1e6)}\n")
        (psy / "current_now").write_text(f"{int(amps * 1e6)}\n")
    return root


@pytest.fixture
def sysfs(tmp_path):
    return make_sysfs(tmp_path / "power_supply")


@pytest.fixture
def battery(sysfs):
    return FakeDellBattery(sysfs)


@pytest.fixture
def config_home(tmp_path, monkeypatch):
    home = tmp_path / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home))
    return home
