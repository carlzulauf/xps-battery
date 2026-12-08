# xps-battery GUI app

Based on my existing `xps-battery` CLI, I want a GTK4/libadwaita GUI for managing the battery mode, and looking at battery charge/discharge history. The app should optionally show an icon in the gnome top bar which allows for quick switching of battery modes from there.

Requirements:

* Packaged as a nix flake so that it can be executed via `nix run`
* Usable in my NixOS system configurations in ~/projects/dotbox/nix
* direnv activates the flake, similar to other ~/projects examples
* pushed to new remote: github.com/carlzulauf/xps-battery
* basic test coverage
* a README with full installation and usage instructions, including screenshots (storable in doc/)
