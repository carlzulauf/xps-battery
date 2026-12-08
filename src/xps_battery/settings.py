"""App preferences (a small JSON file) and the login autostart entry."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import asdict, dataclass, fields
from pathlib import Path

APP_ID = "io.github.carlzulauf.XpsBattery"
EXECUTABLE = "xps-battery-gui"


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base)


@dataclass
class Settings:
    tray: bool = False  # show the top bar icon and keep running in the background
    history_range: str = "day"

    @staticmethod
    def path() -> Path:
        return config_dir() / "xps-battery" / "settings.json"

    @classmethod
    def load(cls) -> Settings:
        try:
            data = json.loads(cls.path().read_text())
        except (OSError, ValueError):
            return cls()
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})

    def save(self) -> None:
        path = self.path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2) + "\n")
        tmp.replace(path)


def autostart_path() -> Path:
    return config_dir() / "autostart" / f"{APP_ID}.desktop"


def autostart_enabled() -> bool:
    return autostart_path().exists()


def installed_on_path() -> bool:
    """Whether xps-battery-gui is installed somewhere that outlives a garbage
    collection, so a login autostart entry naming it keeps working (a
    `nix run` copy lives only in the store)."""
    found = shutil.which(EXECUTABLE)
    return bool(found) and not found.startswith("/nix/store/")


AUTOSTART_ENTRY = f"""\
[Desktop Entry]
Type=Application
Name=XPS Battery
Comment=Battery charge mode in the top bar
Exec={EXECUTABLE} --background
Icon={APP_ID}
NoDisplay=true
X-GNOME-Autostart-enabled=true
"""


def set_autostart(enabled: bool) -> None:
    path = autostart_path()
    if enabled:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(AUTOSTART_ENTRY)
    else:
        path.unlink(missing_ok=True)
