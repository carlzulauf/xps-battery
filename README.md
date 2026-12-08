# xps-battery

Set the battery charge mode on a Dell XPS (Standard, ExpressCharge, Adaptive,
Trickle or Custom limits) and look at its charge and discharge history.

There are three ways in:

- **XPS Battery**, a GTK4/libadwaita app (`xps-battery-gui`)
- **an optional top bar icon** for switching modes from the GNOME panel
- **`xps-battery`**, the original command line tool

All three talk to the Dell firmware through the `dell-laptop` kernel driver's
sysfs files. A NixOS module installs them and adds a udev rule, so none of them
needs sudo.

| Battery | History |
| --- | --- |
| ![Battery page: charge, power source, health, and the charge mode](doc/battery.png) | ![History page: a week of charge level and power](doc/history.png) |

## Requirements

- A Dell laptop whose firmware offers charge modes. The `dell-laptop` driver
  must expose `/sys/class/power_supply/BAT0/charge_types`. Built and tested on
  an XPS 13 9350 (2024).
- Linux with Nix flakes. The NixOS module needs NixOS.
- For the top bar icon: GNOME with the
  [AppIndicator extension](https://extensions.gnome.org/extension/615/appindicator-support/)
  (`gnomeExtensions.appindicator`) turned on. Any other desktop that shows
  StatusNotifierItems (KDE, most wlroots bars) works too.
- For history: UPower, which every GNOME system runs.

## Try it

```sh
nix run github:carlzulauf/xps-battery         # the app
nix run github:carlzulauf/xps-battery#cli     # the CLI: shows the mode and health
```

Without the udev rule the app can show everything but can't change the mode:
a banner says so and the mode rows are greyed out. Install the NixOS module
(below) to make changes.

> The repository is private for now. Nix's `github:` fetcher needs a token for
> private repos, so either set `access-tokens = github.com=<token>` in
> `nix.conf`, or use `git+ssh://git@github.com/carlzulauf/xps-battery` in
> place of `github:carlzulauf/xps-battery` everywhere in this README.

## Install on NixOS

Add the flake as an input to your system flake:

```nix
# flake.nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

    xps-battery.url = "github:carlzulauf/xps-battery";
    xps-battery.inputs.nixpkgs.follows = "nixpkgs";
  };

  outputs = { nixpkgs, ... }@inputs: {
    nixosConfigurations.xps = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      specialArgs = inputs;
      modules = [ ./configuration.nix ];
    };
  };
}
```

Then import the module on the laptop and turn it on:

```nix
# configuration.nix (or machines/xps.nix)
{ xps-battery, ... }:
{
  imports = [ xps-battery.nixosModules.default ];

  programs.xps-battery.enable = true;
}
```

After `nixos-rebuild switch`, **XPS Battery** shows up in the app grid, and
`xps-battery` and `xps-battery-gui` are on your PATH. The udev rule runs when
the battery appears and on every plug or unplug. Before your first unplug,
apply it with `sudo udevadm trigger -s power_supply -c change`, or reboot.

### Module options

| Option | Default | Description |
| --- | --- | --- |
| `programs.xps-battery.enable` | `false` | Install the CLI and udev rule (and the app, see below). |
| `programs.xps-battery.gui.enable` | `true` | Also install the GTK app. |
| `programs.xps-battery.group` | `"wheel"` | Group allowed to write the charge mode and threshold files. |
| `programs.xps-battery.battery` | `"BAT0"` | Kernel name of the battery the udev rule applies to. |
| `programs.xps-battery.package` | the flake's `cli` | The CLI package. |
| `programs.xps-battery.guiPackage` | the flake's `gui` | The GTK app package. |

### Without the module

The flake also has `packages.<system>.{gui,cli}` and an overlay
(`overlays.default`, adding `pkgs.xps-battery` and `pkgs.xps-battery-gui`).
Without the module you need to make these files writable yourself:
`charge_types`, `charge_control_start_threshold` and
`charge_control_end_threshold` in `/sys/class/power_supply/BAT0`. See the udev
rule in [nix/module.nix](nix/module.nix).

## Using the app

### Battery

The top group shows the charge level and charge/discharge power, the power
source (USB-C PD voltage, current and wattage when plugged in), battery health
as a share of design capacity with the cycle count, and the temperature.

**Charge Mode** sets the firmware's charge mode as soon as you pick one:

| Mode | What the firmware does | CLI |
| --- | --- | --- |
| Standard | Charges to 100% at the normal rate | `xps-battery max` |
| ExpressCharge | Charges to 100% quickly, with more heat and wear | `xps-battery turbo` |
| Adaptive | Picks limits from your usage | `xps-battery adaptive` |
| Trickle | Charges slowly, for a laptop that stays plugged in | `xps-battery trickle` |
| Custom | Charges when below the start level, stops at the end level | `xps-battery custom --min N --max N` |

**Custom Limits** sets the Custom thresholds. The start level is 50–95%, the
end level 55–100%, and the two stay at least 5% apart. Moving one past the
other pushes the other along. Press **Apply** (or **Use Custom** when in
another mode) to write them and switch to Custom. The mode is stored in the
firmware, so it holds while the laptop is off or asleep and across reboots.

If GNOME's *Preserve Battery Health* setting (Settings → Power) is on, a
banner warns that UPower will put the battery back in Custom mode with its own
limits at the next boot. Its **Turn Off** button switches that setting off
through UPower, which may ask for your password.

### History

Charge level (left axis) and charge or discharge power (right axis) over the
last hour, 6 hours, day or week. The charge line is green while charging and
blue on battery. Hover over the chart to read the values at any moment. The
summary below covers the selected range: time on battery and how much charge
it used, time plugged in, average and peak discharge power, average charge
power, and the lowest and highest charge.

UPower records this history on its own (it keeps about a week), so the app
doesn't have to be running to collect it. Gaps in the power line are times the
laptop was off or asleep.

### Top bar icon

Open **Preferences** from the main menu (☰):

- **Show Icon in Top Bar** adds an icon whose glyph shows the current mode
  (a full battery for Standard, a bolt for ExpressCharge, a wave for Adaptive,
  a drop for Trickle, a capped level for Custom). Click it for a menu with the
  charge level, the five modes (Custom uses the current limits), **Open XPS
  Battery** and **Quit**. While the icon is on, closing the window leaves the
  app running in the background. Quit from the icon's menu or with Ctrl+Q.
- **Start at Login** (needs the icon on) writes
  `~/.config/autostart/io.github.carlzulauf.XpsBattery.desktop`, which starts
  `xps-battery-gui --background` at login: just the icon, no window. It runs
  `xps-battery-gui` from your PATH, so it needs the app installed, not just
  `nix run`.

If the icon doesn't appear, check that the AppIndicator extension is on:
`gnome-extensions enable appindicatorsupport@rgcjonas.gmail.com`.

Settings live in `~/.config/xps-battery/settings.json`.

### Command line options

```text
xps-battery-gui                 open the window (or raise the running one)
xps-battery-gui --background    start with only the top bar icon
```

## Using the CLI

```text
xps-battery                              show charge mode and battery health
xps-battery max                          Standard: charge to 100% at the normal rate
xps-battery turbo                        Fast (ExpressCharge): quicker, more heat and wear
xps-battery adaptive                     Adaptive: firmware picks limits from your usage
xps-battery trickle                      Trickle: slow charge, for always-plugged-in use
xps-battery custom [--min N] [--max N]   Custom: charge when below --min, stop at --max
                                         (min 50-95, max 55-100, at least 5 apart;
                                         an omitted value keeps its current setting)
```

The app notices changes made with the CLI within a few seconds.

## How it works

- **Charge mode**: `charge_types` lists the modes with the current one in
  brackets (`Trickle Fast [Standard] Adaptive Custom`). Writing a mode's name
  selects it. The Custom thresholds are `charge_control_start_threshold` and
  `charge_control_end_threshold`. The driver silently moves whichever value it
  is writing to keep the two 5% apart, so both the app and the CLI order their
  writes so the values never get moved, then read them back to check.
- **History**: UPower's `GetHistory` D-Bus method on the battery device, for
  `charge` and `rate`.
- **Top bar icon**: a StatusNotifierItem with a `com.canonical.dbusmenu` menu,
  served over D-Bus from the app's own process. libappindicator is GTK3-only
  and can't share a process with GTK4, so the app implements both D-Bus
  interfaces itself.

## Development

```sh
git clone git@github.com:carlzulauf/xps-battery.git
cd xps-battery
direnv allow             # or: nix develop
python -m xps_battery    # run the app from the checkout
bin/test                 # the test suite (pytest args pass through)
nix flake check          # builds both packages, running the tests and shellcheck
bin/screenshots          # regenerate doc/*.png from this machine's battery
```

The dev shell puts `src/` on `PYTHONPATH` and `bin/` on `PATH`, and provides
GTK, libadwaita, pytest, ruff and shellcheck. `bin/test` and `bin/screenshots`
run GTK on a private headless Broadway display with a private session bus, so
no windows appear and they don't touch a running copy of the app. The Nix
build runs the same tests the same way inside the sandbox.

```text
cli/xps-battery.sh         the CLI (packaged by nix/cli.nix)
src/xps_battery/
  battery.py               sysfs reads and writes, threshold ordering
  history.py               UPower history: points, gaps, summaries
  upower.py                UPower D-Bus calls
  settings.py              preferences file and login autostart entry
  tray.py                  StatusNotifierItem + dbusmenu top bar icon
  chart.py                 the history chart (cairo)
  window.py                main window and preferences
  app.py                   Adw.Application: polling, tray, actions
  screenshot.py            headless rendering for bin/screenshots
data/                      desktop file, app icon, top bar icons
nix/                       package.nix (app), cli.nix, module.nix
tests/                     pytest suite, with a fake dell-laptop sysfs
```

## License

Copyright © 2026 Carl Zulauf

xps-battery is free software: you can redistribute it and/or modify it under
the terms of the GNU General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later
version. See [LICENSE](LICENSE).
