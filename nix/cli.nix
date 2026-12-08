{ lib, writeShellApplication, coreutils, gnused, gawk, gnugrep, systemd }:

# The original shell CLI. writeShellApplication supplies the shebang and
# `set -euo pipefail`, and runs shellcheck as part of the build.
writeShellApplication {
  name = "xps-battery";
  runtimeInputs = [ coreutils gnused gawk gnugrep systemd ];
  text = builtins.readFile ../cli/xps-battery.sh;
  meta = {
    description = "Show and set the Dell XPS battery charge mode";
    license = lib.licenses.gpl3Plus;
    mainProgram = "xps-battery";
  };
}
