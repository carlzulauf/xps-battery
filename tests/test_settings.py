from xps_battery import settings


def test_defaults_without_a_file(config_home):
    s = settings.Settings.load()
    assert s.tray is False
    assert s.history_range == "day"


def test_round_trip(config_home):
    settings.Settings(tray=True, history_range="week").save()
    assert (config_home / "xps-battery" / "settings.json").exists()
    s = settings.Settings.load()
    assert s.tray is True
    assert s.history_range == "week"


def test_ignores_unknown_keys_and_bad_json(config_home):
    path = config_home / "xps-battery" / "settings.json"
    path.parent.mkdir(parents=True)
    path.write_text('{"tray": true, "from_the_future": 1}')
    assert settings.Settings.load().tray is True
    path.write_text("{not json")
    assert settings.Settings.load().tray is False


def test_autostart(config_home):
    assert not settings.autostart_enabled()
    settings.set_autostart(True)
    entry = config_home / "autostart" / "io.github.carlzulauf.XpsBattery.desktop"
    assert settings.autostart_enabled()
    assert "Exec=xps-battery-gui --background" in entry.read_text()
    settings.set_autostart(False)
    assert not entry.exists()
    settings.set_autostart(False)  # already off: no error


def test_installed_on_path(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", str(bin_dir))
    assert not settings.installed_on_path()
    exe = bin_dir / "xps-battery-gui"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    assert settings.installed_on_path()
