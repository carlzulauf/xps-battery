{
  description = "xps-battery: Dell XPS battery charge mode CLI and GTK4/libadwaita app";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, flake-utils }:
    let
      # The charge mode files come from the dell-laptop driver, so Linux only.
      systems = [ "x86_64-linux" "aarch64-linux" ];
    in
    flake-utils.lib.eachSystem systems (system:
      let
        pkgs = nixpkgs.legacyPackages.${system};
        gui = pkgs.callPackage ./nix/package.nix { };
        cli = pkgs.callPackage ./nix/cli.nix { };
        python = pkgs.python3.withPackages (ps: with ps; [
          pygobject3
          pycairo
          pytest
        ]);
      in
      {
        packages = {
          default = gui;
          inherit gui cli;
        };

        apps = {
          default = flake-utils.lib.mkApp { drv = gui; };
          gui = flake-utils.lib.mkApp { drv = gui; };
          cli = flake-utils.lib.mkApp { drv = cli; };
        };

        # `nix flake check` builds both packages, which runs the pytest suite
        # (see nix/package.nix) and shellcheck on the CLI.
        checks = { inherit gui cli; };

        devShells.default = pkgs.mkShell {
          # gobject-introspection's setup hook fills GI_TYPELIB_PATH from the
          # buildInputs, so `python -m xps_battery` finds Gtk and Adw.
          nativeBuildInputs = with pkgs; [
            gobject-introspection
            python
            ruff
            shellcheck
            gtk4 # gtk4-broadwayd, for headless tests and screenshots
            dbus # dbus-run-session, for bin/screenshots
          ];
          buildInputs = with pkgs; [
            gtk4
            libadwaita
          ];
          shellHook = ''
            export PYTHONPATH="$PWD/src''${PYTHONPATH:+:$PYTHONPATH}"
            export PATH="$PWD/bin:$PATH"
          '';
        };
      })
    // {
      nixosModules.default = import ./nix/module.nix self;
      nixosModules.xps-battery = self.nixosModules.default;

      overlays.default = final: prev: {
        xps-battery = final.callPackage ./nix/cli.nix { };
        xps-battery-gui = final.callPackage ./nix/package.nix { };
      };
    };
}
