"""Read and set the Dell firmware charge mode through the dell-laptop driver.

This is the same logic as the xps-battery CLI (cli/xps-battery.sh), kept free
of GTK so it can be tested against a fake sysfs tree.

Dell's start/stop thresholds only apply in Custom mode. The driver clamps start
to 50-95 and stop to 55-100, and silently moves whichever value it is writing
to keep them 5 apart, so writes are ordered to never trip that.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

SYSFS_ROOT = Path("/sys/class/power_supply")

START_MIN, START_MAX = 50, 95
END_MIN, END_MAX = 55, 100
GAP = 5


@dataclass(frozen=True)
class Mode:
    name: str  # the firmware's name, as written to charge_types
    title: str
    description: str
    cli: str  # the matching xps-battery subcommand


MODES = (
    Mode("Standard", "Standard", "Charge to 100% at the normal rate", "max"),
    Mode("Fast", "ExpressCharge", "Charge to 100% quickly, with more heat and wear", "turbo"),
    Mode("Adaptive", "Adaptive", "The firmware picks limits from your usage", "adaptive"),
    Mode("Trickle", "Trickle", "Charge slowly, for a laptop that stays plugged in", "trickle"),
    Mode("Custom", "Custom", "Charge when below a start level, stop at an end level", "custom"),
)
MODES_BY_NAME = {m.name: m for m in MODES}


class BatteryError(Exception):
    """A charge mode change failed; the message is meant for the user."""


class PermissionProblem(BatteryError):
    """The sysfs files aren't writable: the udev rule isn't in place."""


@dataclass(frozen=True)
class Charger:
    name: str
    voltage: float  # volts
    current: float  # amps

    @property
    def watts(self) -> float:
        return self.voltage * self.current


@dataclass(frozen=True)
class BatteryState:
    mode: str | None
    available_modes: tuple[str, ...]
    status: str
    capacity: int
    start: int | None
    end: int | None
    charge_full: int | None = None  # µAh
    charge_full_design: int | None = None  # µAh
    cycles: int | None = None
    health: str | None = None
    temperature: float | None = None  # °C
    voltage: float | None = None  # V
    current: float | None = None  # A
    chargers: tuple[Charger, ...] = field(default_factory=tuple)
    ac_online: bool | None = None

    @property
    def watts(self) -> float | None:
        if self.voltage is None or self.current is None:
            return None
        return abs(self.voltage * self.current)

    @property
    def health_percent(self) -> float | None:
        if not self.charge_full or not self.charge_full_design:
            return None
        return 100 * self.charge_full / self.charge_full_design

    @property
    def plugged_in(self) -> bool:
        if self.chargers:
            return True
        if self.ac_online is not None:
            return self.ac_online
        return self.status in ("Charging", "Full", "Not charging")

    def summary(self) -> str:
        """One line, e.g. "81%, discharging at 7.6 W"."""
        status = self.status.lower()
        if self.status in ("Charging", "Discharging") and self.watts:
            status = f"{status} at {self.watts:.1f} W"
        return f"{self.capacity}%, {status}"

    def mode_label(self) -> str:
        if self.mode is None:
            return "Unknown"
        mode = MODES_BY_NAME.get(self.mode)
        title = mode.title if mode else self.mode
        if self.mode == "Custom" and self.start is not None and self.end is not None:
            return f"{title} ({self.start}–{self.end}%)"
        return title


def parse_charge_types(text: str) -> tuple[str | None, tuple[str, ...]]:
    """Parse "Trickle Fast [Standard] Adaptive Custom" into (current, available)."""
    words = text.split()
    current = None
    available = []
    for word in words:
        match = re.fullmatch(r"\[(.+)\]", word)
        if match:
            current = match.group(1)
            available.append(current)
        else:
            available.append(word)
    return current, tuple(available)


def validate_custom(start: int, end: int) -> None:
    """Raise ValueError (with a user-facing message) for thresholds Dell refuses."""
    if not START_MIN <= start <= START_MAX:
        raise ValueError(f"Start must be {START_MIN}–{START_MAX}%, got {start}%")
    if not END_MIN <= end <= END_MAX:
        raise ValueError(f"End must be {END_MIN}–{END_MAX}%, got {end}%")
    if end - start < GAP:
        raise ValueError(f"End must be at least {GAP}% above start ({start}% / {end}%)")


def threshold_writes(current_end: int, start: int, end: int) -> list[tuple[str, int]]:
    """The order to write the thresholds in, as (start|end, value) pairs.

    Each write is checked against the other value as it stands, so raise the
    end first when the new start wouldn't fit under the old end.
    """
    if start + GAP > current_end:
        return [("end", end), ("start", start)]
    return [("start", start), ("end", end)]


class Battery:
    def __init__(self, root: os.PathLike | str = SYSFS_ROOT, name: str = "BAT0"):
        self.root = Path(root)
        self.path = self.root / name

    # -- reading ----------------------------------------------------------

    def present(self) -> bool:
        return (self.path / "charge_types").exists()

    def _read(self, name: str, base: Path | None = None) -> str | None:
        try:
            return ((base or self.path) / name).read_text().strip()
        except OSError:
            return None

    def _int(self, name: str, base: Path | None = None) -> int | None:
        value = self._read(name, base)
        try:
            return int(value) if value is not None else None
        except ValueError:
            return None

    def current_mode(self) -> str | None:
        text = self._read("charge_types")
        return parse_charge_types(text)[0] if text else None

    def chargers(self) -> tuple[Charger, ...]:
        found = []
        for psy in sorted(self.root.glob("ucsi-source-psy-*")):
            if self._read("online", psy) != "1":
                continue
            volts = self._int("voltage_now", psy) or 0
            amps = self._int("current_now", psy) or 0
            found.append(Charger(psy.name, volts / 1e6, amps / 1e6))
        return tuple(found)

    def ac_online(self) -> bool | None:
        for psy in sorted(self.root.glob("A[CD]*")):
            if self._read("type", psy) == "Mains":
                return self._read("online", psy) == "1"
        return None

    def read(self) -> BatteryState:
        mode, available = parse_charge_types(self._read("charge_types") or "")
        volts = self._int("voltage_now")
        amps = self._int("current_now")
        temp = self._int("temp")
        return BatteryState(
            mode=mode,
            available_modes=available,
            status=self._read("status") or "Unknown",
            capacity=self._int("capacity") or 0,
            start=self._int("charge_control_start_threshold"),
            end=self._int("charge_control_end_threshold"),
            charge_full=self._int("charge_full"),
            charge_full_design=self._int("charge_full_design"),
            cycles=self._int("cycle_count"),
            health=self._read("health"),
            temperature=temp / 10 if temp is not None else None,
            voltage=volts / 1e6 if volts is not None else None,
            current=amps / 1e6 if amps is not None else None,
            chargers=self.chargers(),
            ac_online=self.ac_online(),
        )

    # -- writing ----------------------------------------------------------

    def writable(self) -> bool:
        return os.access(self.path / "charge_types", os.W_OK)

    def _write(self, name: str, value: str | int) -> None:
        target = self.path / name
        try:
            with open(target, "w") as f:
                f.write(f"{value}\n")
        except PermissionError as e:
            raise PermissionProblem(
                f"Can't write {target}. Enable programs.xps-battery in your NixOS "
                "configuration (its udev rule makes the file writable)."
            ) from e
        except OSError as e:
            raise BatteryError(f"Writing {value} to {target} failed: {e.strerror}") from e

    def set_mode(self, mode: str) -> None:
        if mode not in MODES_BY_NAME:
            raise BatteryError(f"Unknown mode {mode!r}")
        self._write("charge_types", mode)
        now = self.current_mode()
        if now != mode:
            raise BatteryError(f"The firmware refused {mode} mode; still in {now}")

    def set_custom(self, start: int, end: int) -> None:
        try:
            validate_custom(start, end)
        except ValueError as e:
            raise BatteryError(str(e)) from e

        current_end = self._int("charge_control_end_threshold") or END_MAX
        for which, value in threshold_writes(current_end, start, end):
            self._write(f"charge_control_{which}_threshold", value)
        self.set_mode("Custom")

        got = (
            self._int("charge_control_start_threshold"),
            self._int("charge_control_end_threshold"),
        )
        if got != (start, end):
            raise BatteryError(
                f"Asked for {start}/{end}% but the firmware reports {got[0]}/{got[1]}%"
            )
