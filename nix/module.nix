self:
{ config, lib, pkgs, ... }:

let
  cfg = config.programs.xps-battery;
  system = pkgs.stdenv.hostPlatform.system;
  inherit (lib) mkEnableOption mkOption mkIf types optional;

  # dell-laptop adds the charge files after the battery itself appears, so the
  # rule also runs on change events (the battery sends one on every
  # plug/unplug) and skips files that aren't there yet.
  batteryPerms = pkgs.writeShellScript "xps-battery-perms" ''
    for f in charge_types charge_control_start_threshold charge_control_end_threshold; do
      [ -e "/sys$1/$f" ] || continue
      ${pkgs.coreutils}/bin/chgrp ${cfg.group} "/sys$1/$f"
      ${pkgs.coreutils}/bin/chmod g+w "/sys$1/$f"
    done
  '';
in
{
  options.programs.xps-battery = {
    enable = mkEnableOption ''
      xps-battery: the Dell XPS battery charge mode CLI, its GTK app, and a
      udev rule that lets a group change the charge mode without sudo
    '';

    gui.enable = mkOption {
      type = types.bool;
      default = true;
      description = "Install the GTK app (xps-battery-gui) alongside the CLI.";
    };

    group = mkOption {
      type = types.str;
      default = "wheel";
      description = "Group allowed to write the charge mode and threshold files.";
    };

    battery = mkOption {
      type = types.str;
      default = "BAT0";
      description = "Kernel name of the battery the udev rule applies to.";
    };

    package = mkOption {
      type = types.package;
      default = self.packages.${system}.cli;
      defaultText = lib.literalExpression "xps-battery.packages.\${system}.cli";
      description = "The CLI package.";
    };

    guiPackage = mkOption {
      type = types.package;
      default = self.packages.${system}.gui;
      defaultText = lib.literalExpression "xps-battery.packages.\${system}.gui";
      description = "The GTK app package.";
    };
  };

  config = mkIf cfg.enable {
    environment.systemPackages = [ cfg.package ] ++ optional cfg.gui.enable cfg.guiPackage;

    services.udev.extraRules = ''
      ACTION=="add|change", SUBSYSTEM=="power_supply", KERNEL=="${cfg.battery}", RUN+="${batteryPerms} %p"
    '';
  };
}
